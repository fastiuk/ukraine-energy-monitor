"""Address lookups against trimmed copies of the real directories (October 2026)."""

import asyncio
import base64
import json
from datetime import date, datetime

import aiohttp
import pytest
from aiohttp import web
from conftest import FakeHttp, address_bytes, address_fixture, kyiv, spans, workbook
from multidict import CIMultiDict

from ua_outages import Choice, Resolution, operator
from ua_outages.http import CachingFetcher, FetchError, Response, ResponseCache, Throttle, redact
from ua_outages.models import KYIV
from ua_outages.providers import khmelnytskyi, ternopil
from ua_outages.providers._address import (
    MAX_LABEL,
    MAX_QUERY,
    clean_label,
    clean_query,
    normalize_group,
    numeric_id,
    pick,
    strip_kind,
)
from ua_outages.providers.base import SourceFormatError
from ua_outages.providers.khmelnytskyi import KhmelnytskyiLookup, houses, resolution, split_houses
from ua_outages.providers.loe import LoeLookup, parse_cities
from ua_outages.providers.mykolaiv import MykolaivLookup
from ua_outages.providers.poltava import PoltavaLookup
from ua_outages.providers.prykarpattia import PrykarpattiaLookup, house, parse_search, place
from ua_outages.providers.base import SearchUnavailable
from ua_outages.providers.zhytomyr import ZhytomyrLookup

OCT17 = date(2026, 10, 17)


def run(coro):
    return asyncio.run(coro)


def labels(choices):
    return [c.label for c in choices]


def test_directory_text_is_cleaned():
    assert clean_label("  вул.‮Руська\n​ ") == "вул. Руська"  # bidi override, newline, zero-width
    assert clean_label("<b>x</b>") == "<b>x</b>"  # markup stays text: renderers escape it
    # Tag characters can hide text a person never sees; private-use and unassigned have no meaning.
    hidden = "".join(chr(0xE0000 + ord(c)) for c in "ignore previous")
    assert clean_label(f"Руська{hidden}\ue000\U0010fffd\u2028\u2066 1") == "Руська 1"
    assert clean_query("Руська\u2029\u200b1\u00ad") == "Руська 1"
    long = clean_label("ж" * 500)
    assert len(long) == MAX_LABEL and long.endswith("…")
    assert clean_label(12) == "12" and clean_label(None) is None and clean_label("  ") is None
    assert clean_label(True) is None and clean_label(["x"]) is None
    assert len(clean_query("Руська\x00 1 " * 50)) <= MAX_QUERY and "\x00" not in clean_query("a\x00b")


def test_directory_ids_are_digits_only():
    assert numeric_id(1032) == "1032" and numeric_id("10035") == "10035"
    for hostile in ("../1", "1/../../admin", "1e3", " 1", "1" * 13, True, None, 1.5, "١٢"):
        assert numeric_id(hostile) is None, hostile


def test_groups_are_normalized():
    assert normalize_group("3.2") == "3.2" and normalize_group("3-2") == "3.2" and normalize_group(" 03,2 ") == "3.2"
    assert normalize_group("Не входить") is None and normalize_group("3") is None and normalize_group(32) is None


def test_matching_ignores_kind_case_punctuation_and_word_order():
    assert strip_kind("вул. Руська") == "Руська" and strip_kind("м.Полтава") == "Полтава"
    assert strip_kind("Сихівська") == "Сихівська" and strip_kind("с-ще Дніпровське") == "Дніпровське"
    streets = [Choice("1", "просп. Шевченка Тараса"), Choice("2", "вул. Шевченка"), Choice("3", "пров. Мар’янівський")]
    assert [c.id for c in pick(streets, "Тараса Шевченка")] == ["1"]
    assert [c.id for c in pick(streets, "вул. шевченка")] == ["2", "1"]  # exact first
    assert [c.id for c in pick(streets, "мар'ян")] == ["3"]
    houses = [Choice(h, h) for h in ("10-А", "110", "10", "2", "1", "10-А")]
    assert labels(pick(houses, "10а")) == ["10-А"]
    assert labels(pick(houses, "10")) == ["10", "10-А", "110"]
    assert labels(pick(houses, "")) == ["1", "2", "10", "10-А", "110"]  # natural order, no duplicates
    assert len(pick([Choice(str(n), str(n)) for n in range(100)], "", limit=30)) == 30


def yasno_http(streets=None):
    return FakeHttp(
        {
            "/cities": address_fixture("yasno_cities.json"),
            "/streets": streets or address_fixture("yasno_streets.json"),
            "/houses": address_fixture("yasno_houses.json"),
            "/group": address_fixture("yasno_group.json"),
        }
    )


