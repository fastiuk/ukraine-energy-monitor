from datetime import UTC, date, datetime, timedelta

import pytest

from ua_outages.models import (
    KYIV,
    DaySchedule,
    Outage,
    Slot,
    at,
    merge_outages,
    outages_from_slots,
)
from ua_outages.timeline import (
    combine_schedules,
    current_outage,
    diff_schedules,
    next_outage,
)

FALL = date(2026, 10, 25)
SPRING = date(2026, 3, 29)


def repeated(hour: int, minute: int = 0, *, fold: int = 0) -> datetime:
    return datetime(2026, 10, 25, hour, minute, tzinfo=KYIV, fold=fold)


def instants(outages):
    return [(o.start.astimezone(UTC), o.end.astimezone(UTC), o.possible) for o in outages]


@pytest.mark.parametrize("day,hours", [(SPRING, 23), (FALL, 25)])
def test_duration_counts_elapsed_hours_on_clock_change_days(day, hours):
    assert Outage(at(day, 0), at(day, 24)).duration == timedelta(hours=hours)


def test_outage_can_end_at_an_earlier_wall_time_after_clocks_go_back():
    outage = Outage(repeated(3, 45), repeated(3, 15, fold=1))
    assert outage.duration == timedelta(minutes=30)


SWITCH = datetime(2026, 3, 29, 1, 0, tzinfo=UTC)  # 03:00 EET is 04:00 EEST


@pytest.mark.parametrize("start,end,instants_,hours", [
    ((2, 0), (3, 0), (datetime(2026, 3, 29, 0, 0, tzinfo=UTC), SWITCH), 1),
    ((3, 0), (5, 0), (SWITCH, datetime(2026, 3, 29, 2, 0, tzinfo=UTC)), 1),
    ((1, 0), (3, 30), (datetime(2026, 3, 28, 23, 0, tzinfo=UTC), SWITCH), 2),
])
def test_endpoints_in_the_skipped_hour_are_the_moment_of_the_change(start, end, instants_, hours):
    outage = Outage(at(SPRING, *start), at(SPRING, *end))
    assert (outage.start.astimezone(UTC), outage.end.astimezone(UTC)) == instants_
    assert outage.duration == timedelta(hours=hours)
    # Built from a wall time directly (as some providers do), it is the same.
    raw = datetime(2026, 3, 29, *end, tzinfo=KYIV)
    assert Outage(at(SPRING, *start), raw) == outage


@pytest.mark.parametrize("indices", [[6], [7], [6, 7]])
def test_slots_in_skipped_hour_do_not_become_phantom_or_negative_outages(indices):
    slots = [Slot.OFF if i in indices else Slot.ON for i in range(48)]
    assert outages_from_slots(SPRING, slots) == ()


def test_an_ordinary_spring_schedule_parses_and_survives_storage_unchanged():
    # "до 03:00" and "03:30" are ordinary on that day: no error, and no false change after a restart.
    s = DaySchedule(SPRING, groups={
        "1.1": merge_outages([Outage(at(SPRING, 0), at(SPRING, 3))]),
        "1.2": merge_outages([Outage(at(SPRING, 3, 30), at(SPRING, 6)), Outage(at(SPRING, 22), at(SPRING, 24))]),
    })  # fmt: skip
    again = DaySchedule.from_dict(s.to_dict())
    assert again == s and diff_schedules({SPRING: s}, {SPRING: again}) == []
    assert s.groups["1.1"][0].duration == timedelta(hours=3)


@pytest.mark.parametrize("slot", [Slot.OFF, Slot.MAYBE])
def test_equal_slots_across_spring_change_are_joined_before_endpoint_validation(slot):
    all_day = outages_from_slots(SPRING, [slot] * 48)
    assert len(all_day) == 1
    assert all_day[0].duration == timedelta(hours=23)
    assert all_day[0].possible is (slot is Slot.MAYBE)

    slots = [Slot.ON] * 48
    slots[4:10] = [slot] * 6  # 02:00–05:00 spans the nonexistent 03:00 hour.
    crossing = outages_from_slots(SPRING, slots)
    assert len(crossing) == 1
    assert crossing[0].start == at(SPRING, 2)
    assert crossing[0].end == at(SPRING, 5)
    assert crossing[0].duration == timedelta(hours=2)


def test_outage_equality_order_and_hash_distinguish_repeated_hour():
    first = Outage(repeated(3, 10), repeated(3, 20))
    second = Outage(repeated(3, 10, fold=1), repeated(3, 20, fold=1))
    assert first != second
    assert len({first, second}) == 2
    assert first < second
    assert first <= second
    assert second > first
    assert second >= first
    assert not (first > second or first >= second)
    assert first == Outage(first.start.astimezone(UTC), first.end.astimezone(UTC))
    assert hash(first) == hash(Outage(first.start.astimezone(UTC), first.end.astimezone(UTC)))
    assert first != object()
    with pytest.raises(TypeError):
        assert first < object()


def test_merge_keeps_separate_outages_with_the_same_wall_times():
    first = Outage(repeated(3, 10), repeated(3, 20))
    second = Outage(repeated(3, 10, fold=1), repeated(3, 20, fold=1))
    assert instants(merge_outages([second, first])) == instants([first, second])


