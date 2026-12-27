"""Issue #20: Zhytomyroblenergo's site shows some clients made-up hours under a fresh date; the operator lets
programs read the real schedule as curl/8."""

import asyncio
from datetime import date, datetime

import pytest
from conftest import FakeHttp

from ua_outages import SourceBlocked, operator
from ua_outages.models import KYIV
from ua_outages.providers import zhytomyr
from ua_outages.providers.base import Kind, SearchUnavailable

DAY = date(2026, 12, 26)


def page(mark: int, hours: dict) -> str:
    rows = []
    for n, group in enumerate(zhytomyr.GROUPS, 1):
        off = hours.get(group, ())
        cells = "".join(
            f'<td style="background: {"#ff3333" if any(a <= i / 2 < b for a, b in off) else "#ffffff"}"></td>'
            for i in range(48)
        )
        rows.append(f'<tr><td><a href="?pidcherga_id={n}">{group}</a></td>{cells}</tr>')
    return (
        f"<html><!--{mark}<br>--><b>Дата оновлення інформації - 01:00 26.12.2026</b><table>"
        f'<tr><td colspan="48"><b>26.12.2026</b></td></tr>{"".join(rows)}</table></html>'
    )


REAL = {"1.1": ((15, 17.5),), "4.1": ((17.5, 20),)}


def test_a_page_for_automated_clients_is_not_a_schedule():
    with pytest.raises(SourceBlocked):
        zhytomyr.parse(page(1, zhytomyr.MADE_UP), DAY)
    with pytest.raises(SourceBlocked):  # whatever hours it shows
        zhytomyr.parse(page(1, REAL), DAY)


def test_tomorrows_table_is_not_the_mark_of_a_made_up_page():
    """The real page numbers its tables: 0 is today's, 1 is tomorrow's (published in the evening)."""
    tomorrow = {"5.1": ((7, 10),)}
    both = page(0, REAL) + page(1, tomorrow).replace("26.12.2026", "27.12.2026")
    days = zhytomyr.parse(both, DAY)
    assert list(days) == [DAY, date(2026, 12, 27)]
    assert days[DAY].groups == zhytomyr.parse(page(0, REAL), DAY)[DAY].groups
    [outage] = days[date(2026, 12, 27)].groups["5.1"]
    assert (f"{outage.start:%H:%M}", f"{outage.end:%H:%M}") == ("07:00", "10:00")


def test_the_site_is_asked_as_the_operator_allows():
    body = page(0, REAL).encode("cp1251")
    schedule, search = (FakeHttp({"/unhooking-search.php": body}) for _ in range(2))
    now = datetime(2026, 12, 26, 13, 30, tzinfo=KYIV)
    assert asyncio.run(zhytomyr.Zhytomyr().fetch(schedule, now))[DAY].groups["1.1"]
    assert schedule.user_agent == "curl/8"
    asyncio.run(zhytomyr.ZhytomyrLookup()._page(search, []))
    assert search.user_agent == "curl/8"


def test_made_up_hours_are_known_without_the_mark():
    with pytest.raises(SourceBlocked):
        zhytomyr.parse(page(0, zhytomyr.MADE_UP), DAY)


def test_the_real_page_is_read():
    groups = zhytomyr.parse(page(0, REAL), DAY)[DAY].groups
    assert [(f"{o.start:%H:%M}", f"{o.end:%H:%M}") for o in groups["1.1"]] == [("15:00", "17:30")]
    assert groups["2.2"] == () and len(groups) == 12
    # One group in common with the made-up hours is no reason to drop a schedule.
    assert zhytomyr.parse(page(0, {"2.2": zhytomyr.MADE_UP["2.2"]}), DAY)[DAY].groups["2.2"]


def test_the_search_says_it_does_not_answer():
    http = FakeHttp({"/unhooking-search.php": page(1, zhytomyr.MADE_UP).encode("cp1251")})
    with pytest.raises(SearchUnavailable):
        asyncio.run(zhytomyr.ZhytomyrLookup().options(http, [], ""))


def mirror_file(hours: dict) -> dict:
    """outage-data-ua's data/zhytomyr.json: "yes", "no", and "first"/"second" for a half of the hour without power."""

    def state(off, h):
        halves = [any(a <= t < b for a, b in off) for t in (h, h + 0.5)]
        return {(False, False): "yes", (True, True): "no", (True, False): "first", (False, True): "second"}[tuple(halves)]

    midnight = int(datetime(DAY.year, DAY.month, DAY.day, tzinfo=KYIV).timestamp())
    groups = {f"GPV{g}": {str(h + 1): state(hours.get(g, ()), h) for h in range(24)} for g in zhytomyr.GROUPS}
    return {
        "regionId": "zhytomyr",
        "fact": {"data": {str(midnight): groups}, "update": "26.12.2026 13:00", "today": midnight},
        "attention": None,
        "lastUpdateStatus": {"status": "parsed", "ok": True, "code": 200},
    }


def from_mirror(hours: dict):
    class Http:
        async def get(self, url, **kwargs):
            assert url.endswith("/outage-data-ua/main/data/zhytomyr.json")

            class Answer:
                def json(self):
                    return mirror_file(hours)

            return Answer()

    return asyncio.run(zhytomyr.ZhytomyrMirror().fetch(Http(), datetime(2026, 12, 26, 13, 30, tzinfo=KYIV)))


def test_the_schedule_comes_from_the_mirror_after_the_site():
    site, mirror = operator("zhytomyr-oe").sources
    assert isinstance(site, zhytomyr.Zhytomyr) and isinstance(mirror, zhytomyr.ZhytomyrMirror)
    assert mirror.kind is Kind.MIRROR and not mirror.official
    assert from_mirror(REAL)[DAY].groups == zhytomyr.parse(page(0, REAL), DAY)[DAY].groups


def test_made_up_hours_in_the_mirror_are_not_taken_either():
    with pytest.raises(SourceBlocked):
        from_mirror(zhytomyr.MADE_UP)