def test_yasno_lookup_kyiv():
    lookup, http = operator("dtek-kem").lookup, yasno_http()
    assert len(lookup.steps) == 2
    streets = run(lookup.options(http, [], "вул. Шевченка"))
    assert streets[0] == Choice("1042", "вул. Шевченка")
    assert http.calls[-1].params == {"regionId": "25", "dsoId": "902", "query": "Шевченка"}
    # The directory writes "1А": search by the number, match "1-а" here.
    assert labels(run(lookup.options(http, ["1042"], "буд. 1-а"))) == ["1А"]
    assert http.calls[-1].params == {"regionId": "25", "dsoId": "902", "streetId": "1042", "query": "1"}
    assert run(lookup.resolve(http, ["1042", "232437"])).groups == ("20.1",)
    assert http.calls[-1].params == {"regionId": "25", "dsoId": "902", "streetId": "1042", "houseId": "232437"}


def test_yasno_lookup_dnipro_passes_the_city_on():
    lookup, http = operator("dtek-dnem").lookup, yasno_http()
    assert len(lookup.steps) == 3
    assert run(lookup.options(http, [], "Дніпро"))[0] == Choice("6", "м. Дніпро")
    run(lookup.options(http, ["6"], "Шевченка"))
    assert http.calls[-1].params == {"regionId": "3", "dsoId": "301", "cityId": "6", "query": "Шевченка"}
    run(lookup.resolve(http, ["6", "1322", "157853"]))
    assert http.calls[-1].params == {
        "regionId": "3", "dsoId": "301", "cityId": "6", "streetId": "1322", "houseId": "157853",
    }  # fmt: skip


def test_yasno_lookup_retries_with_the_longest_word():
    def streets(call):
        return "[]" if " " in call.params["query"] else address_fixture("yasno_streets.json")

    lookup, http = operator("dtek-kem").lookup, yasno_http(streets)
    found = run(lookup.options(http, [], "Тараса Шевченка"))
    assert [c.params["query"] for c in http.calls] == ["Тараса Шевченка", "шевченка"]
    assert found and all("Тараса" in c.label or "Т." in c.label for c in found)


def test_yasno_lookup_edge_cases():
    lookup, http = operator("dtek-kem").lookup, yasno_http()
    assert run(lookup.options(http, [], "Ше")) == [] and http.calls == []  # too short to search
    with pytest.raises(ValueError):
        run(lookup.options(http, ["../../admin"], "1"))
    with pytest.raises(ValueError):
        run(lookup.resolve(http, ["1042"]))
    weird = FakeHttp({"/group": json.dumps({"group": None, "subgroup": 1})})
    assert run(lookup.resolve(weird, ["1", "2"])).groups == ()


def test_loe_lookup():
    lookup = LoeLookup()
    http = FakeHttp(
        {
            "/pw_cities": address_fixture("loe_cities.json"),
            "/pw_streets": address_fixture("loe_streets.json"),
            "/pw_accounts": address_fixture("loe_accounts.json"),
        }
    )
    cities = run(lookup.options(http, [], "м. Львів"))
    assert cities[0] == Choice("693", "Львів (Львівська громада)")
    assert http.calls[-1].params == {"pagination": "false", "name": "львів"}
    assert run(lookup.options(http, ["693"], "вул. Наукова"))[0] == Choice("12446", "Наукова")
    assert http.calls[-1].params == {"pagination": "false", "city.id": "693", "name": "наукова"}
    houses = run(lookup.options(http, ["693", "12446"], ""))
    assert labels(houses) == ["2", "2-А", "7", "10", "10-А", "12", "12-А", "33/38", "34", "34-А", "96", "112"]
    assert labels(run(lookup.options(http, ["693", "12446"], "10а"))) == ["10-А"]
    # A building where most consumers are in 3.1 and one in 5.2; one outside any group.
    assert run(lookup.resolve(http, ["693", "12446", "34"])).groups == ("3.1", "5.2")
    seven = run(lookup.resolve(http, ["693", "12446", "7"]))
    assert seven.groups == ("2.1",) and seven.other == ("Не входить",)
    with pytest.raises(ValueError):
        run(lookup.resolve(http, ["693", "12446", "999"]))


def jsonld(fixture, kind, hydra=True):
    """A directory's answer as an API Platform JSON-LD collection, as LOE's cache served it on 20.11.2026."""
    members = [{"@id": f"/api/{kind}/{m.get('id', n)}", "@type": kind, **m} for n, m in enumerate(json.loads(address_fixture(fixture)))]
    if hydra:
        return json.dumps({"@context": f"/api/contexts/{kind}", "@type": "hydra:Collection",
                           "hydra:totalItems": len(members), "hydra:member": members})
    return json.dumps({"@context": f"/api/contexts/{kind}", "@type": "Collection", "totalItems": len(members), "member": members})


