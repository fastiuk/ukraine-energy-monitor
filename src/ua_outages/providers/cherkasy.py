"""Cherkasyoblenergo: schedule posts in the site's CMS API.

::

    GET https://www.cherkasyoblenergo.com/api/v1/posts/main?lang=uk&limit=200
        → {"data": [{"title": "Оновлено графік погодинних відключень (ГПВ) на 18 жовтня",
                     "slug": "onovleno-...-na-18-zhovtnya-3", "publishedAt": "2026-10-18T14:49:00"}, ...]}
    GET https://www.cherkasyoblenergo.com/api/v1/posts/{slug}?lang=uk
        → {"data": {"content": "<p>1.1 10<span>:00 - 12:00, </span>...</p>", ...}}

The newest post for a day wins. ``publishedAt`` is Kyiv time; titles carry no year.

The list of hours names only the queues with outages (still) to come: on 25.12.2026, with outages
from 14:00 only, it left out 1.2, 2.2, 3.2 and 5.2, and evening updates leave out the queues whose
last outage is over or cancelled. A queue left out has no outages.
"""

from __future__ import annotations

import asyncio
import re
from datetime import date, datetime, timedelta
from typing import Any

from ..http import Fetcher
from ..models import KYIV, DaySchedule
from ._text import GROUP_MARK_RE, find_day, html_lines, parse_group_text
from .base import Kind, Provider, fail

BASE_URL = "https://www.cherkasyoblenergo.com/api/v1/posts"
GROUPS = tuple(f"{q}.{s}" for q in range(1, 7) for s in (1, 2))
_TITLE_RE = re.compile(r"графік\w{0,2}\s{1,3}погодинних\s{1,3}відключень", re.IGNORECASE)
_NOT_APPLIED_RE = re.compile(r"не\s{1,3}(?:застосов|діят|плану|будуть)", re.IGNORECASE)
_SLUG_RE = re.compile(r"[a-z0-9-]{1,200}")
_LIST_RE = re.compile(r"години\s{1,3}відсутності\s{1,3}електропостачання", re.IGNORECASE)
_TIME_RE = re.compile(r"\d\s{0,2}[:.]\s{0,2}\d\d")
OTHER_LIST = "Для частини області діє окремий графік, він є лише на сайті оператора."


def pick_posts(payload: Any, today: date) -> dict[date, tuple[str, datetime]]:
    """The newest schedule post (slug, publication time) for today and tomorrow."""
    items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        fail("Cherkasy: posts response has no data list")
    posts: dict[date, tuple[str, datetime]] = {}
    for item in items[:500]:
        if not isinstance(item, dict):
            continue
        title, slug = str(item.get("title"))[:300], str(item.get("slug"))
        if not _TITLE_RE.search(title) or not _SLUG_RE.fullmatch(slug):
            continue
        try:
            published = datetime.fromisoformat(str(item.get("publishedAt"))).replace(tzinfo=KYIV)
        except ValueError:
            continue
        day = find_day(title, near=published.date())
        if day is None or not today <= day <= today + timedelta(days=1):
            continue
        if day not in posts or published > posts[day][1]:
            posts[day] = (slug, published)
    return posts


def parse_post(payload: Any, day: date, published: datetime) -> DaySchedule:
    data = payload.get("data") if isinstance(payload, dict) else None
    content = data.get("content") if isinstance(data, dict) else None
    if not isinstance(content, str):
        fail("Cherkasy: post has no content")
    lines = html_lines(content)
    lists = [i for i, line in enumerate(lines) if _LIST_RE.search(line)]
    if lists:
        # From 17 to 24.11.2026 a second list followed, for some branches only: its hours are not
        # everyone's.
        hours = lines[lists[0] + 1 : lists[1] if len(lists) > 1 else None]
    else:
        hours = lines
    groups, unknown = parse_group_text(day, "\n".join(hours))
    if not groups and not unknown:
        if _NOT_APPLIED_RE.search("\n".join(lines)):
            groups = dict.fromkeys(GROUPS, ())
    elif lists and groups and _reads_whole(hours):
        groups = {**dict.fromkeys((g for g in GROUPS if g not in unknown), ()), **groups}
    return DaySchedule(day, published, groups, unknown, (OTHER_LIST,) if len(lists) > 1 else ())


def _reads_whole(lines: list[str]) -> bool:
    """Whether each line with hours starts with a queue's name and no queue is named twice.

    Otherwise a queue may be there under a misspelt name («1,2», «12», «1.1» for the second time):
    it is not one the operator left out.
    """
    named = [f"{m[1]}.{m[2]}" for line in lines for m in GROUP_MARK_RE.finditer(line)]
    return len(named) == len(set(named)) and all(
        GROUP_MARK_RE.match(line) for line in lines if _TIME_RE.search(line)
    )


class Cherkasy(Provider):
    hosts = frozenset({"www.cherkasyoblenergo.com"})
    min_interval = 300
    kind = Kind.API
    page = f"{BASE_URL}/main?lang=uk&limit=200"

    async def fetch(self, http: Fetcher, now: datetime) -> dict[date, DaySchedule]:
        posts = await http.get(f"{BASE_URL}/main", params={"lang": "uk", "limit": "200"})
        schedules = {}
        for day, (slug, published) in sorted(pick_posts(posts.json(), now.date()).items()):
            post = await http.get(f"{BASE_URL}/{slug}", params={"lang": "uk"})
            schedules[day] = await asyncio.to_thread(parse_post, post.json(), day, published)
        return schedules
