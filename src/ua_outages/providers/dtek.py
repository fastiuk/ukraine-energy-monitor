"""DTEK schedules: the ``DisconSchedule.fact`` grid on dtek-*.com.ua and its outage-data-ua mirror.

::

    DisconSchedule.fact = {"data": {"1792270800": {"GPV1.1": {"1": "yes", ..., "20": "first", "24": "no"}}},
                           "update": "18.10.2026 14:59", "today": 1792270800}

Day keys are the Unix time of Kyiv midnight; hour keys 1–24 each cover one hour. ``first`` /
``second`` mean no power in that half of the hour, ``m*`` / ``maybe`` that there may be none.
With nothing published ``data`` is an empty list.

During emergency outages the grid keeps its hours, and only the banner over the page says that they
do not apply (``apply_banner``; ``attention.text`` in the mirror)::

    За наказом НЕК Укренерго введені екстрені відключення електроенергії. Графіки відключень при
    цьому не діють.                                          (Kyiv, since 23.12.2026)
    За наказом НЕК Укренерго сьогодні діють стабілізаційні відключення електроенергії. У м. Дніпро та
    Дніпровському районі введені екстрені відключення.       (Dnipro, 23.12.2026: a part only)

While DTEK's pages give nothing the mirror fills its files from a reserve, with words of its own (since 30.12.2026)::

    Екстрені відключення. Плановий графік не діє.
    На частині території діють екстрені відключення. Графік може не діяти.
    Повідомлено про аварію або масові відключення. Графік може не діяти.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

from ..http import FetchError, Fetcher
from ..models import EMERGENCY, KYIV, DaySchedule, Outage, Slot, outages_from_slots
from ._text import MAX_NOTE, html_lines
from .base import Kind, Provider, SourceBlocked, fail

#: Hour value → its two half-hour cells.
HOUR_STATES = {
    "yes": (Slot.ON, Slot.ON),
    "no": (Slot.OFF, Slot.OFF),
    "first": (Slot.OFF, Slot.ON),
    "second": (Slot.ON, Slot.OFF),
    "maybe": (Slot.MAYBE, Slot.MAYBE),
    "mfirst": (Slot.MAYBE, Slot.ON),
    "msecond": (Slot.ON, Slot.MAYBE),
}
MAX_DAYS = 7
MAX_GROUPS = 300
_GPV_RE = re.compile(r"GPV(\d{1,4})\.(\d{1,2})")
_UPDATE_RE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4}) (\d{2}):(\d{2})")

MAX_BANNER = 5000
_EMERGENCY = r"(?:екстрен|аварійн)\w{0,4}\s{1,3}відключен\w{0,3}"
_EMERGENCY_RE = re.compile(_EMERGENCY, re.IGNORECASE)
_IN_FORCE_RE = re.compile(r"введен|запроваджен|застосов|діють", re.IGNORECASE)
_NOT_NOW_RE = re.compile(
    r"скасован|припинен|завершен|можлив|можуть|якщо|у\s{1,3}разі|під\s{1,3}час\s{1,3}" + _EMERGENCY + "|"
    + _EMERGENCY + r"\s{1,3}(?:(?:вже|більше)\s{1,3})?не\s",
    re.IGNORECASE,
)
_GRID = r"графік\w{0,3}(?:\s{1,3}\w{1,20}){0,3}\s{1,3}"
_NO_GRID_RE = re.compile(_GRID + r"не\s{1,3}ді(?:є|ють)", re.IGNORECASE)
_DOUBT_RE = re.compile(_GRID + r"мож(?:е|уть)\s{1,3}не\s{1,3}дія", re.IGNORECASE)
#: A part of the network, not all of it ("області" may be all of it).
_PLACE_RE = re.compile(r"(?<!\w)(?:м|с|смт)\.|(?<!\w)(?:міст|сел|частин)|район|громад", re.IGNORECASE)
#: The end of a sentence, but not the dot of "м. Дніпро".
_SENTENCE_RE = re.compile(r"(?<!\bм)(?<!\bс)(?<!\bсмт)[.!?]\s{1,5}|\n")

GroupMap = Callable[[str], str | None]


def plain_groups(key: str) -> str | None:
    """"GPV4.2" → "4.2"; skips ЦЕК's GPV1001.1… that DnEM pages carry too."""
    if (m := _GPV_RE.fullmatch(key)) and int(m[1]) < 1000:
        return f"{m[1]}.{m[2]}"
    return None


def cek_groups(key: str) -> str | None:
    """ЦЕК groups on DnEM pages: "GPV1003.2" → "3.2"."""
    if (m := _GPV_RE.fullmatch(key)) and 1001 <= int(m[1]) <= 1099:
        return f"{int(m[1]) - 1000}.{m[2]}"
    return None