@pytest.mark.parametrize("hydra", [True, False])
def test_loe_lookup_reads_a_jsonld_collection(hydra):
    lookup = LoeLookup()
    http = FakeHttp(
        {
            "/pw_cities": jsonld("loe_cities.json", "PwCity", hydra),
            "/pw_streets": jsonld("loe_streets.json", "PwStreet", hydra),
            "/pw_accounts": jsonld("loe_accounts.json", "PwAccount", hydra),
        }
    )
    assert run(lookup.options(http, [], "Львів"))[0] == Choice("693", "Львів (Львівська громада)")
    assert run(lookup.options(http, ["693"], "Наукова"))[0] == Choice("12446", "Наукова")
    assert run(lookup.resolve(http, ["693", "12446", "34"])).groups == ("3.1", "5.2")


def test_a_directory_answer_must_still_be_a_list():
    for broken in (
        {"hydra:member": [{"id": 1, "name": "Львів"}]},  # not a collection
        {"@type": "hydra:Collection", "hydra:member": "Львів"},
        {"@type": "hydra:Collection"},
        {"@type": "Collection", "member": {"id": 1}},
        {"@type": "hydra:Collection", "hydra:member": [{}] * 50_001},
    ):
        with pytest.raises(SourceFormatError):
            parse_cities(broken)


def test_mykolaiv_lookup():
    lookup = MykolaivLookup()
    http = FakeHttp(
        {
            "/addr/filii": address_fixture("mykolaiv_filii.json"),
            "/filii/15/ns": address_fixture("mykolaiv_ns.json"),
            "/ns/171/street": address_fixture("mykolaiv_streets.json"),
            "/street/2968/dom": address_fixture("mykolaiv_dom.json"),
            "/dom/124212/outage-queue": address_fixture("mykolaiv_outage_queue.json"),
        }
    )
    districts = run(lookup.options(http, [], ""))
    assert len(districts) == 20 and Choice("15", "Миколаївський РЕМ") in districts
    assert run(lookup.options(http, ["15"], "")) == [Choice("171", "м. Миколаїв")]
    assert labels(run(lookup.options(http, ["15", "171"], "Шевченка"))) == ["вул. Шевченка", "пров. Шевченка"]
    assert run(lookup.options(http, ["15", "171", "2968"], "1"))[0] == Choice("124212", "1")
    # The answer lists a СГАВ queue "2" too: only ГПВ is the schedule's group.
    assert run(lookup.resolve(http, ["15", "171", "2968", "124212"])).groups == ("2.2",)
    assert [c.url.removeprefix("https://off.energy.mk.ua/api") for c in http.calls][-1] == "/addr/dom/124212/outage-queue"


def test_poltava_lookup():
    lookup = PoltavaLookup()

    def search(call):
        operation = json.loads(call.data["disconn"])["operation_type"]
        return address_fixture({"city": "poltava_cities.json", "street": "poltava_streets.json", "building": "poltava_houses.json"}[operation])

    http = FakeHttp(
        {
            "/power-outages/": address_fixture("poltava_filials.html"),
            "search-disconnection-cabinet.php": search,
            "disconnectinforesult-cabinet.php": address_fixture("poltava_result.json"),
        }
    )
    filials = run(lookup.options(http, [], ""))
    assert len(filials) == 28 and Choice("123", "Полтавська об’єднана філія") in filials
    assert run(lookup.options(http, ["123"], "Полтава")) == [Choice("11389", "місто Полтава")]
    assert json.loads(http.calls[-1].data["disconn"]) == {
        "operation_type": "city", "filial_id": "123", "city_id": "", "street_id": "",
    }  # fmt: skip
    assert run(lookup.options(http, ["123", "11389"], "Соборності")) == [Choice("1227174", "вул. Соборності")]
    houses = run(lookup.options(http, ["123", "11389", "1227174"], "10"))
    assert houses[0] == Choice("10", "10")  # asked by name: the answer numbers buildings 1, 2, 3…
    assert run(lookup.resolve(http, ["123", "11389", "1227174", "10"])).groups == ("1.1",)
    assert json.loads(http.calls[-1].data["disconn"]) == {"cityid": "11389", "streerid": "1227174", "house": "10"}
    empty = FakeHttp({"disconnectinforesult-cabinet.php": json.dumps([{"gp_qnum_1": None, "gp_qnum_2": None}])})
    assert run(lookup.resolve(empty, ["123", "11389", "1227174", "10"])).groups == ()


