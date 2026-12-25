from datetime import date

import pytest

from conftest import fixture_json, fixture_text, kyiv, spans
from ua_outages import merge_schedules
from ua_outages.providers import kirovohrad, loe, zaporizhzhia
from ua_outages.providers._text import OTHER_LIST, parse_group_text


DAY = date(2026, 10, 17)


def loe_sentence(sentence):
    payload = fixture_json("loe_menu.json")
    item = payload["hydra:member"][0]["menuItems"][0]
    item["rawHtml"] = item["rawHtml"].replace(
        "Група 4.2. Електроенергії немає з 10:00 до 12:00, з 21:00 до 22:30.",
        f"Група 4.2. {sentence}",
    )
    return loe.parse_menu(payload)[DAY]


@pytest.mark.parametrize(
    "sentence",
    [
        "Графік відключень не визначено.",
        "Час відключень невідомий.",
        "Електроенергії немає з 10:00 до 12:00, з 21:00 22:30.",
        "Електроенергії немає з 10:00 до 12:00, з 21:00.",
    ],
)
def test_loe_unknown_or_partial_schedule_is_not_power_on(sentence):
    schedule = loe_sentence(sentence)
    assert "4.2" not in schedule.groups
    assert schedule.unknown["4.2"] == f"Група 4.2. {sentence}"
    assert spans(schedule, "4.1") == [("20:00", "22:30", False)]


@pytest.mark.parametrize(
    "sentence",
    ["Електроенергія є.", "Відключень немає.", "Відключень не буде.", "Відключень не заплановано."],
)
def test_loe_explicit_no_outages_is_still_known(sentence):
    schedule = loe_sentence(sentence)
    assert schedule.groups["4.2"] == ()
    assert "4.2" not in schedule.unknown


@pytest.mark.parametrize(
    "prefix",
    [
        "черга 1.1:", "ЧЕРГА 1.1:", "Черга 1.1 -", "Черга 1.1 –", "Черга 1.1 —",
        "⚡ Черга 1.1:", "Черга 1/1:", "⚡️ Черга 1/1:", "  • Черга 1.1:",
    ],
)
def test_kirovohrad_group_case_and_separators(prefix):
    page = fixture_text("kirovohrad_tg.html").replace("Черга 1.1:", prefix)
    schedule = kirovohrad.parse_channel(page)[DAY]
    assert spans(schedule, "1.1") == [("12:00", "14:00", False), ("20:00", "22:00", False)]
    assert "1.1" not in schedule.unknown


@pytest.mark.parametrize("body", ["=> 12:00-14:00", ": " + "12:00-14:00, " * 30])
def test_kirovohrad_unreadable_group_row_is_not_omitted(body):
    page = fixture_text("kirovohrad_tg.html").replace(
        "Черга 1.1: 12:00-14:00, 20:00-22:00", f"Черга 1.1 {body}",
    )
    schedule = kirovohrad.parse_channel(page)[DAY]
    assert "1.1" not in schedule.groups
    assert schedule.unknown["1.1"] == kirovohrad.UNRECOGNISED
    assert spans(schedule, "1.2") == [("16:00", "18:00", False), ("20:00", "22:00", False)]


def test_kirovohrad_no_recognised_rows_is_not_an_empty_schedule():
    schedule = kirovohrad.parse_post(
        ['За розпорядженням НЕК "Укренерго" 17.10.2026 буде діяти наступний графік:', "Формат змінено"],
        kyiv(DAY, 9),
    )
    assert schedule.groups == {}
    assert schedule.unknown == dict.fromkeys(kirovohrad.GROUPS, kirovohrad.UNRECOGNISED)


@pytest.mark.parametrize("hours", ["10:30 – 13:30, 17:00 18:30", "10:30 – 13:30, 17:00"])
def test_zaporizhzhia_partial_intervals_stay_unknown(hours):
    page = fixture_text("zaporizhzhia.html").replace("1.1: 10:30 – 13:30, 17:00 – 18:30", f"1.1: {hours}", 1)
    schedule = zaporizhzhia.parse(page, DAY)[DAY]
    assert "1.1" not in schedule.groups
    assert schedule.unknown["1.1"] == f"1.1: {hours}"
    assert spans(schedule, "1.2") == [("09:30", "13:30", False)]


