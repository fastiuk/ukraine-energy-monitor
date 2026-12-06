"""Chernivtsioblenergo: the letter grid on ``https://oblenergo.cv.ua/shutdowns/`` (``?next`` for tomorrow).

::

    <div id="gsv_t"><div><b>24.11.2026</b><a href="/shutdowns/?next">25.11.2026</a></div></div>
    <div id="gsv_a"><p>Графік актуальний станом на <b>17:00</b>...</p></div>
    <div id="inf1" data-id="1"><u>з</u><u>в</u>...48 cells...</div>      groups 1–12

``в`` — power off, ``з`` — on, ``мз`` — may be on. Until tomorrow is published ``?next`` serves
today again, so the date in ``gsv_t`` decides which day a page is. Before tomorrow is published
``gsv_t`` has today alone (``<div><b>24.11.2026</b></div>``); since November 2026 it lists both days
once it is, the other one as a link. The page's own day is the one date outside a link; more than
one such date is a page this parser does not know, and fails rather than file a grid under the
wrong day.
"""

from __future__ import annotations

import asyncio
import re
from datetime import date, datetime, time

from ..http import Fetcher
from ..models import KYIV, DaySchedule, Outage, Slot, outages_from_slots
from ._html import Node, parse_html
from .base import Kind, Provider, fail

URL = "https://oblenergo.cv.ua/shutdowns/"
LETTERS = {"з": Slot.ON, "в": Slot.OFF, "мз": Slot.MAYBE, "мв": Slot.MAYBE}
_DATE_RE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})")
_TIME_RE = re.compile(r"станом на\s{0,3}(\d{1,2}):(\d{2})")


def _own_dates(node: Node, *, linked: bool = False) -> set[tuple[str, str, str]]:
    """The dates in ``node``'s text outside links (``<a>`` names the other day)."""
    found: set[tuple[str, str, str]] = set()
    for child in node.children:
        if isinstance(child, str):
            if not linked:
                found.update(m.groups() for m in _DATE_RE.finditer(child))
        else:
            found |= _own_dates(child, linked=linked or child.tag == "a")
    return found


def parse(page: str, now: datetime) -> DaySchedule | None:
    root = parse_html(page)
    title = root.find(id="gsv_t")
    if title is None:
        fail("Chernivtsi: no gsv_t date block")
    dates = _own_dates(title)
    if not dates:
        if _DATE_RE.search(title.text()):  # dates, but every one a link: not a page we know
            fail("Chernivtsi: gsv_t has no date of its own")
        return None
    if len(dates) > 1:
        fail("Chernivtsi: gsv_t has more than one date of its own")
    dd, mm, yyyy = dates.pop()
    try:
        day = date(int(yyyy), int(mm), int(dd))
    except ValueError:
        fail("Chernivtsi: invalid date")

    updated = None
    if (asof := root.find(id="gsv_a")) is not None and (t := _TIME_RE.search(asof.text())):
        try:
            moment = datetime.combine(now.date(), time(int(t[1]), int(t[2])), KYIV)
            updated = moment if moment <= now else None
        except ValueError:
            pass

    groups: dict[str, tuple[Outage, ...]] = {}
    unknown: dict[str, str] = {}
    for n in range(1, 13):
        row = root.find(id=f"inf{n}")
        if row is None:
            continue
        cells = [c.text().lower() for c in row.children if isinstance(c, Node)]
        states = [LETTERS.get(c) for c in cells]
        if len(states) != 48 or None in states:
            unknown[str(n)] = "Нерозпізнаний графік"
        else:
            groups[str(n)] = outages_from_slots(day, states)  # type: ignore[arg-type]
    if not groups and not unknown:
        fail("Chernivtsi: no group rows")
    return DaySchedule(day, updated, groups, unknown)


class Chernivtsi(Provider):
    hosts = frozenset({"oblenergo.cv.ua"})
    ukraine_only = True  # times out or answers 403 from GitHub's runners
    min_interval = 300
    kind = Kind.PAGE
    page = URL

    async def fetch(self, http: Fetcher, now: datetime) -> dict[date, DaySchedule]:
        schedules = {}
        for url in (URL, URL + "?next"):
            schedule = await asyncio.to_thread(parse, (await http.get(url)).text(), now)
            if schedule is not None and schedule.day >= now.date():
                schedules[schedule.day] = schedule
        return dict(sorted(schedules.items()))