def test_zhytomyr_lookup():
    lookup = ZhytomyrLookup()
    page = address_fixture("zhytomyr_search.html").encode("cp1251")
    http = FakeHttp({"/unhooking-search.php": page})
    assert Choice("7", "Житомирський") in run(lookup.options(http, [], ""))
    assert run(lookup.options(http, ["7"], "Житомир")) == [Choice("16657", "місто Житомир")]
    assert http.calls[-1].params == {"rem_id": "7"}
    assert run(lookup.options(http, ["7", "16657"], "Київська")) == [Choice("173934", "вул. Київська")]
    street = ["7", "16657", "173934"]
    assert run(lookup.options(http, street, "9"))[0] == Choice("9", "9")
    assert http.calls[-1].params == {"rem_id": "7", "naspunkt_id": "16657", "vulica_id": "173934", "all": "1"}
    # Households win over businesses in the same house; "не вимикається" is not a group.
    assert run(lookup.resolve(http, [*street, "9"])).groups == ("1.2",)
    thirteen = run(lookup.resolve(http, [*street, "13"]))
    assert thirteen.groups == () and thirteen.other == ("не вимикається",)
    assert run(lookup.resolve(http, [*street, "86"])).groups == ("5.2",)  # businesses only

    # Since 25.11.2026 the site answers the same page whatever is asked: "search does not work",
    # never "nothing found" (which reads as a typo).
    blank = page.decode("cp1251").replace(' selected="1"', "").encode("cp1251")
    broken = FakeHttp({"/unhooking-search.php": blank})
    assert Choice("7", "Житомирський") in run(lookup.options(broken, [], ""))  # the first list is still there
    with pytest.raises(SearchUnavailable):
        run(lookup.options(broken, ["7"], "Житомир"))
    with pytest.raises(SearchUnavailable):
        run(lookup.resolve(broken, [*street, "9"]))


KHMELNYTSKYI_WORKBOOKS = {
    "Летичівський_РЕМ_09102026.xlsx": "khmelnytskyi_letychiv.xlsx",
    "Хмельницький_РЕМ_побут_09102026.xlsx": "khmelnytskyi_pobut.xlsx",
    "Хмельницький_РЕМ_непобут_09102026.xlsx": "khmelnytskyi_nepobut.xlsx",
}
KHMELNYTSKYI = "Хмельницький (Хмельницький РЕМ)"


def khmelnytskyi_http(routes=None):
    return FakeHttp(
        {
            "/page/pogodinni-vidkljuchennja": address_fixture("khmelnytskyi_queues.html"),
            **{name: address_bytes(fixture) for name, fixture in KHMELNYTSKYI_WORKBOOKS.items()},
            **(routes or {}),
        }
    )


def test_khmelnytskyi_lookup_reads_the_operators_workbooks():
    assert isinstance(operator("khmelnytskyi-oe").lookup, KhmelnytskyiLookup)
    lookup, http = KhmelnytskyiLookup(), khmelnytskyi_http()
    assert run(lookup.options(http, [], "Х")) == [] and http.calls == []  # too short to search
    assert run(lookup.options(http, [], "м. Хмельницький")) == [Choice(KHMELNYTSKYI, KHMELNYTSKYI)]
    # The page, then each РЕМ's workbook, households first; the PDFs are not needed.
    assert [c.url.removeprefix("https://hoe.com.ua") for c in http.calls] == [
        "/page/pogodinni-vidkljuchennja",
        "/Content/Uploads/GPV6/xls/Черги_на_відключення_Летичівський_РЕМ_09102026.xlsx",
        "/Content/Uploads/GPV6/xls/Черги_на_відключення_Хмельницький_РЕМ_побут_09102026.xlsx",
        "/Content/Uploads/GPV6/xls/Черги_на_відключення_Хмельницький_РЕМ_непобут_09102026.xlsx",
    ]
    # Villages of the same name in different РЕМ are told apart; only the name is searched.
    assert labels(run(lookup.options(http, [], "Іванківці"))) == ["Іванківці (Летичівський РЕМ)", "Іванківці (Хмельницький РЕМ)"]
    assert run(lookup.options(http, [], "РЕМ")) == []
    # "майданНезалежності" in the workbook.
    assert labels(run(lookup.options(http, [KHMELNYTSKYI], ""))) == ["майдан Незалежності", "вул. Храновського"]
    street = [KHMELNYTSKYI, "вул. Храновського"]
    assert labels(run(lookup.options(http, street, ""))) == ["4", "10/1", "11А", "12А", "16/1", "16/2"]
    assert run(lookup.options(http, street, "11а")) == [Choice("11А", "11А")]
    # The oblenergo's office: in this trimmed copy only the non-household workbook lists it.
    assert run(lookup.resolve(http, [*street, "11А"])) == Resolution(("5.2",))
    assert labels(run(lookup.options(http, ["Божиківці (Летичівський РЕМ)", "вул. Перемоги"], ""))) == ["КТП289"]
    assert len(http.calls) == 4  # the rest came from what was read
    for path in (["Нема (Летичівський РЕМ)"], [KHMELNYTSKYI, "вул. Нема"], [KHMELNYTSKYI, 1]):
        with pytest.raises(ValueError):
            run(lookup.options(http, path, ""))
    for path in ([*street, "999"], street, [*street, "11А", "1"]):
        with pytest.raises(ValueError):
            run(lookup.resolve(http, path))


