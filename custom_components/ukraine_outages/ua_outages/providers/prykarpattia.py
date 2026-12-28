"""Prykarpattiaoblenergo (Ivano-Frankivsk): ``GET https://be-svitlo.oe.if.ua/schedule-by-queue?queue=1.1``.

::

    [{"eventDate": "17.10.2026",
      "queues": {"1.1": [{"shutdownHours": "10:00-12:00", "from": "10:00", "to": "12:00", "status": 1}]},
      "createdAt": "17.10.2026 09:48", "scheduleApprovedSince": "17.10.2026 18:54"}]

Like the site: a queue with intervals has outages, an empty list on a listed day means power
all day, a missing queue means no data. A response may carry more queues than asked for;
only the queues still missing are requested.

The queue of an address, as the site's own form asks for it: ``POST /schedule-by-search`` with
``accountNumber=&userSearchChoice=pob&address=<town>,<street>,<house>`` →

    200 {"current": {"hasQueue": "yes", "queue": "4", "subQueue": "1", "note": "…"}, "schedule": […]}
    300 {"current": {"hasQueue": "many", "possibleQueues": ["1.1", "1.2"], …}}
    404 {"current": {"queue": "", "note": "Інформація по вказаній адресі … не знайдена"}}

There is no directory of towns or streets. Case does not matter; town and street match by any part
of the name, without "м." or "вул."; the house matches whole, its letter written without a hyphen
("136А").
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from ..http import Fetcher
from ..models import KYIV, DaySchedule, Outage
from ._address import clean_query, normalize_group, plain_apostrophes, strip_kind
from ._text import parse_intervals
from .base import AddressLookup, Choice, Kind, Provider, Resolution, Step, fail

URL = "https://be-svitlo.oe.if.ua/schedule-by-queue"
SEARCH_URL = "https://be-svitlo.oe.if.ua/schedule-by-search"
GROUPS = tuple(f"{q}.{s}" for q in range(1, 7) for s in (1, 2))
_DATE_RE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})")
_STAMP_RE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4}) (\d{2}):(\d{2})")
_TIME_RE = re.compile(r"\d{1,2}:\d{2}")


def _stamp(value: Any) -> datetime | None:
    if isinstance(value, str) and (m := _STAMP_RE.fullmatch(value.strip())):
        try:
            return datetime(int(m[3]), int(m[2]), int(m[1]), int(m[4]), int(m[5]), tzinfo=KYIV)
        except ValueError:
            return None
    return None


def merge_response(payload: Any, schedules: dict[date, DaySchedule]) -> None:
    """Add the days and queues of one response to ``schedules``."""
    if not isinstance(payload, list) or len(payload) > 7:
        fail("Prykarpattia: expected a list of days")
    for item in payload:
        if not isinstance(item, dict):
            continue
        if not (m := _DATE_RE.fullmatch(str(item.get("eventDate")))):
            fail("Prykarpattia: day without a valid eventDate")
        try:
            day = date(int(m[3]), int(m[2]), int(m[1]))
        except ValueError:
            fail("Prykarpattia: invalid eventDate")
        queues = item.get("queues")
        if not isinstance(queues, dict):
            continue
        current = schedules.get(day) or DaySchedule(day)
        groups, unknown = dict(current.groups), dict(current.unknown)
        for group, intervals in queues.items():
            if group not in GROUPS or group in groups or group in unknown:
                continue
            outages = _intervals(day, intervals)
            if outages is None:
                unknown[group] = "Нерозпізнаний графік"
            else:
                groups[group] = outages
        updated = _stamp(item.get("scheduleApprovedSince")) or _stamp(item.get("createdAt"))
        schedules[day] = DaySchedule(day, updated or current.updated_at, groups, unknown)


def _intervals(day: date, intervals: Any) -> tuple[Outage, ...] | None:
    if not isinstance(intervals, list) or len(intervals) > 48:
        return None
    if not intervals:
        return ()
    parts = []
    for i in intervals:
        if not isinstance(i, dict) or not (
            _TIME_RE.fullmatch(str(i.get("from"))) and _TIME_RE.fullmatch(str(i.get("to")))
        ):
            return None
        parts.append(f"{i['from']}-{i['to']}")
    return parse_intervals(day, "; ".join(parts))


class Prykarpattia(Provider):
    hosts = frozenset({"be-svitlo.oe.if.ua"})
    min_interval = 300
    kind = Kind.API
    page = f"{URL}?queue=1.1"  # one queue per request: the first, as an example

    async def fetch(self, http: Fetcher, now: datetime) -> dict[date, DaySchedule]:
        schedules: dict[date, DaySchedule] = {}
        for group in GROUPS:
            if schedules and all(s.mentions(group) for s in schedules.values()):
                continue
            resp = await http.get(URL, params={"queue": group}, headers={"Accept": "application/json"})
            merge_response(resp.json(), schedules)
            if not schedules:
                break  # nothing published for any day
        return dict(sorted(schedules.items()))


#: What may go into a search: no commas (they part town, street and house) and nothing a name or a
#: house number never has.
_NAME_RE = re.compile(r"[^\W_](?:[^\W_]|[ .'()/-])*")
_HOUSE_RE = re.compile(r"[0-9](?:[^\W_]|[ ./-])*")
_DASHES = str.maketrans(dict.fromkeys("‐‑‒–—−", "-"))
#: "136-А", "136 а": the site knows them as "136А".
_HOUSE_LETTER_RE = re.compile(r"(?<=[0-9])[ -]+(?=[^\W\d_])")
#: The oblast's centre is often typed without its hyphen, which the site does not find.
_CENTRE_RE = re.compile(r"івано[ -]*франківськ", re.IGNORECASE)


def place(text: str) -> str | None:
    """A town or street as the site searches for it, or None when it can't be a name."""
    name = strip_kind(plain_apostrophes(clean_query(text)).translate(_DASHES))
    if _CENTRE_RE.fullmatch(name):
        return "Івано-Франківськ"
    return name if _NAME_RE.fullmatch(name) else None


