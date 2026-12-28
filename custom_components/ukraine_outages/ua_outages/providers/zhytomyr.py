"""Zhytomyroblenergo: the coloured table on ``https://www.ztoe.com.ua/unhooking-search.php``.

The page (windows-1251) says "Дата оновлення інформації - 16:30 18.10.2026", then per day a
header cell ``<td colspan="48"><b>18.10.2026</b></td>`` and a row per subqueue: a link
``pidcherga_id=N`` labelled "1.1" and 48 half-hour cells, ``background: #ffffff`` with power
and ``#ff3333`` without.

While hourly schedules do not apply, the page has neither tables nor the search, only an
announcement: «Графіки погодинних відключень електроенергії наразі не діють» (with «аварійні
знеструмлення» when emergency outages replace them, as on 22.10.2026). Then every group gets
``EMERGENCY`` for today, or nothing is published; the address search raises ``NotApplied``.

The same page finds the group of an address with GET parameters: ``?rem_id=`` fills the
settlements select, ``&naspunkt_id=`` the streets, and ``&vulica_id=…&all=1`` lists every row
for the street: settlement, street, houses ("49, 55, 53"), queue, subqueue and a note
("побутові споживачі" or "непобутові (юридичні) споживачі").

The site tells clients apart by User-Agent and shows some of them, our own name included, another
page: today's date and a fresh update time, but the same made-up hours every day, and a search that
does not answer (issue #20). The operator lets programs read the schedule as ``curl/8`` (its answer
by email, December 2026), so both the schedule and the search ask with that name.

Before each day's table stands its number: ``<!--0<br>-->`` for today, ``<!--1<br>-->`` for tomorrow.
The made-up page has a single table, today's, under the number of tomorrow's. Should the site show
it to us again, it is ``SourceBlocked``, none of its hours are used, and the schedule comes from the
open mirror outage-data-ua, which has Zhytomyr since 26.12.2026.
"""

from __future__ import annotations

import asyncio
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import date, datetime

from ..http import Fetcher
from ..models import EMERGENCY, KYIV, DaySchedule, Outage, Slot, outages_from_slots
from ._address import MAX_ENTRIES, clean_label, numeric_id, pick, require_id
from ._html import Node, parse_html
from .base import (
    AddressLookup, Choice, Kind, NotApplied, Provider, Resolution, SearchUnavailable, SourceBlocked, Step, fail,
)
from .dtek import OutageDataUa

URL = "https://www.ztoe.com.ua/unhooking-search.php"
#: The User-Agent the operator allows programs; for this site only.
USER_AGENT = "curl/8"
COLORS = {"#ffffff": Slot.ON, "#ff3333": Slot.OFF}
_DATE_RE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})")
_UPDATED_RE = re.compile(r"Дата оновлення інформації\s{0,5}-\s{0,5}(\d{2}):(\d{2})\s{1,5}(\d{2})\.(\d{2})\.(\d{4})")
_GROUP_RE = re.compile(r"\d\.\d")
_BACKGROUND_RE = re.compile(r"background:\s{0,3}(#[0-9a-fA-F]{6})")
_NOT_APPLIED_RE = re.compile(r"Графіки\s{1,3}погодинних\s{1,3}відключень[^.]{0,80}?не\s{1,3}діють", re.IGNORECASE)
_EMERGENCY_RE = re.compile(r"аварійн", re.IGNORECASE)
GROUPS = tuple(f"{q}.{s}" for q in range(1, 7) for s in (1, 2))
_DAY_NUMBER_RE = re.compile(r"<!--\s{0,3}([01])\s{0,3}<br>\s{0,3}-->")
#: The made-up hours (the same on 21, 22, 25, 26 and 27.12.2026), in case the numbers go away.
MADE_UP = {
    "1.1": ((12, 16), (20, 24)), "1.2": ((12, 16), (20, 22)),
    "2.1": ((6, 8), (16, 20)), "2.2": ((6, 8), (16, 20)),
    "3.1": ((12, 16), (22, 24)), "3.2": ((6, 8), (12, 16), (22, 24)),
    "4.1": ((8, 12), (16, 20)), "4.2": ((8, 12), (16, 20)),
    "5.1": ((8, 12), (16, 20)), "5.2": ((8, 12), (16, 20)),
    "6.1": ((12, 16), (20, 22)), "6.2": ((12, 16), (20, 22)),
}


def _made_up(day: date, groups: dict[str, tuple[Outage, ...]]) -> bool:
    return groups == {
        g: outages_from_slots(day, [Slot.OFF if any(a <= i / 2 < b for a, b in hours) else Slot.ON for i in range(48)])
        for g, hours in MADE_UP.items()
    }


BLOCKED = "Zhytomyr: the site shows automated clients made-up hours instead of the schedule"