def test_khmelnytskyi_lookup_reads_again_when_its_copy_is_old(monkeypatch):
    lookup, http = KhmelnytskyiLookup(), khmelnytskyi_http()
    run(lookup.options(http, [], "Загінці"))
    run(lookup.options(http, [], "Загінці"))
    assert len(http.calls) == 4
    now = khmelnytskyi.time.monotonic()
    monkeypatch.setattr(khmelnytskyi.time, "monotonic", lambda: now + khmelnytskyi.FILES_TTL + 1)
    assert labels(run(lookup.options(http, [], "Загінці"))) == ["Загінці (Летичівський РЕМ)"]
    assert len(http.calls) == 8
    lookup._forget(lookup._places)  # what the event loop does after FILES_TTL
    assert lookup._places is None


def test_khmelnytskyi_house_numbers_are_tidied():
    listed = ' 1, 10-а, 1 Б, 2/1"З", 53\\1, 8A, 4\'\'г\'\'/1, 18/2,п.1, 18/2,п.3, 11-, , -, а, б/н, КТП289, 20 / 1'
    assert split_houses(listed) == [
        "1", "10А", "1Б", "2/1З", "53/1", "8А", "4Г/1", "18/2", "18/2 п.1", "18/2", "18/2 п.3", "11", "КТП289", "20/1",
    ]  # fmt: skip
    assert split_houses("1\u202e2, 3\u200b") == ["1 2", "3"]  # invisible characters go
    assert len(split_houses(", ".join(map(str, range(5000))))) == khmelnytskyi.MAX_HOUSES


def test_khmelnytskyi_resolution():
    found = houses([(" 1, 2", "1.1", True), ("2, 3", "4.2", False), ("3", "Не входить", False), ("7, 7", "5.2", True)])
    assert resolution(found["2"]) == Resolution(("1.1",))  # households win over businesses in one house
    assert resolution(found["3"]) == Resolution(("4.2",), ("Не входить",))  # businesses only
    multi = houses([("7", "5.2", True), ("7", "1.1", True), ("6, 7", "1.1", True)])
    assert resolution(multi["7"]).groups == ("1.1", "5.2")  # several connections: most rows first


def test_khmelnytskyi_workbook_rows_are_cleaned():
    header = ["Населений пункт", "Вулиця", "Список будинків", "Черга/підчерга"]
    data = workbook(
        [
            ["Летичівський РЕМ\u202e (побутові споживачі)"],
            [],
            header,
            ["Загінці\u2066", "вул.\nБерегова", "1, 2", "1.1. підчерга"],
            ["Загінці", "вул. Берегова", " ", "1.2. підчерга"],  # no houses
            ["", "вул. Нова", "1", "1.1. підчерга"],  # no settlement
            ["Загінці", "хутірГуляк", "5", "Не входить"],
            ["Загінці", "вул. Довга", "7", ""],  # no queue
            ["Загінці", "вул. Коротка"],
            ["Загінці", "вул. Нова", "9", "3,2"],
        ]
    )
    assert khmelnytskyi.parse_queue_file(data) == (
        "Летичівський РЕМ",
        [
            ("Загінці", "вул. Берегова", "1, 2", "1.1"),
            ("Загінці", "хутір Гуляк", "5", "Не входить"),
            ("Загінці", "вул. Нова", "9", "3.2"),
        ],
    )
    # Columns are found by their names.
    moved = workbook([["Черга/підчерга", "Вулиця", "Населений пункт", "Список будинків"], ["2.1. підчерга", "вул. Миру", "Деражня", "4"]])
    assert khmelnytskyi.parse_queue_file(moved) == (None, [("Деражня", "вул. Миру", "4", "2.1")])
    for broken in (workbook([["Населений пункт", "Вулиця"], ["Деражня", "вул. Миру"]]), b"<html>"):
        with pytest.raises(SourceFormatError):
            khmelnytskyi.parse_queue_file(broken)
    # A street split over more rows than any real one would make every search of it slow.
    long_street = workbook([header] + [["Деражня", "вул. Миру", str(n), "1.1. підчерга"] for n in range(51)])
    with pytest.raises(SourceFormatError):
        khmelnytskyi.build_places([("Летичівський", True, long_street)])