@pytest.mark.parametrize("sentence", ["Графік відключень не визначено.", "Час відключень невідомий."])
def test_zaporizhzhia_unknown_schedule_is_not_power_on(sentence):
    page = fixture_text("zaporizhzhia.html").replace(
        "1.1: 10:30 – 13:30, 17:00 – 18:30", f"1.1: {sentence}", 1,
    )
    schedule = zaporizhzhia.parse(page, DAY)[DAY]
    assert "1.1" not in schedule.groups
    assert schedule.unknown["1.1"] == f"1.1: {sentence}"
    assert spans(schedule, "1.2") == [("09:30", "13:30", False)]


def zaporizhzhia_page(title: str, *lines: str) -> str:
    return (
        f"<article><h2>{title}</h2><div class='content'><p>Години відсутності електропостачання по чергам "
        f"(підчергам) (з урахуванням 30 хвилин на перемикання):<br>{'<br>'.join(lines)}</p></div></article>"
    )


UPDATE = "ОНОВЛЕНО ГПВ НА 17 ЖОВТНЯ ПО ЗАПОРІЗЬКІЙ ОБЛАСТІ (оновлено 20:28)"


def test_zaporizhzhia_a_group_left_out_of_an_update_has_no_outages():
    # 20.12.2026: the update of 20:28 repeated the hours that stayed and dropped 3.2, 4.1, 4.2 and 5.2.
    page = zaporizhzhia_page(UPDATE, "1.1: 17:30 – 21:00", "2.2: 23:30 – 24:00")
    schedule = zaporizhzhia.parse(page, DAY)[DAY]
    assert sorted(schedule.groups) == sorted(zaporizhzhia.GROUPS) and not schedule.unknown
    assert spans(schedule, "1.1") == [("17:30", "21:00", False)]
    assert schedule.groups["3.2"] == ()
    # The stored hours of a dropped group go, instead of staying from the update before.
    before = zaporizhzhia.parse(zaporizhzhia_page(UPDATE, "1.1: 17:30 – 21:00", "3.2: 23:00 – 24:00"), DAY)
    assert spans(before[DAY], "3.2") == [("23:00", "24:00", False)]
    assert merge_schedules(before, {DAY: schedule}, since=DAY)[DAY].groups["3.2"] == ()


def test_zaporizhzhia_a_group_named_but_not_read_is_not_left_out():
    page = zaporizhzhia_page(UPDATE, "1.1: 17:30 – 21:00", "3.2: час уточнюється", "Підчерга 4,1 – з 20:30")
    schedule = zaporizhzhia.parse(page, DAY)[DAY]
    assert "3.2" in schedule.unknown and not schedule.mentions("4.1")
    assert schedule.groups["5.2"] == ()


FIRST = "17 ЖОВТНЯ ПО ЗАПОРІЗЬКІЙ ОБЛАСТІ ДІЯТИМУТЬ ГПВ"
PART = (
    "ОНОВЛЕНО ГПВ НА 17 ЖОВТНЯ ПО ЗАПОРІЗЬКІЙ ОБЛАСТІ (для мешканців правобережної частини Дніпровського "
    "району м. Запоріжжя та Запорізького району)(оновлено 21:10)"
)
PART_NOTE = (
    "Для мешканців правобережної частини Дніпровського району м. Запоріжжя та Запорізького району діє "
    "окремий графік, він є лише на сайті оператора."
)


def test_zaporizhzhia_a_group_left_out_of_the_first_article_has_no_outages():
    # 26.12.2026: the day's first article named seven groups of twelve.
    schedule = zaporizhzhia.parse(zaporizhzhia_page(FIRST, "1.1: 21:00 – 24:00", "6.2: 16:30 – 21:30"), DAY)[DAY]
    assert sorted(schedule.groups) == sorted(zaporizhzhia.GROUPS) and not schedule.unknown and not schedule.notes
    assert schedule.groups["2.2"] == () and spans(schedule, "6.2") == [("16:30", "21:30", False)]


def test_zaporizhzhia_only_an_article_with_hours_is_the_whole_list():
    for title in (FIRST, UPDATE):
        assert zaporizhzhia.parse(zaporizhzhia_page(title, "Формат змінено"), DAY) == {}
        unread = zaporizhzhia.parse(zaporizhzhia_page(title, "1.1: час уточнюється"), DAY)[DAY]
        assert unread.groups == {} and list(unread.unknown) == ["1.1"]