def _for_bots(page: str) -> bool:
    """The page with made-up hours: tomorrow's number without today's."""
    return set(_DAY_NUMBER_RE.findall(page)) == {"1"}


def _not_applied(root: Node) -> bool:
    """The page announces that hourly schedules do not apply now."""
    return _NOT_APPLIED_RE.search(root.text(5000)) is not None


def _cells(row: Node) -> list[Node]:
    return [c for c in row.children if isinstance(c, Node) and c.tag == "td"]


def _day(text: str) -> date | None:
    """The day of a table's header, if it is exactly a date."""
    if not (m := _DATE_RE.fullmatch(text)):
        return None
    try:
        return date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:
        return None


def parse(page: str, today: date | None = None) -> dict[date, DaySchedule]:
    """The tables by day; while schedules do not apply, ``today`` with every group's explanation
    (emergency outages) or nothing."""
    if _for_bots(page):
        raise SourceBlocked(BLOCKED)
    root = parse_html(page)
    updated = None
    if m := _UPDATED_RE.search(root.text()):
        try:
            updated = datetime(int(m[5]), int(m[4]), int(m[3]), int(m[1]), int(m[2]), tzinfo=KYIV)
        except ValueError:
            pass

    days: dict[date, tuple[dict[str, tuple[Outage, ...]], dict[str, str]]] = {}
    day: date | None = None
    for row in root.iter():
        if row.tag == "table":
            day = None  # a date is for the rows of its own table
        if row.tag != "tr":
            continue
        cells = _cells(row)
        label = next(
            (
                c.text()
                for c in cells
                if _GROUP_RE.fullmatch(c.text()) and any("pidcherga_id" in a.attrs.get("href", "") for a in c.find_all("a"))
            ),
            None,
        )
        if label is None:
            # A date we can't read ends the day above it all the same: the rows below are not that day's.
            if dated := next((text for c in cells if _DATE_RE.search(text := c.text(100))), None):
                day = _day(dated)
            continue
        if day is None:
            fail("Zhytomyr: schedule rows without a date we can read")
        groups, unknown = days.setdefault(day, ({}, {}))
        if label in groups or label in unknown:
            fail(f"Zhytomyr: queue {label} twice for {day}")
        colors = [m[1].lower() for c in cells if (m := _BACKGROUND_RE.search(c.attrs.get("style", "")))]
        states = [COLORS.get(color) for color in colors[-48:]]
        if len(states) != 48 or None in states:
            unknown[label] = "Нерозпізнаний графік"
        else:
            groups[label] = outages_from_slots(day, states)  # type: ignore[arg-type]
    if not days:
        if _not_applied(root):
            if today is not None and _EMERGENCY_RE.search(root.text(5000)):
                return {today: DaySchedule(today, updated, {}, dict.fromkeys(GROUPS, EMERGENCY), (EMERGENCY,))}
            return {}
        fail("Zhytomyr: no schedule tables on the page")
    if any(_made_up(d, groups) for d, (groups, _) in days.items()):
        raise SourceBlocked(BLOCKED)
    return {
        d: DaySchedule(d, updated, groups, unknown)
        for d, (groups, unknown) in sorted(days.items())
        if groups or unknown
    }


class Zhytomyr(Provider):
    hosts = frozenset({"www.ztoe.com.ua"})
    ukraine_only = True  # often times out from GitHub's runners (5 of 21 checks on 14–20.12.2026)
    min_interval = 300
    kind = Kind.PAGE
    page = URL

    async def fetch(self, http: Fetcher, now: datetime) -> dict[date, DaySchedule]:
        http.set_user_agent(USER_AGENT)
        resp = await http.get(URL)
        return await asyncio.to_thread(parse, resp.text("cp1251"), now.astimezone(KYIV).date())


class ZhytomyrMirror(OutageDataUa):
    """The mirror reads the same site, so it may be shown the made-up hours some day too."""

    def __init__(self) -> None:
        super().__init__("zhytomyr")

    async def fetch(self, http: Fetcher, now: datetime) -> dict[date, DaySchedule]:
        days = await super().fetch(http, now)
        if any(_made_up(d, s.groups) for d, s in days.items()):
            raise SourceBlocked("outage-data-ua: Zhytomyr's made-up hours instead of the schedule")
        return days


_SELECTS = ("rem_id", "naspunkt_id", "vulica_id")
HOUSEHOLD = "побутові"


def parse_select(page: str, name: str) -> list[Choice]:
    """Options of ``<select name=…>`` on the search page, without the "Оберіть…" placeholder."""
    root = parse_html(page)
    select = next((s for s in root.find_all("select") if s.attrs.get("name") == name), None)
    if select is None:
        if _not_applied(root):
            raise NotApplied("Zhytomyr: no address search while hourly schedules do not apply")
        fail(f"Zhytomyr: no {name} list on the page")
    choices = []
    for option in select.find_all("option")[:MAX_ENTRIES]:
        if (id_ := numeric_id(option.attrs.get("value"))) and id_ != "0" and (label := clean_label(option.text())):
            choices.append(Choice(id_, label))
    return choices