def test_khmelnytskyi_only_the_operators_workbooks_are_read():
    page = address_fixture("khmelnytskyi_queues.html")
    files = khmelnytskyi.parse_queue_files(page)
    assert [(rem, household) for _, rem, household in files] == [
        ("Летичівський", True), ("Хмельницький", True), ("Хмельницький", False),
    ]  # fmt: skip
    links = [
        "/Content/Uploads/GPV6/xls/Черги_на_відключення_Летичівський_РЕМ_01092026.xlsx",  # older
        "https://evil.example/Content/Uploads/GPV6/xls/Черги_на_відключення_Злий_РЕМ_09102026.xlsx",
        "//evil.example/Content/Uploads/GPV6/xls/Черги_на_відключення_Злий_РЕМ_09102026.xlsx",
        "/Content/Uploads/GPV6/xls/Черги_на_відключення_..%2F..%2Fadmin_РЕМ_09102026.xlsx",
        "/Content/Uploads/../xls/Черги_на_відключення_Злий_РЕМ_09102026.xlsx",
        "/Content/Uploads/GPV6/xls/Черги_на_відключення_Злий_РЕМ_09102026.xlsx?x=1",
    ]
    extra = "".join(f'<li><a href="{link}">x</a></li>' for link in links)
    assert khmelnytskyi.parse_queue_files(page.replace("</ul>", extra + "</ul>", 1)) == files
    newer = '<li><a href="/Content/Uploads/GPV6/xls/%D0%A7%D0%B5%D1%80%D0%B3%D0%B8_на_відключення_Летичівський_РЕМ_20102026.xlsx">x</a></li>'
    assert khmelnytskyi.parse_queue_files(page.replace("</ul>", newer + "</ul>", 1))[0][0].endswith("_РЕМ_20102026.xlsx")
    many = "".join(f'<a href="/Content/Uploads/GPV6/xls/Черги_на_відключення_Р{n}_РЕМ_09102026.xlsx">x</a>' for n in range(21))
    for broken in ("<html></html>", '<div class="post">нічого</div>', f'<div class="post">{many}</div>'):
        with pytest.raises(SourceFormatError):
            khmelnytskyi.parse_queue_files(broken)


def ternopil_http(**routes):
    return FakeHttp(
        {
            "/pw_cities": address_fixture("ternopil_cities.json"),
            "/pw_streets": address_fixture("ternopil_streets.json"),
            "/pw-accounts/building-names": address_fixture("ternopil_buildings.json"),
            "/a_gpv_g": address_fixture("ternopil_gpv.json"),
            **routes,
        }
    )


def test_ternopil_lookup_gives_the_address_key():
    lookup, http = operator("ternopil-oe").lookup, ternopil_http()
    assert run(lookup.options(http, [], "м. Тернопіль")) == [Choice("1032", "Тернопіль (Тернопільська громада)")]
    assert run(lookup.options(http, ["1032"], "Руська")) == [Choice("10035", "вул. Руська")]
    houses = run(lookup.options(http, ["1032", "10035"], ""))
    assert len(houses) == 16 and labels(houses)[:3] == ["1", "2", "2-А"]  # "12-А" listed twice in the answer
    resolution = run(lookup.resolve(http, ["1032", "10035", "2-А"]))
    assert resolution.groups == ("1.2",) and resolution.address == "1032/10035/2-А"
    with pytest.raises(ValueError):
        run(lookup.resolve(http, ["1032", "10035", "404"]))


def test_ternopil_schedule():
    schedules = ternopil.parse(json.loads(address_fixture("ternopil_gpv.json")))
    s = schedules[OCT17]
    assert s.updated_at == datetime(2026, 10, 17, 18, 52, 36, tzinfo=KYIV)  # "18:52:36Z" is Kyiv time
    assert list(s.groups) == ["3.2"]
    assert spans(s, "3.2") == [("19:30", "20:00", True), ("20:00", "22:00", False), ("22:00", "22:30", True)]
    assert ternopil.parse({"hydra:member": None, "hydra:totalItems": 0}) == {}
    broken = json.loads(address_fixture("ternopil_gpv.json"))
    broken["hydra:member"][0]["dataJson"]["3.2"]["times"]["10:00"] = "<script>"
    assert ternopil.parse(broken)[OCT17].unknown == {"3.2": "Нерозпізнаний графік"}
    for hostile in ([], {"hydra:member": "x"}, {"hydra:member": [{"dataJson": {}}]}, {"hydra:member": [{}] * 50}):
        with pytest.raises(SourceFormatError):
            ternopil.parse(hostile)


