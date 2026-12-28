"""Chernihivoblenergo: the schedule pictures and the text changes of the official Telegram channel.

The hours exist only as a picture and in a JSON API behind Cloudflare Turnstile, which is not
worked around; the site itself drops connections after a few requests and is not contacted. The
public preview of the official channel, ``https://t.me/s/chernigivoblenergo``, has both parts:

    За вказівкою НЕК "Укренерго", 17 грудня в області діятиме Графік погодинних відключень (ГПВ) ☝️.
    За вказівкою НЕК "Укренерго", маємо зміни у Графіку погодинних відключень (ГПВ) на 16 грудня ☝️.
    🕗 З 07:00 до 10:00 додатково відключається черги 1/1, 1/2, 2/1 та 2/2.
    🕗 З 12:15 починається відключення для черги 3/1.
    🕗 До 14:00 продовжується відключення для черги 6/2.

A post with a tall picture has a whole table (read in ``_chernihiv_image``), which replaces what
was known about the day. A wide picture is the same banner every time: such a post's changes are
in its lines, and they are applied to the table, oldest first:

- «З A до B додатково» adds an outage;
- «З A починається» moves the start of the queue's next outage to A;
- «До B продовжується» moves the end of its last outage before B to B.

Changes «для Ніжинського, Прилуцького … районів» are for a part of a queue: they are possible
outages, and the line itself is a note. A line that does not fit the hours known (or is worded in
a new way) leaves its queues unknown, with the operator's words: a wrong hour is worse than none.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import NamedTuple

from ..http import Fetcher
from ..models import KYIV, DaySchedule, Outage, at_minute, merge_outages
from ._chernihiv_image import GROUPS, parse_image
from ._html import Node, parse_html
from ._text import MONTHS
from .base import Kind, Provider, SourceFormatError, fail

log = logging.getLogger(__name__)

CHANNEL = "chernigivoblenergo"
URL = f"https://t.me/s/{CHANNEL}"
POST_URL = f"https://t.me/{CHANNEL}/{{number}}"
#: Telegram's hosts for the pictures of public channels.
PICTURE_HOSTS = frozenset(f"cdn{n}.{domain}" for n in range(1, 10) for domain in ("telesco.pe", "cdn-telegram.org"))
_NUMBER_RE = re.compile(r"[0-9]{1,12}")
MAX_POST = 5000
MAX_TEXT = 300
MAX_NOTES = 6
#: The longest an outage was ever moved is 4½ hours; a longer move is a misunderstanding.
MAX_MOVE = 5 * 60
DAY = 24 * 60
ON_PICTURE = "Години — на картинці оператора"

_MONTH = r"(?P<number>\d{1,2})\s{1,3}(?P<month>" + "|".join(MONTHS) + r")"
_ANNOUNCED_RE = re.compile(_MONTH + r"\s{1,3}в\s{1,3}області\s{1,3}діятиме\s{1,3}Графік", re.IGNORECASE)
#: «зміни у Графіку … на 9 грудня», at night also «на 3 та 4 листопада».
_CHANGED_RE = re.compile(
    r"зміни\s{1,3}у\s{1,3}Графіку\s{1,3}погодинних\s{1,3}відключень[^\n]{0,20}?\s{1,3}на\s{1,3}"
    r"(?P<two>\d{1,2}\s{1,3}(?:та|і|й)\s{1,3})?" + _MONTH,
    re.IGNORECASE,
)
_CHANGED_TODAY_RE = re.compile(
    r"сьогодні\s{1,3}маємо\s{1,3}(?:\w{1,20}\s{1,3}){0,2}зміни\s{1,3}у\s{1,3}Графіку\s{1,3}погодинних", re.IGNORECASE
)
_NEW_PICTURE_RE = re.compile(r"оновленому\s{1,3}графіку", re.IGNORECASE)
_DISTRICTS_RE = re.compile(r"\sдля\s{1,3}([^\n]{3,150}?\sрайон(?:у|ів))\b", re.IGNORECASE)
_TIME = r"(\d{1,2}:\d{2})"
_TIME_RE = re.compile(_TIME)
_GROUP_RE = re.compile(r"(?<![\d/])([1-6])\s{0,2}/\s{0,2}([12])(?![\d/])")
_ADDED_RE = re.compile(rf"З {_TIME} до {_TIME} додатково відключа", re.IGNORECASE)
_STARTS_RE = re.compile(rf"З {_TIME} (?:додатково )?(?:починається,? відключ|відключа)", re.IGNORECASE)
_LASTS_RE = re.compile(rf"До {_TIME} (?:додатково )?(?:продовжу\w{{1,6}},? відключ|відключа)", re.IGNORECASE)
#: The picture of a post and its height as a share of the width: a table is tall, the banner is wide.
_PICTURE_RE = re.compile(r"url\('(https://([a-z0-9.-]{1,60})/file/[A-Za-z0-9_-]{1,2000}\.jpg)'\)")
_RATIO_RE = re.compile(r"padding-top:\s?(\d{1,4})(?:\.\d{1,20})?%")

#: Minutes of a day.
type Span = tuple[int, int]


class Post(NamedTuple):
    """A post about a day's schedule."""

    number: int
    published: datetime
    #: The day it is about; two for changes around midnight.
    days: tuple[date, ...]
    #: A whole new schedule (on ``picture``; ``None``: not seen), rather than changes in ``lines``.
    table: bool
    picture: str | None
    #: «Ніжинського, Прилуцького … районів»: changes only for these.
    districts: str | None
    lines: tuple[str, ...]