def _hours(day: date, hours: Any) -> tuple[Outage, ...] | None:
    if not isinstance(hours, dict):
        return None
    slots: list[Slot] = []
    for hour in range(1, 25):
        states = HOUR_STATES.get(hours.get(str(hour)))
        if states is None:
            return None
        slots += states
    return outages_from_slots(day, slots)


def _day(stamp: Any) -> date:
    """DTEK names a day by the Unix time of its Kyiv midnight."""
    try:
        return datetime.fromtimestamp(int(stamp), UTC).astimezone(KYIV).date()
    except (TypeError, ValueError, OverflowError, OSError):
        fail(f"DTEK: bad day {str(stamp)[:20]!r}")


def parse_fact(fact: Any, groups: GroupMap = plain_groups) -> dict[date, DaySchedule]:
    if not isinstance(fact, dict) or "data" not in fact:
        fail("DTEK: fact has no data")
    data = fact["data"]
    if data == []:
        return {}
    if not isinstance(data, dict) or len(data) > MAX_DAYS:
        fail("DTEK: fact data is not a day map")
    updated = None
    if isinstance(fact.get("update"), str) and (m := _UPDATE_RE.fullmatch(fact["update"])):
        try:
            updated = datetime(int(m[3]), int(m[2]), int(m[1]), int(m[4]), int(m[5]), tzinfo=KYIV)
        except ValueError:
            pass

    schedules = {}
    for stamp, day_groups in data.items():
        day = _day(stamp)
        if not isinstance(day_groups, dict) or len(day_groups) > MAX_GROUPS:
            fail("DTEK: day is not a group map")
        parsed: dict[str, tuple[Outage, ...]] = {}
        unknown: dict[str, str] = {}
        for key, hours in day_groups.items():
            if (group := groups(key)) is None:
                continue
            outages = _hours(day, hours)
            if outages is None:
                unknown[group] = "Нерозпізнаний графік"
            else:
                parsed[group] = outages
        if parsed or unknown:
            schedules[day] = DaySchedule(day, updated, parsed, unknown)
    return dict(sorted(schedules.items()))


def read_banner(text: str) -> tuple[bool, tuple[str, ...]]:
    """Whether emergency outages replace the schedule of the whole network, and what else the banner
    says of them: of a part of it, or in words not known here, which are shown as they are, like
    a warning that the schedule may not apply and the sentence before it, which says why."""
    sentences = [" ".join(s.split()) for s in _SENTENCE_RE.split(text[:MAX_BANNER])]
    no_grid = any(map(_NO_GRID_RE.search, sentences))
    everywhere, notes = False, []
    for before, sentence in zip(["", *sentences], sentences, strict=False):
        if _EMERGENCY_RE.search(sentence):
            in_force = no_grid or _IN_FORCE_RE.search(sentence)
            if in_force and not _NOT_NOW_RE.search(sentence) and not _PLACE_RE.search(sentence):
                everywhere = True
            else:
                notes.append(sentence)
        elif _DOUBT_RE.search(sentence):
            notes += filter(None, (before, sentence))
    return everywhere, tuple(dict.fromkeys(n.rstrip(".!?")[:MAX_NOTE] + "." for n in notes))[:3]


def apply_banner(
    schedules: Mapping[date, DaySchedule], text: Any, *, keep_hours: bool = False
) -> dict[date, DaySchedule]:
    """The schedules as the banner leaves them: with emergency outages in the whole network no hours,
    for every day, like YASNO's "EmergencyShutdowns"; otherwise, or with ``keep_hours``, only a note."""
    everywhere, notes = read_banner(text) if isinstance(text, str) else (False, ())
    if everywhere and keep_hours:
        notes = (EMERGENCY,)
    elif everywhere:
        return {
            day: replace(s, groups={}, unknown=dict.fromkeys(s.mentioned_groups(), EMERGENCY), notes=(EMERGENCY,))
            for day, s in schedules.items()
        }
    return {day: replace(s, notes=notes) for day, s in schedules.items()} if notes else dict(schedules)


def extract_banner(page: str) -> str:
    """The text of the pop-up over a shutdowns page; empty without one."""
    start = page.find("m-attention__text")
    start = page.find(">", start, start + 500) + 1 if start >= 0 else 0
    if not start:
        return ""
    end = page.find("</div>", start, start + 4 * MAX_BANNER)
    return "\n".join(html_lines(page[start : end if end >= 0 else start + 4 * MAX_BANNER]))