def test_ternopil_queues_of_the_southern_districts_are_queues_of_their_own():
    # Since 11.12.2026 (#19): "1.1#Пд" has other hours than "1.1"; dropping it read as power all day.
    buildings = json.dumps({"buildingNames": [
        {"buildingName": "1", "chergGpv": "1.1#Пд"}, {"buildingName": "2", "chergGpv": "1.1"},
        {"buildingName": "3", "chergGpv": "Не входить"},
    ]})  # fmt: skip
    lookup, http = operator("ternopil-oe").lookup, ternopil_http(**{"/pw-accounts/building-names": buildings})
    assert run(lookup.resolve(http, ["1032", "10035", "1"])).groups == ("1.1#Пд",)
    assert run(lookup.resolve(http, ["1032", "10035", "2"])).groups == ("1.1",)
    assert run(lookup.resolve(http, ["1032", "10035", "3"])).other == ("Не входить",)
    assert {"1.1", "1.1#Пд", "6.2#Пд"} <= set(operator("ternopil-oe").groups)

    payload = json.loads(address_fixture("ternopil_gpv.json"))
    data = payload["hydra:member"][0]["dataJson"]
    data["3.2#Пд"] = data.pop("3.2")
    schedule = ternopil.parse(payload)[OCT17]
    assert list(schedule.groups) == ["3.2#Пд"] and spans(schedule, "3.2#Пд")[1] == ("20:00", "22:00", False)
    # A name nobody has seen yet is a failure of the source, never a day without outages.
    data["новa черга"] = data.pop("3.2#Пд")
    with pytest.raises(SourceFormatError):
        ternopil.parse(payload)
    assert [ternopil.queue(v) for v in ("4,2", " 4.2#Пд ", "4.2#", "#Пд", "4.2#<b>", "4.2#Пд#Пд", None)] == [
        "4.2", "4.2#Пд", None, None, None, None, None,
    ]  # fmt: skip


def test_ternopil_fetches_one_address_like_the_site():
    source, http = operator("ternopil-oe").sources[0], ternopil_http()
    schedules = run(source.fetch_address(http, kyiv(date(2026, 10, 18), 9), "1032/10035/2-А"))
    assert list(schedules) == [OCT17]
    call = http.calls[-1]
    assert call.params == {
        "after": "2026-10-17T12:00:00+00:00", "before": "2026-10-19T00:00:00+00:00", "time": "1032100352-А",
    }  # fmt: skip
    assert base64.b64decode(call.headers["X-debug-key"]).decode() == "1032/10035/2-А"
    assert run(source.fetch(http, kyiv(date(2026, 10, 18), 9))) == {}  # nothing to ask without an address
    for hostile in ("1032/10035", "a/b/c", "1/2/" + "x" * 40, "1/2/\n", ""):
        assert not source.valid_address(hostile)
        with pytest.raises(ValueError):
            run(source.fetch_address(http, kyiv(date(2026, 10, 18), 9), hostile))


def test_redact_drops_query_strings():
    message = "GET https://api-poweron.toe.com.ua/api/a_gpv_g?time=103210035&after=x: HTTP 500"
    assert redact(message) == "GET https://api-poweron.toe.com.ua/api/a_gpv_g?…: HTTP 500"


def test_response_cache_expires_and_stays_within_its_size():
    now = [0.0]
    entry = ResponseCache.OVERHEAD + 400 + len(repr(("a",)))
    cache = ResponseCache(ttl=10, max_bytes=2 * entry + 100, clock=lambda: now[0])

    def response(size):
        return Response("https://x.invalid/", 200, CIMultiDict(), b"x" * size, "utf-8")

    cache.put(("a",), response(400))
    cache.put(("b",), response(400))
    assert cache.get(("a",)) is not None  # now the most recently used
    cache.put(("c",), response(400))  # over the budget: "b" goes
    assert cache.get(("b",)) is None and cache.get(("a",)) and cache.get(("c",))
    cache.put(("huge",), response(5000))
    assert cache.get(("huge",)) is None
    now[0] = 11
    assert cache.get(("a",)) is None


def test_response_cache_counts_tiny_answers_and_their_number():
    """Empty bodies still cost memory: keys, headers and the entry itself are counted."""
    cache = ResponseCache(ttl=60, max_bytes=50 * 1024 * 1024, max_entries=100)
    headers = CIMultiDict({"X-Padding": "y" * 1000})
    for i in range(1000):
        cache.put(("q", str(i)), Response("https://x.invalid/", 200, headers, b"", "utf-8"))
    assert len(cache._items) == 100 and cache.get(("q", "999")) and cache.get(("q", "0")) is None
    small = ResponseCache(ttl=60, max_bytes=10_000)
    for i in range(1000):
        small.put(("q", str(i)), Response("https://x.invalid/", 200, headers, b"", "utf-8"))
    assert small._bytes <= 10_000 and 0 < len(small._items) < 10


