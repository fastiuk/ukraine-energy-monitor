"""Data model for hourly outage schedules (графіки погодинних відключень, ГПВ)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from functools import total_ordering
from itertools import groupby
from typing import Any
from zoneinfo import ZoneInfo

KYIV = ZoneInfo("Europe/Kyiv")


def now_kyiv() -> datetime:
    return datetime.now(KYIV)


def real_time(moment: datetime) -> datetime:
    """``moment``, or, for a wall time the clock skips (the spring change, 03:00–03:59 in Kyiv),
    the moment it jumps (04:00). Schedules keep 03:00 and 03:30 on that day too.

    Assumes a gap of one hour that starts on the hour, as Kyiv's does. A naive time, or one at
    the ends of the calendar, is returned as it is.
    """
    if moment.tzinfo is None:
        return moment
    try:
        utc = moment.astimezone(UTC)
        if utc.astimezone(moment.tzinfo).replace(tzinfo=None) == moment.replace(tzinfo=None):
            return moment
        return moment.replace(minute=0, second=0, microsecond=0, fold=0).astimezone(UTC).astimezone(moment.tzinfo)
    except OverflowError:  # year 1 or 9999 from a hostile source: dropped later by the day window
        return moment


def at(day: date, hour: int, minute: int = 0) -> datetime:
    """Kyiv wall-clock time on ``day``; hour 24 (how schedules write midnight) is the next day.
    A time the spring change skips is the moment of the change (``real_time``)."""
    extra_days, hour = divmod(hour, 24)
    return real_time(datetime.combine(day + timedelta(days=extra_days), time(hour, minute), KYIV))


def at_minute(day: date, minutes: int) -> datetime:
    """Kyiv time ``minutes`` after the start of ``day`` on the wall clock (1440 is midnight)."""
    return at(day, *divmod(minutes, 60))


@total_ordering
@dataclass(frozen=True, eq=False)
class Outage:
    """A power-off interval; both ends are tz-aware Kyiv datetimes.

    ``possible`` marks an outage the schedule only says may happen (grey or yellow cells,
    "можливе відключення").

    An endpoint in the hour the spring change skips is the moment of the change (``real_time``):
    "02:00–03:00" ends when the clock jumps, "03:00–03:30" lasts nothing (``merge_outages`` drops
    it). Kept as written, 03:30 would come back as 04:30 from storage and read as a change.
    """

    start: datetime
    end: datetime
    possible: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "start", real_time(self.start))
        object.__setattr__(self, "end", real_time(self.end))

    def _instant_key(self) -> tuple[datetime, datetime, bool]:
        # Datetimes sharing a ZoneInfo compare by wall time and ignore ``fold``.
        return self.start.astimezone(UTC), self.end.astimezone(UTC), self.possible

    def __eq__(self, other: object) -> bool:
        if other.__class__ is not self.__class__:
            return NotImplemented
        return self._instant_key() == other._instant_key()

    def __lt__(self, other: object) -> bool:
        if other.__class__ is not self.__class__:
            return NotImplemented
        return self._instant_key() < other._instant_key()

    def __hash__(self) -> int:
        return hash(self._instant_key())

    @property
    def duration(self) -> timedelta:
        return self.end.astimezone(UTC) - self.start.astimezone(UTC)


def _join(outages: Iterable[Outage]) -> list[Outage]:
    joined: list[Outage] = []
    for outage in sorted(outages):
        if joined and outage.start.astimezone(UTC) <= joined[-1].end.astimezone(UTC):
            if outage.end.astimezone(UTC) > joined[-1].end.astimezone(UTC):
                joined[-1] = replace(joined[-1], end=outage.end)
        else:
            joined.append(outage)
    return joined


def _cut(outage: Outage, definite: Sequence[Outage]) -> list[Outage]:
    pieces = [outage]
    for d in definite:
        rest = []
        d_start, d_end = d.start.astimezone(UTC), d.end.astimezone(UTC)
        for piece in pieces:
            start, end = piece.start.astimezone(UTC), piece.end.astimezone(UTC)
            if d_end <= start or d_start >= end:
                rest.append(piece)
                continue
            if start < d_start:
                rest.append(replace(piece, end=d.start))
            if d_end < end:
                rest.append(replace(piece, start=d.end))
        pieces = rest
    return pieces


def merge_outages(outages: Iterable[Outage]) -> tuple[Outage, ...]:
    """Sort outages and join the ones that overlap or touch.

    A definite outage wins over a possible one: the possible one keeps only the time
    outside definite outages.
    """
    # Zero-length ones (the hour the spring change skips) are no outage.
    outages = [o for o in outages if o.end.astimezone(UTC) != o.start.astimezone(UTC)]
    definite = _join(o for o in outages if not o.possible)
    possible = [p for o in _join(o for o in outages if o.possible) for p in _cut(o, definite)]
    return tuple(sorted(definite + possible))


class Slot(StrEnum):
    """State of one cell in a grid schedule."""

    ON = "on"
    OFF = "off"
    MAYBE = "maybe"


def outages_from_slots(day: date, slots: Sequence[Slot], *, minutes: int = 30) -> tuple[Outage, ...]:
    """Outages from consecutive cells of ``minutes`` each, starting at midnight of ``day``.

    On the spring change day the cells of the skipped hour last nothing: a run that only covers
    them is dropped, one across it ends or starts when the clock jumps (``real_time``).
    """
    outages = []
    start_index = 0
    for slot, cells in groupby(slots):
        end_index = start_index + sum(1 for _ in cells)
        if slot is not Slot.ON:
            start = at_minute(day, start_index * minutes)
            end = at_minute(day, end_index * minutes)
            outages.append(Outage(start, end, possible=slot is Slot.MAYBE))
        start_index = end_index
    return merge_outages(outages)


#: What a group shows instead of hours while emergency outages (ГАВ) replace the schedule: the
#: operator's own word, not a parse failure.
EMERGENCY = "Діють аварійні відключення, графік не застосовується"
#: Texts in ``DaySchedule.unknown`` that explain the missing hours rather than report a failure.
EXPLANATIONS = frozenset({EMERGENCY})


@dataclass(frozen=True)
class DaySchedule:
    """The schedule an operator published for one calendar day."""

    day: date
    updated_at: datetime | None = None
    #: Groups the schedule lists. An empty tuple means power all day.
    groups: dict[str, tuple[Outage, ...]] = field(default_factory=dict)
    #: Groups whose data could not be parsed, mapped to the raw text.
    unknown: dict[str, str] = field(default_factory=dict)
    #: Other lines worth showing (e.g. "emergency outages apply").
    notes: tuple[str, ...] = ()
    image_url: str | None = None

    def outages(self, group: str) -> tuple[Outage, ...]:
        return self.groups.get(group, ())

    def mentions(self, group: str) -> bool:
        return group in self.groups or group in self.unknown

    def mentioned_groups(self) -> list[str]:
        return sorted(self.groups.keys() | self.unknown.keys(), key=group_sort_key)

    def unparsed_groups(self) -> list[str]:
        """Groups whose hours could not be read; not those the operator explains (``EXPLANATIONS``)."""
        return sorted((g for g, text in self.unknown.items() if text not in EXPLANATIONS), key=group_sort_key)

    def state(self, group: str) -> tuple[tuple[Outage, ...] | None, str | None]:
        """Comparable state of a group, used to detect schedule changes."""
        return self.groups.get(group), self.unknown.get(group)

    def with_missing_from(self, older: DaySchedule) -> DaySchedule:
        """Keep groups that this version dropped (e.g. a half-edited page) from an older one."""
        missing = [g for g in older.mentioned_groups() if not self.mentions(g)]
        if not missing:
            return self
        return replace(
            self,
            groups={**{g: older.groups[g] for g in missing if g in older.groups}, **self.groups},
            unknown={**{g: older.unknown[g] for g in missing if g in older.unknown}, **self.unknown},
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "day": self.day.isoformat(),
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "groups": {
                g: [
                    [o.start.isoformat(), o.end.isoformat(), *([True] if o.possible else [])]
                    for o in outages
                ]
                for g, outages in self.groups.items()
            },
            "unknown": self.unknown,
            "notes": list(self.notes),
            "image_url": self.image_url,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DaySchedule:
        def dt(value: str) -> datetime:
            return datetime.fromisoformat(value).astimezone(KYIV)

        return cls(
            day=date.fromisoformat(data["day"]),
            updated_at=dt(data["updated_at"]) if data.get("updated_at") else None,
            groups={
                g: tuple(Outage(dt(item[0]), dt(item[1]), len(item) > 2 and item[2]) for item in outages)
                for g, outages in data.get("groups", {}).items()
            },
            unknown=dict(data.get("unknown", {})),
            notes=tuple(data.get("notes", ())),
            image_url=data.get("image_url"),
        )


def group_sort_key(group: str) -> tuple[int, ...]:
    """Sort "2.1" before "10.1", "1" before "12", and "1.1#Пд" right after "1.1"."""
    number, _, suffix = group.partition("#")
    try:
        return (*(int(part) for part in number.split(".")), *map(ord, suffix))
    except ValueError:
        return (1 << 30,)