def extract_fact(page: str) -> Any:
    """The JSON assigned to ``DisconSchedule.fact`` in a shutdowns page."""
    marker = "DisconSchedule.fact"
    start = page.find(marker)
    if start < 0:
        if "Incapsula" in page or "_Incapsula_Resource" in page:
            raise SourceBlocked("DTEK: the page is blocked by Imperva")
        fail("DTEK: no DisconSchedule.fact in the page")
    brace = page.find("{", start, start + 100)
    if brace < 0:
        fail("DTEK: DisconSchedule.fact is not an object")
    try:
        fact, _ = json.JSONDecoder().raw_decode(page, brace)
    except ValueError as err:
        fail(f"DTEK: DisconSchedule.fact is not JSON ({err})")
    return fact


def parse_page(page: str, groups: GroupMap = plain_groups) -> dict[date, DaySchedule]:
    return apply_banner(parse_fact(extract_fact(page), groups), extract_banner(page))


class DtekPage(Provider):
    """A dtek-{network}.com.ua shutdowns page that is not behind a hard Imperva block."""

    #: The page itself checks for updates every 5 minutes; robots.txt asks bots to stay away,
    #: so never poll more often than a visitor's browser would.
    min_interval = 300

    def __init__(self, network: str, groups: GroupMap = plain_groups) -> None:
        if not re.fullmatch(r"[a-z]{2,5}", network):
            raise ValueError(f"Bad DTEK network {network!r}")
        self.network = network
        self.groups = groups
        self.url = f"https://www.dtek-{network}.com.ua/ua/shutdowns"

    @property
    def link(self) -> str:
        return self.url

    @property
    def hosts(self) -> frozenset[str]:  # type: ignore[override]
        return frozenset({f"www.dtek-{self.network}.com.ua"})

    @property
    def name(self) -> str:
        return f"DTEK {self.network.upper()}"

    async def fetch(self, http: Fetcher, now: datetime) -> dict[date, DaySchedule]:
        resp = await http.get(self.url, headers={"Accept": "text/html", "Accept-Language": "uk"})
        return await asyncio.to_thread(parse_page, resp.text(), self.groups)


MIRROR_URL = "https://raw.githubusercontent.com/uapowerguardkit/outage-data-ua/main/data/{region}.json"
#: Since 21.12.2026 the mirror writes a file only when the schedule changed, so a file's age says
#: nothing. But DTEK's ``today`` moves on every midnight and the mirror follows within minutes:
#: a file that is still on yesterday this long after midnight is no longer updated.
MIRROR_ROLLOVER = timedelta(hours=1)


def parse_mirror(
    payload: Any, now: datetime, groups: GroupMap = plain_groups, *, after_page: bool = False
) -> dict[date, DaySchedule]:
    if not isinstance(payload, dict):
        fail("outage-data-ua: expected an object")
    status = payload.get("lastUpdateStatus")
    if isinstance(status, dict) and status.get("ok") is False:
        raise FetchError(f"outage-data-ua: the mirror's last update failed (code {status.get('code')!r})")
    fact = payload.get("fact")
    schedules = parse_fact(fact, groups)
    if (today := _day(fact.get("today"))) < (now - MIRROR_ROLLOVER).astimezone(KYIV).date():
        raise FetchError(f"outage-data-ua: the mirror stopped on {today.isoformat()}")
    attention, meta = payload.get("attention"), payload.get("meta")
    reserve = isinstance(meta, dict) and meta.get("fallback") is True
    text = attention.get("text") if isinstance(attention, dict) else attention
    return apply_banner(schedules, text, keep_hours=after_page and reserve)


class OutageDataUa(Provider):
    """github.com/uapowerguardkit/outage-data-ua (MIT): other operators' data in DTEK's format, for sites closed to us."""

    hosts = frozenset({"raw.githubusercontent.com"})
    kind = Kind.PAGE
    kind = Kind.MIRROR
    page = "https://github.com/uapowerguardkit/outage-data-ua"
    #: raw.githubusercontent.com caches files for 5 minutes.
    min_interval = 300

    def __init__(self, region: str, groups: GroupMap = plain_groups, *, after_page: bool = False) -> None:
        """``after_page``: DTEK's own page is the source before this one. The mirror's reserve knows of
        emergency outages from DTEK's channel, and the page may say nothing of them (Odesa, 30.12.2026):
        here they are a note beside the hours, or each time the page fails everyone would be told
        that the schedule is off, and minutes later that it is back."""
        if not re.fullmatch(r"[a-z-]{2,20}", region):
            raise ValueError(f"Bad outage-data-ua region {region!r}")
        self.region = region
        self.groups = groups
        self.after_page = after_page

    @property
    def name(self) -> str:
        return f"outage-data-ua {self.region}"

    async def fetch(self, http: Fetcher, now: datetime) -> dict[date, DaySchedule]:
        resp = await http.get(MIRROR_URL.format(region=self.region))
        return parse_mirror(resp.json(), now, self.groups, after_page=self.after_page)