def house(text: str) -> str | None:
    """ "буд. 136-а" → "136А"; None when it can't be a house number."""
    typed = strip_kind(clean_query(text).translate(_DASHES)).lstrip("№ ")
    number = _HOUSE_LETTER_RE.sub("", typed).upper()
    return number if _HOUSE_RE.fullmatch(number) else None


def parse_search(status: int, payload: Any) -> Resolution | None:
    """The queues of an address; None when the site knows no such address."""
    current = payload.get("current") if isinstance(payload, dict) else None
    if not isinstance(current, dict) or not isinstance(current.get("note"), str):
        fail("Prykarpattia: unexpected answer to an address search")
    if current.get("hasQueue") == "many":
        possible = current.get("possibleQueues")
        if not isinstance(possible, list) or not possible or len(possible) > 2 * len(GROUPS):
            fail("Prykarpattia: many queues, but none named")
        values = possible
    elif current.get("hasQueue") == "yes":
        values = [f"{current.get('queue')}.{current.get('subQueue')}"]
    elif status == 404:
        return None
    else:
        fail("Prykarpattia: neither a queue nor \"not found\"")
    groups = tuple(dict.fromkeys(g for v in values if (g := normalize_group(v)) in GROUPS))
    if not groups:
        fail("Prykarpattia: unknown queues")
    return Resolution(groups)


class PrykarpattiaLookup(AddressLookup):
    hosts = frozenset({"be-svitlo.oe.if.ua"})
    request_gap = 1.0
    free_text = True
    steps = (
        Step("Напишіть повну назву населеного пункту", "Калуш"),
        Step("Напишіть назву вулиці (якщо вона на честь людини, лише прізвище)", "Грушевського"),
        Step("Напишіть номер будинку", "1", house=True),
    )

    async def _search(self, http: Fetcher, path: Sequence[str]) -> Resolution | None:
        town, street, number = place(path[0]), place(path[1]), house(path[2])
        if not (town and street and number):
            raise ValueError("not an address")
        data = {"accountNumber": "", "userSearchChoice": "pob", "address": f"{town},{street},{number}"}
        resp = await http.post(SEARCH_URL, data=data, headers={"Accept": "application/json"}, answers=(404,))
        return parse_search(resp.status, resp.json())

    async def options(self, http: Fetcher, path: Sequence[str], query: str) -> list[Choice]:
        if len(path) < 2:
            return [Choice(name, name)] if (name := place(query)) else []
        if (number := house(query)) is None or await self._search(http, [*path, number]) is None:
            return []
        return [Choice(number, number)]

    async def resolve(self, http: Fetcher, path: Sequence[str]) -> Resolution:
        if len(path) != len(self.steps):
            raise ValueError("incomplete address")
        if (found := await self._search(http, path)) is None:
            raise ValueError("no such address")
        return found