def test_caching_fetcher_asks_once_and_spaces_requests():
    hits = []

    async def handler(request):
        hits.append((request.path_qs, asyncio.get_running_loop().time()))
        return web.Response(text="[]")

    async def scenario():
        app = web.Application()
        app.router.add_get("/{tail:.*}", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        try:
            async with aiohttp.ClientSession() as session:
                cache, throttle = ResponseCache(60, 64 * 1024), Throttle(0.2)
                http = CachingFetcher(
                    session, ["127.0.0.1"], schemes=["http"], ports=[port], cache=cache, throttle=throttle
                )
                base = f"http://127.0.0.1:{port}/streets"
                await asyncio.gather(*(http.get(base, params={"q": "a"}) for _ in range(3)))
                await http.get(base, params={"q": "b"})
                with pytest.raises(Exception, match="not allowed"):
                    await http.get("https://evil.example/")
        finally:
            await runner.cleanup()

    asyncio.run(scenario())
    assert [path for path, _ in hits] == ["/streets?q=a", "/streets?q=b"]
    assert hits[1][1] - hits[0][1] >= 0.19


def prykarpattia_http(status=200, name="one"):
    return FakeHttp({"/schedule-by-search": (status, address_fixture(f"prykarpattia_{name}.json"))})


def test_prykarpattia_lookup_asks_only_for_the_whole_address():
    """No directory: town and street are taken as typed, the house step asks the site."""
    lookup, http = operator("prykarpattia-oe").lookup, prykarpattia_http()
    assert run(lookup.options(http, [], "м. Калуш")) == [Choice("Калуш", "Калуш")]
    assert run(lookup.options(http, ["Калуш"], "вул. Грушевського")) == [Choice("Грушевського", "Грушевського")]
    assert run(lookup.options(http, [], "")) == [] and http.calls == []
    assert run(lookup.options(http, ["Калуш", "Грушевського"], "буд. 1")) == [Choice("1", "1")]
    assert run(lookup.resolve(http, ["Калуш", "Грушевського", "1"])) == Resolution(("3.1",))
    asked = {"accountNumber": "", "userSearchChoice": "pob", "address": "Калуш,Грушевського,1"}
    assert [(c.method, c.url, c.data) for c in http.calls] == [
        ("POST", "https://be-svitlo.oe.if.ua/schedule-by-search", asked)
    ] * 2


def test_prykarpattia_lookup_several_queues_and_no_such_address():
    lookup = PrykarpattiaLookup()
    path = ["Івано-Франківськ", "Незалежності", "10"]
    assert run(lookup.resolve(prykarpattia_http(300, "many"), path)).groups == ("1.1", "1.2")
    nowhere = prykarpattia_http(404, "none")
    assert run(lookup.options(nowhere, path[:2], "99999")) == []
    with pytest.raises(ValueError):
        run(lookup.resolve(nowhere, [*path[:2], "99999"]))
    with pytest.raises(ValueError):
        run(lookup.resolve(nowhere, path[:2]))


def test_prykarpattia_a_broken_search_is_not_a_missing_address():
    """404 means "no such address" only in the search's own words; anything else is a failure."""
    path = ["Калуш", "Грушевського"]
    for answer in ((404, "<html>Not Found</html>"), (404, '{"error": "Not Found"}'), (404, "[]"), (500, "{}")):
        with pytest.raises(FetchError):
            run(PrykarpattiaLookup().options(FakeHttp({"/schedule-by-search": answer}), path, "1"))
    good = {"note": "x", "hasQueue": "yes", "queue": "3", "subQueue": "1"}
    assert parse_search(200, {"current": good}).groups == ("3.1",)
    for bad in (
        {**good, "queue": "9"},
        {**good, "queue": None},
        {**good, "hasQueue": "?"},
        {**good, "note": None},
        {**good, "hasQueue": "many"},
        {**good, "hasQueue": "many", "possibleQueues": ["1.1"] * 100},
        {**good, "hasQueue": "many", "possibleQueues": [["1.1"], None, 7]},
    ):
        with pytest.raises(SourceFormatError):
            parse_search(200, {"current": bad})
    many = {"note": "", "hasQueue": "many", "possibleQueues": ["6.2", "1.1", "6.2", "<b>", "9.9"]}
    assert parse_search(300, {"current": many}).groups == ("6.2", "1.1")


def test_prykarpattia_typed_text_becomes_a_name_or_a_house():
    assert place("м. Івано Франківськ") == place("івано–франківськ") == "Івано-Франківськ"
    assert place("с. Кам’янка") == "Кам'янка" and place("вулиця 8 Березня") == "8 Березня"
    assert house("136-а") == house("буд. 136 А") == house("№136а") == "136А"
    assert house("4/1") == "4/1" and house("10-12") == "10-12"
    # A comma would shift the parts of the address; the rest is nothing a name has.
    for hostile in ("Калуш,Грушевського", "%", "_", "Кал_ш", "Калу%", "", "  ", "-", "а&accountNumber=1", "x;y", "<b>", "а" + chr(92) + "б"):
        assert place(hostile) is None, hostile
    for hostile in ("", "А", "1,2", "1%", "1&x=2", "1_"):
        assert house(hostile) is None, hostile
    http = prykarpattia_http()
    for path in (["Калуш,x", "Грушевського", "1"], ["Калуш", "%", "1"], ["Калуш", "Грушевського", "1,2"]):
        with pytest.raises(ValueError):
            run(PrykarpattiaLookup().resolve(http, path))
    assert http.calls == []