class Page(NamedTuple):
    posts: list[Post]
    #: The oldest post on the page, whatever it is about.
    first: int | None
    since: datetime | None


@dataclass
class _Day:
    updated: datetime
    table: int | None = None
    #: Known outages, and whether each is only possible; a queue that is not here is unknown.
    hours: dict[str, list[tuple[int, int, bool]]] = field(default_factory=dict)
    #: The lines of the changes after the table, by queue.
    changes: dict[str, list[str]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _lines(node: Node) -> list[str]:
    parts: list[str] = []
    stack: list[Node | str] = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            parts.append(item)
        elif item.tag == "br":
            parts.append("\n")
        else:
            stack.extend(reversed(item.children))
    return [" ".join(line.split()) for line in "".join(parts)[:MAX_POST].split("\n")]


def _day(match: re.Match[str], published: datetime) -> date | None:
    """The day a post means: the one nearest to when it was posted (around New Year too)."""
    # IGNORECASE also matches look-alikes .lower() keeps (U+1C82 for "о"): not a month.
    if (month := MONTHS.get(match["month"].lower())) is None:
        return None
    number, around = int(match["number"]), published.date()
    for year in (around.year, around.year + 1, around.year - 1):
        try:
            day = date(year, month, number)
        except ValueError:
            return None
        if abs(day - around) <= timedelta(days=31):
            return day
    return None


def _picture(post: Node) -> tuple[bool, str | None]:
    """Whether the post has a tall picture, and its address."""
    for wrap in post.find_all("a", cls="tgme_widget_message_photo_wrap"):
        photo = wrap.find("div", cls="tgme_widget_message_photo")
        ratio = _RATIO_RE.search(photo.attrs.get("style", "")) if photo is not None else None
        if ratio is None or int(ratio[1]) <= 100:
            continue
        address = _PICTURE_RE.search(wrap.attrs.get("style", ""))
        if address is None or address[2] not in PICTURE_HOSTS:
            log.warning("Chernihiv: a picture at an address that is not known")
            return True, None
        return True, address[1]
    return False, None


def _post(number: int, published: datetime, node: Node, lines: list[str]) -> Post | None:
    text = "\n".join(lines)
    tall, picture = _picture(node)
    if m := _ANNOUNCED_RE.search(text):
        day = _day(m, published)
        return Post(number, published, (day,), True, picture, None, ()) if day else None
    if m := _CHANGED_RE.search(text):
        if (day := _day(m, published)) is None:
            return None
        days = (day - timedelta(days=1), day) if m["two"] else (day,)
        districts = _DISTRICTS_RE.match(text, m.end())
    elif _CHANGED_TODAY_RE.search(text):
        days, districts = (published.date(),), None
    else:
        return None
    # The lines that change queues: «🕗 З 20:00 до 22:00 додатково відключається черга 3/2».
    changes = tuple(
        line.lstrip("🕗 ").rstrip(". ")
        for line in lines
        if "черг" in line.lower() and _TIME_RE.search(line) and _GROUP_RE.search(line)
    )
    # «Перевірте свій графік!» without lines: the hours are on a picture, seen here or not.
    table = districts is None and (tall or not changes or _NEW_PICTURE_RE.search(text) is not None)
    return Post(number, published, days, table, picture, districts[1] if districts else None, changes)


def parse_channel(markup: str) -> Page:
    """The posts about schedules on a page of the channel, oldest first."""
    root = parse_html(markup)
    if root.find(cls="tgme_channel_history") is None:
        fail("Chernihiv: not a Telegram channel preview")
    posts, seen = [], []
    for node in root.find_all("div", cls="tgme_widget_message"):
        number = node.attrs.get("data-post", "").rpartition("/")[2]
        body, moment = node.find("div", cls="tgme_widget_message_text"), node.find("time")
        if not _NUMBER_RE.fullmatch(number) or moment is None:
            continue
        try:
            published = datetime.fromisoformat(moment.attrs.get("datetime", "")).astimezone(KYIV)
        except (ValueError, OverflowError):  # OverflowError: out of range in Kyiv time
            continue
        seen.append((int(number), published))
        if body is not None and (post := _post(int(number), published, node, _lines(body))):
            posts.append(post)
    first, since = min(seen, default=(None, None))
    return Page(sorted(posts, key=lambda post: post.number), first, since)


def _minutes(clock: str, *, end: bool = False) -> int | None:
    hours, minutes = (int(part) for part in clock.split(":"))
    at = hours * 60 + minutes
    if minutes > 59 or at > DAY:
        return None
    return DAY if end and at == 0 else at


def _fit(line: str, outages: Iterable[Span]) -> list[Span] | None:
    """The time without power a line adds to a queue's outages; ``None`` if it does not fit them.

    An added outage across midnight ends after 24:00.
    """
    known = sorted(outages)
    if m := _ADDED_RE.match(line):
        start, end = _minutes(m[1]), _minutes(m[2], end=True)
        if start is None or end is None or start == end:
            return None
        return [(start, end if start < end else end + DAY)]
    if m := _STARTS_RE.match(line):
        if (at := _minutes(m[1])) is None or any(start < at < end for start, end in known):
            return None
        if any(start == at for start, _ in known):
            return []
        following = min((start for start, _ in known if start > at), default=None)
        if following is None and at >= DAY - 6 * 60:
            following = DAY  # it goes on into the next day, whose schedule has the rest
        return [(at, following)] if following is not None and following - at <= MAX_MOVE else None
    if m := _LASTS_RE.match(line):
        if (at := _minutes(m[1], end=True)) is None or any(start < at < end for start, end in known):
            return None
        if any(end == at for _, end in known):
            return []
        previous = max((end for _, end in known if end < at), default=None)
        if previous is None and at <= 6 * 60:
            previous = 0  # it goes on from the day before
        return [(previous, at)] if previous is not None and at - previous <= MAX_MOVE else None
    return None


def _line_day(post: Post, line: str) -> date:
    """Of «на 3 та 4 листопада», the evening hours are of the first day."""
    m = _TIME_RE.search(line)
    at = _minutes(m[1], end=line.lower().startswith("до")) if m else None
    return post.days[0] if at is not None and at >= DAY / 2 else post.days[-1]


def _apply(post: Post, line: str, days: dict[date, _Day]) -> None:
    day = _line_day(post, line)
    state, following = days[day], days.get(day + timedelta(days=1))
    possible = post.districts is not None
    if possible:
        state.notes.append(f"Зміни лише для {post.districts}: {line}"[:MAX_TEXT])
    for group in dict.fromkeys(f"{queue}.{sub}" for queue, sub in _GROUP_RE.findall(line)):
        if not possible:
            state.changes.setdefault(group, []).append(line)
        if (hours := state.hours.get(group)) is None:
            continue
        # What only some districts may have says nothing about a change for all.
        added = _fit(line, [(start, end) for start, end, maybe in hours if possible or not maybe])
        if added is None:
            if not possible:
                log.warning("Chernihiv: post %s does not fit the hours of %s: %s", post.number, group, line[:MAX_TEXT])
                del state.hours[group]
            continue
        for start, end in added:
            hours.append((start, min(end, DAY), possible))
            if end > DAY and following is not None and group in following.hours:
                following.hours[group].append((0, end - DAY, possible))


def build(posts: Iterable[Post], tables: Mapping[int, Mapping[str, list[Span] | None]]) -> dict[date, DaySchedule]:
    """Each day's schedule: its newest table (``tables`` by post) and the changes after it, oldest first."""
    days: dict[date, _Day] = {}
    for post in posts:
        if post.table:
            read = tables.get(post.number, {})
            hours = {g: [(start, end, False) for start, end in spans] for g, spans in read.items() if spans is not None}
            days[post.days[-1]] = _Day(post.published, post.number, hours)
            continue
        for day in post.days:
            days.setdefault(day, _Day(post.published)).updated = post.published
        for line in post.lines:
            _apply(post, line, days)

    schedules = {}
    for day, state in sorted(days.items()):
        groups, unknown = {}, {}
        for group in GROUPS:
            if (known := state.hours.get(group)) is not None:
                groups[group] = merge_outages(
                    Outage(at_minute(day, start), at_minute(day, end), possible) for start, end, possible in known
                )
                continue
            text = ON_PICTURE
            if found := state.changes.get(group):
                text += "; зміни: " + "; ".join(found)
            unknown[group] = text[:MAX_TEXT]
        image_url = POST_URL.format(number=state.table) if state.table is not None else None
        notes = tuple(state.notes[-MAX_NOTES:])
        schedules[day] = DaySchedule(day, state.updated, groups, unknown, notes, image_url)
    return schedules


class Chernihiv(Provider):
    hosts = frozenset({"t.me"}) | PICTURE_HOSTS
    min_interval = 300
    kind = Kind.TELEGRAM
    page = URL

    def __init__(self) -> None:
        # Tables by picture and day (``None``: not readable). The picture of an address never
        # changes: no need to download and read it on every poll.
        self._tables: dict[tuple[str, date], dict[str, list[Span] | None] | None] = {}

    async def fetch(self, http: Fetcher, now: datetime) -> dict[date, DaySchedule]:
        today = now.astimezone(KYIV).date()
        days = (today, today + timedelta(days=1))
        posts, first, since = await asyncio.to_thread(parse_channel, (await http.get(URL)).text())
        if (
            first is not None
            and since is not None
            and since > at_minute(today - timedelta(days=1), DAY // 2)
            and not any(post.table and post.days[-1] == today for post in posts)
        ):
            # So many posts since that yesterday's with today's table is on the page before.
            older = await http.get(URL, params={"before": str(first)})
            posts = (await asyncio.to_thread(parse_channel, older.text())).posts + posts

        newest = {post.days[-1]: post for post in posts if post.table and post.days[-1] in days}
        read, tables = {}, {}
        for day, post in newest.items():
            if post.picture is None:
                continue
            key = (post.picture, day)
            if key not in self._tables:
                jpeg = (await http.get(post.picture)).body
                try:
                    # Reading takes most of a second of CPU: keep it off the event loop.
                    table = await asyncio.to_thread(parse_image, jpeg, day)
                except SourceFormatError as err:
                    log.warning("%s (post %s)", err, post.number)
                    table = None
                self._tables[key] = table
            read[key] = self._tables[key]
            tables[post.number] = read[key] or {}
        self._tables = read
        return {day: s for day, s in build(posts, tables).items() if day in days}