def test_zaporizhzhia_an_article_for_some_places_leaves_everyones_hours():
    # 24.12.2026, 10:10: the right bank's hours were shown to the whole oblast for four hours.
    part = zaporizhzhia_page(PART, "1.2: 14:30 – 19:30", "6.2: 14:30 – 19:30",
                             "Для решти споживачів оприлюднений раніше графік залишається чинним.")  # fmt: skip
    everyone = zaporizhzhia_page(UPDATE, "1.2: 18:30 – 23:30", "6.2: 11:00 – 14:30, 23:00 – 24:00")
    schedule = zaporizhzhia.parse(part + everyone, DAY)[DAY]
    assert spans(schedule, "1.2") == [("18:30", "23:30", False)]
    assert spans(schedule, "6.2") == [("11:00", "14:30", False), ("23:00", "24:00", False)]
    assert schedule.notes == (PART_NOTE,)
    # A newer article for everyone replaces both; one for some places alone is no schedule.
    newer = zaporizhzhia_page(UPDATE.replace("20:28", "22:13"), "1.2: 20:00 – 23:30")
    schedule = zaporizhzhia.parse(newer + part + everyone, DAY)[DAY]
    assert spans(schedule, "1.2") == [("20:00", "23:30", False)] and schedule.notes == ()
    assert zaporizhzhia.parse(part, DAY) == {}


def test_zaporizhzhia_the_text_alone_may_say_it_is_for_some_places():
    part = zaporizhzhia_page(UPDATE, "1.2: 14:30 – 19:30", "Для решти споживачів графік залишається чинним.")
    schedule = zaporizhzhia.parse(part + zaporizhzhia_page(FIRST, "1.2: 18:30 – 23:30"), DAY)[DAY]
    assert spans(schedule, "1.2") == [("18:30", "23:30", False)] and schedule.notes == (OTHER_LIST,)


@pytest.mark.parametrize("strict", [False, True])
def test_text_no_outages_requires_an_explicit_statement(strict):
    groups, unknown = parse_group_text(
        DAY,
        "1.1: Графік відключень не визначено.\n"
        "1.2: Час відключень невідомий.\n"
        "2.1: Відключень немає.\n"
        "2.2: Відключень не буде.\n"
        "3.1: Відключень не заплановано.\n"
        "3.2: Відключень не передбачено.\n"
        "4.1: Відключень не планується.\n"
        "4.2: Світло є.\n"
        "5.1: Електроенергія є.\n"
        "5.2: Без відключень.\n"
        "6.1: Не відключатимуть.",
        strict=strict,
    )
    assert sorted(unknown) == ["1.1", "1.2"]
    assert groups == dict.fromkeys(["2.1", "2.2", "3.1", "3.2", "4.1", "4.2", "5.1", "5.2", "6.1"], ())


LIVE_HEAD = [  # the channels' format since December 2026: the day first, then «станом на» when entered
    'На 06.12.2026 за розпорядженням НЕК "Укренерго" внесено зміни до графіка погодинних відключень (ГПВ) '
    "станом на 12:32  06.12.2026:",
    "",
]


def test_kirovohrad_reads_the_day_first_format():
    published = kyiv(date(2026, 12, 6), 12, 32)
    lines = [*LIVE_HEAD, "Черга 1.1: 07-08, 14-16, 22-24", "Черга 1.2: 14-16, 18-20", "Черга 2.1: 18-20"]
    schedule = kirovohrad.parse_post(lines, published)
    assert schedule is not None and schedule.day == date(2026, 12, 6)
    assert spans(schedule, "1.1") == [("07:00", "08:00", False), ("14:00", "16:00", False), ("22:00", "24:00", False)]
    assert spans(schedule, "3.1") == []  # left out: no outages
    other = ['06.12.2026 за розпорядженням НЕК "Укренерго" буде діяти наступний графік:', "Черга 1.1: 10-12"]
    assert kirovohrad.parse_post(other, published).day == date(2026, 12, 6)


@pytest.mark.parametrize("line, outages, unknown", [
    ("Черга 1.1: -", (), False),
    ("Черга 1.1: –", (), False),
    ("Черга 1.1:", None, True),
    ("Черга 1.1 –", None, True),
])
def test_kirovohrad_only_a_dash_means_no_outages(line, outages, unknown):
    schedule = kirovohrad.parse_post([*LIVE_HEAD, line], kyiv(date(2026, 12, 6), 12))
    assert ("1.1" in schedule.unknown) is unknown
    assert schedule.groups.get("1.1") == outages