def chosen(page: str, name: str) -> str | None:
    """The option of ``<select name=…>`` the page shows as chosen, if any."""
    select = next((s for s in parse_html(page).find_all("select") if s.attrs.get("name") == name), None)
    if select is None:
        return None
    return next((o.attrs.get("value") for o in select.find_all("option") if "selected" in o.attrs), None)


def parse_street(page: str) -> dict[str, dict[str, Counter[str]]]:
    """House → household / other consumers → queues ("4.1", or the note when it is not a queue)."""
    houses: dict[str, dict[str, Counter[str]]] = defaultdict(lambda: defaultdict(Counter))
    columns: dict[str, int] = {}
    for row in parse_html(page).find_all("tr")[:MAX_ENTRIES]:
        cells = [c.text() for c in row.children if isinstance(c, Node) and c.tag == "td"]
        if "Будинки" in cells and "Черга" in cells and "Підчерга" in cells:
            columns = {name: cells.index(name) for name in ("Будинки", "Черга", "Підчерга", "Примітка") if name in cells}
            continue
        if not columns or len(cells) <= max(columns.values()):
            continue
        queue, subqueue = cells[columns["Черга"]], cells[columns["Підчерга"]]
        digits = re.fullmatch(r"[0-9]{1,2}", queue) and re.fullmatch(r"[0-9]{1,2}", subqueue)
        group = f"{int(queue)}.{int(subqueue)}" if digits else None
        value = group or ("не вимикається" if "не вимикається" in queue.lower() else clean_label(queue, 40) or "?")
        note = cells[columns["Примітка"]] if "Примітка" in columns else ""
        kind = "household" if HOUSEHOLD in note and "непобутові" not in note else "other"
        for house in cells[columns["Будинки"]].split(","):
            if label := clean_label(house, 30):
                houses[label][kind][value] += 1
    return {house: dict(kinds) for house, kinds in houses.items()}


def resolution(kinds: dict[str, Counter[str]]) -> Resolution:
    """Queues of household consumers if the house has any, else of everyone in it."""
    values = kinds.get("household") or sum(kinds.values(), Counter())
    groups = tuple(v for v, _ in values.most_common() if re.fullmatch(r"[0-9]\.[0-9]", v))
    other = tuple(v for v, _ in values.most_common() if v not in groups)
    return Resolution(groups, other)


class ZhytomyrLookup(AddressLookup):
    hosts = frozenset({"www.ztoe.com.ua"})
    ukraine_only = True  # the same site as the schedule
    steps = (
        Step("Оберіть РЕМ Житомиробленерго (район)", browse=True, in_label=False),
        Step("Напишіть назву населеного пункту", "Житомир", browse=True),
        Step("Напишіть назву вулиці", "Київська", browse=True),
        Step("Напишіть номер будинку", "49", browse=True, house=True),
    )

    async def _page(self, http: Fetcher, path: Sequence[str]) -> str:
        params = {name: require_id(id_) for name, id_ in zip(_SELECTS, path, strict=False)}
        if len(path) == 3:
            params["all"] = "1"  # every row, not the first ten
        http.set_user_agent(USER_AGENT)
        return (await http.get(URL, params=params)).text("cp1251")

    async def options(self, http: Fetcher, path: Sequence[str], query: str) -> list[Choice]:
        page = await self._page(http, path)
        self._check_answered(page, path)
        if len(path) == 3:
            if not (houses := parse_street(page)) and _not_applied(parse_html(page)):
                raise NotApplied("Zhytomyr: no address search while hourly schedules do not apply")
            return pick((Choice(h, h) for h in houses), query)
        return pick(parse_select(page, _SELECTS[len(path)]), query)

    @staticmethod
    def _check_answered(page: str, path: Sequence[str]) -> None:
        """The page shows what was asked as chosen; since 25.11.2026 the site may answer the same
        page whatever is asked (the one with made-up hours), and that is not "nothing found"."""
        if _for_bots(page):
            raise SearchUnavailable("Zhytomyr: the site's address search does not answer automated clients")
        if path and not _not_applied(parse_html(page)) and chosen(page, _SELECTS[0]) != path[0]:
            raise SearchUnavailable("Zhytomyr: the site's address search does not answer (same page for any district)")

    async def resolve(self, http: Fetcher, path: Sequence[str]) -> Resolution:
        if len(path) != len(self.steps):
            raise ValueError("incomplete address")
        page = await self._page(http, path[:3])
        self._check_answered(page, path[:3])
        kinds = parse_street(page).get(path[3])
        if kinds is None:
            raise ValueError("no such house")
        return resolution(kinds)
