"""Zaporizhzhiaoblenergo: schedule articles on ``https://www.zoe.com.ua/outage/``.

Each ``<article>`` has an ``<h2>`` title and a body:

    ОНОВЛЕНО ГПВ НА 17 ЖОВТНЯ ПО ЗАПОРІЗЬКІЙ ОБЛАСТІ (оновлено 18:52)
        1.1: 10:30 – 13:30, 17:00 – 18:30
        1.2: 09:30 – 13:30 ...
    17 ЖОВТНЯ ПО ЗАПОРІЗЬКІЙ ОБЛАСТІ ДІЯТИМУТЬ ГПВ
    ГРАФІКИ ПОГОДИННИХ ВІДКЛЮЧЕНЬ НА 06 жовтня НЕ ЗАПЛАНОВАНІ
    ДО УВАГИ ПРОМИСЛОВОСТІ ТА БІЗНЕСУ 18 ЖОВТНЯ            (power limits for business: skipped)

Articles are listed newest first, so the first one for a day wins. "Решта черг … не задіяні"
means the groups not listed have no outages. So does leaving a group out: an update ("оновлено")
repeats the hours that stay as they were, so it is the whole list (20.12.2026: "3.2: 23:00 – 24:00"
was gone from the one of 20:28), and so is a day's first article (26.12.2026: seven groups of twelve).

An article may be for some places only and leaves everyone else's hours as they were (24.12.2026)::

    ОНОВЛЕНО ГПВ НА 24 ГРУДНЯ ПО ЗАПОРІЗЬКІЙ ОБЛАСТІ (для мешканців правобережної частини
    Дніпровського району м. Запоріжжя та Запорізького району)(оновлено 10:10)
        1.2: 14:30 – 19:30 …
        Для решти споживачів оприлюднений раніше графік залишається чинним.

It becomes a note to the schedule, until a newer article for everyone.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from datetime import date, datetime, timedelta

from ..http import Fetcher
from ..models import DaySchedule
from ._html import parse_html
from ._text import MAX_NOTE, OTHER_LIST, find_day, parse_group_text
from .base import Kind, Provider, fail

URL = "https://www.zoe.com.ua/outage/"
GROUPS = tuple(f"{q}.{s}" for q in range(1, 7) for s in (1, 2))
_SCHEDULE_RE = re.compile(r"ГПВ|погодинних\s{1,3}відключень", re.IGNORECASE)
_BUSINESS_RE = re.compile(r"промисловост|бізнес|ГОП|обмеження\s{1,3}потужност", re.IGNORECASE)
_NOT_PLANNED_RE = re.compile(r"не\s{1,3}(?:заплановані|застосов|діят)", re.IGNORECASE)
#: "3.2", "3/2", "3 . 2": a group's name, but not a part of a date or a time.
_NAMED_RE = re.compile(r"(?<![\d.:])([1-6])\s{0,3}[./,]\s{0,3}([12])(?![\w:]|\.\d)")
#: In a title: whom the article is for, when not for everyone.
_AREA_RE = re.compile(r"\(\s{0,3}((?:лише\s{1,3}|тільки\s{1,3})?для\s[^()]{3,250})\)", re.IGNORECASE)
_SOME_RE = re.compile(r"для\s{1,3}(?:мешканц|жител)", re.IGNORECASE)
_OTHERS_KEEP_RE = re.compile(r"для\s{1,3}решти\s{1,3}(?:споживач|мешканц|жител)", re.IGNORECASE)
_REST_OFF_RE = re.compile(r"решта\s{1,3}черг.{0,80}?не\s{1,3}задіян", re.IGNORECASE | re.DOTALL)


def parse(page: str, today: date) -> dict[date, DaySchedule]:
    root = parse_html(page)
    articles = root.find_all("article")
    if not articles:
        fail("Zaporizhzhia: no articles on the outage page")
    schedules: dict[date, DaySchedule] = {}
    elsewhere: dict[date, list[str]] = {}
    for article in articles:
        heading = article.find("h2")
        title = heading.text() if heading else ""
        if not _SCHEDULE_RE.search(title) or _BUSINESS_RE.search(title):
            continue
        day = find_day(title, near=today)
        if day is None or day in schedules or not today <= day <= today + timedelta(days=1):
            continue
        if (area := _AREA_RE.search(title)) or _SOME_RE.search(title) or _OTHERS_KEEP_RE.search(article.text()):
            elsewhere.setdefault(day, []).append(_area_note(area[1]) if area else OTHER_LIST)
            continue
        if _NOT_PLANNED_RE.search(title):
            schedules[day] = DaySchedule(day, groups=dict.fromkeys(GROUPS, ()))
            continue
        content = article.find(cls="content") or article
        lines = []
        for block in content.find_all("p") or [content]:
            # <br> separates the group lines inside one paragraph.
            parts: list[str] = [""]
            for child in block.children:
                if isinstance(child, str):
                    parts[-1] += child
                elif child.tag == "br":
                    parts.append("")
                else:
                    parts[-1] += child.text()
            lines += [p.strip() for p in parts if p.strip()]
        text = "\n".join(lines)
        groups, unknown = parse_group_text(day, text, strict=True)
        if not groups and not unknown:
            continue
        if groups or _REST_OFF_RE.search(text):
            # A group named anywhere in a form we don't read is not one the operator left out.
            named = {f"{m[1]}.{m[2]}" for m in _NAMED_RE.finditer(text)}
            groups = {**dict.fromkeys((g for g in GROUPS if g not in unknown and g not in named), ()), **groups}
        schedules[day] = DaySchedule(day, groups=groups, unknown=unknown)
    return {
        day: replace(s, notes=tuple(dict.fromkeys(elsewhere[day]))[:3]) if day in elsewhere else s
        for day, s in sorted(schedules.items())
    }


def _area_note(area: str) -> str:
    area = " ".join(area.split())
    return f"{area[0].upper()}{area[1:]} діє окремий графік, він є лише на сайті оператора."[:MAX_NOTE]


class Zaporizhzhia(Provider):
    hosts = frozenset({"www.zoe.com.ua"})
    ukraine_only = True  # times out or answers 403 from GitHub's runners
    min_interval = 300
    kind = Kind.PAGE
    page = URL

    async def fetch(self, http: Fetcher, now: datetime) -> dict[date, DaySchedule]:
        resp = await http.get(URL)
        return await asyncio.to_thread(parse, resp.text(), now.date())