def test_merge_sorts_and_joins_intervals_across_the_repeated_hour():
    crossing = Outage(repeated(3, 45), repeated(3, 15, fold=1))
    later = Outage(repeated(3, 5, fold=1), repeated(3, 30, fold=1))
    expected = Outage(crossing.start, later.end)
    assert instants(merge_outages([later, crossing])) == instants([expected])


def test_definite_intervals_cut_possible_outage_in_both_occurrences():
    possible = Outage(repeated(3, 10), repeated(3, 50, fold=1), True)
    first = Outage(repeated(3, 20), repeated(3, 30))
    second = Outage(repeated(3, 20, fold=1), repeated(3, 30, fold=1))
    expected = [
        Outage(possible.start, first.start, True),
        first,
        Outage(first.end, second.start, True),
        second,
        Outage(second.end, possible.end, True),
    ]
    assert instants(merge_outages([second, possible, first])) == instants(expected)


def test_current_outage_checks_the_actual_occurrence_of_repeated_hour():
    outage = Outage(repeated(3, 10, fold=1), repeated(3, 20, fold=1))
    schedule = DaySchedule(FALL, groups={"1.1": (outage,)})
    assert current_outage([schedule], "1.1", repeated(3, 15)) is None
    assert current_outage([schedule], "1.1", repeated(3, 15, fold=1)) == outage
    assert current_outage([schedule], "1.1", outage.end) is None


def test_current_outage_spans_the_clock_change():
    outage = Outage(repeated(3, 45), repeated(3, 15, fold=1))
    schedule = DaySchedule(FALL, groups={"1.1": (outage,)})
    assert current_outage([schedule], "1.1", repeated(3, 50)) == outage
    assert current_outage([schedule], "1.1", repeated(3, 5, fold=1)) == outage
    assert current_outage([schedule], "1.1", repeated(3, 30)) is None
    assert current_outage([schedule], "1.1", repeated(3, 20, fold=1)) is None


def test_next_outage_can_have_an_earlier_wall_time():
    outage = Outage(repeated(3, 10, fold=1), repeated(3, 20, fold=1))
    schedule = DaySchedule(FALL, groups={"1.1": (outage,)})
    assert next_outage([schedule], "1.1", repeated(3, 45)) == outage
    assert next_outage([schedule], "1.1", outage.start) is None


def test_diff_detects_a_change_to_the_other_occurrence_of_repeated_hour():
    first = Outage(repeated(3, 10), repeated(3, 20))
    second = Outage(repeated(3, 10, fold=1), repeated(3, 20, fold=1))
    old = {FALL: DaySchedule(FALL, groups={"1.1": (first,)})}
    new = {FALL: DaySchedule(FALL, groups={"1.1": (second,)})}
    changes = diff_schedules(old, new)
    assert len(changes) == 1
    assert changes[0].groups == ("1.1",)


def test_serialization_preserves_both_occurrences():
    outages = (
        Outage(repeated(3, 10), repeated(3, 20)),
        Outage(repeated(3, 10, fold=1), repeated(3, 20, fold=1)),
    )
    schedule = DaySchedule(FALL, groups={"1.1": outages})
    restored = DaySchedule.from_dict(schedule.to_dict())
    assert restored == schedule
    assert instants(restored.outages("1.1")) == instants(outages)
    assert restored.outages("1.1")[0].start.fold == 0
    assert restored.outages("1.1")[1].start.fold == 1


def test_combine_uses_latest_update_in_absolute_time():
    earlier = DaySchedule(FALL, repeated(3, 45), {"1.1": ()})
    later = DaySchedule(FALL, repeated(3, 15, fold=1), {"1.2": ()})
    combined = combine_schedules([{FALL: earlier}, {FALL: later}])[FALL]
    assert combined.updated_at.astimezone(UTC) == later.updated_at.astimezone(UTC)


@pytest.mark.parametrize("text, expected", [
    ("03:00-04:00", []),                       # inside the skipped hour: nothing
    ("03:00-03:30", []),
    ("03:30-04:00", []),
    ("23:00-03:00", [("23:00", "04:00")]),    # ends when the clock jumps, not an hour later
    ("22:00-03:30", [("22:00", "04:00")]),
    ("02:00-05:00", [("02:00", "05:00")]),
    ("21:00-02:00", [("21:00", "02:00")]),
    ("10:00-00:00", [("10:00", "00:00")]),
    ("00:00-24:00", [("00:00", "00:00")]),
])
def test_text_intervals_on_the_spring_change_day(text, expected):
    from ua_outages.providers._text import parse_intervals

    day = date(2027, 3, 28)  # the spring change of 2027
    before = day - timedelta(days=1)
    outages = parse_intervals(before if text.startswith(("23", "22")) else day, text) or ()
    got = [(o.start.astimezone(KYIV).strftime("%H:%M"), o.end.astimezone(KYIV).strftime("%H:%M")) for o in outages]
    assert got == expected
    assert all(o.duration <= timedelta(hours=24) for o in outages)


def test_naive_and_far_times_are_left_as_they_are():
    from ua_outages.models import real_time

    naive = datetime(2026, 3, 29, 3, 30)
    assert real_time(naive) is naive
    far = datetime(1, 1, 1, 0, 0, tzinfo=KYIV)
    assert real_time(far) is far
