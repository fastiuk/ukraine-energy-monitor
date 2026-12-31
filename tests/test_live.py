"""Every source and address lookup against the real site, run daily in CI to notice changes.

Skipped unless LIVE=1, so the regular test run stays offline. Each source is checked on
its own (fallbacks too): a failure names the operator and the source that broke. A fallback
whose site is down for the moment is said in the job summary and is no failure; so is a picture
the server did not give to a connection from abroad.
"""

import asyncio
import os
import re
import time

import aiohttp
import pytest

from ua_outages import (
    AddressSource,
    Fetcher,
    FetchError,
    NoPicture,
    NotApplied,
    SearchUnavailable,
    SiteMaintenance,
    SourceBlocked,
    SourceStopped,
    now_kyiv,
    operator,
)
from ua_outages.http import new_session
from ua_outages.registry import OPERATORS, available_operators
from ua_outages.status import RETRY_AFTER, cell  # cell: directory labels as plain text in the summary


def twice(request):
    """Run a live request; once more after a pause if it fails: sites time out or answer 502 now
    and then, which says nothing about our code."""
    try:
        return asyncio.run(request())
    except (NotApplied, SourceBlocked):
        raise
    except Exception:
        time.sleep(RETRY_AFTER)
        return asyncio.run(request())


def site_down(err: FetchError) -> bool:
    """No answer, or the server's own error (5xx, 429): it passes by itself. Not a 404: that is an address
    that moved, and ours to fix."""
    if isinstance(err.__cause__, (aiohttp.ClientError, TimeoutError)):
        return True
    return re.search(r": HTTP (5\d\d|429)$", str(err)) is not None


pytestmark = pytest.mark.skipif(os.environ.get("LIVE") != "1", reason="set LIVE=1 to query the real sources")

#: GitHub's own runners are abroad, where some sites don't answer. A self-hosted runner in
#: Ukraine sets UKRAINE_NETWORK=1 and checks every site.
ABROAD = os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("UKRAINE_NETWORK") != "1"
#: Per-address sources are checked through a looked-up address below.
CASES = [(o, s) for o in available_operators() for s in o.sources if not isinstance(s, AddressSource)]
#: What a person would type at each step of the search; the best match is taken.
ADDRESSES = {
    "dtek-kem": ["Хрещатик", "1"],
    "dtek-dnem": ["Дніпро", "Шевченка", "1"],
    "cek": ["Дніпровське", "Набережна", "1"],
    "lviv-oe": ["Львів", "Ринок", "21"],  # "Ринок, 1" left LOE's directory in Dec 2026
    "mykolaiv-oe": ["Миколаївський", "Миколаїв", "Шевченка", "1"],
    "poltava-oe": ["Полтавська об", "Полтава", "Соборності", "10"],
    "zhytomyr-oe": ["Житомирський", "Житомир", "Київська", "5"],
    "ternopil-oe": ["Тернопіль", "Руська", "1"],
    "prykarpattia-oe": ["м. Івано-Франківськ", "вул. Індустріальна", "34"],  # the oblenergo's own office
    "khmelnytskyi-oe": ["Хмельницький", "Храновського", "11А"],  # the oblenergo's own office
}


def _summary(line: str) -> None:
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    print(line)


def test_every_lookup_has_a_live_case():
    assert {o.id for o in OPERATORS if o.lookup} == set(ADDRESSES)


@pytest.mark.parametrize("operator_id", ADDRESSES)
def test_address_lookup(operator_id):
    op = operator(operator_id)
    lookup = op.lookup
    if lookup.ukraine_only and ABROAD:
        pytest.skip("the site blocks requests from outside Ukraine")

    async def search():
        async with new_session() as session:
            http = Fetcher(session, lookup.hosts, max_bytes=lookup.max_bytes)
            path = []
            for query in ADDRESSES[operator_id]:
                choices = await lookup.options(http, [c.id for c in path], query)
                assert choices, f"{operator_id}: nothing found for {query!r} at step {len(path) + 1}"
                path.append(choices[0])
                await asyncio.sleep(lookup.request_gap)
            resolution = await lookup.resolve(http, [c.id for c in path])
            schedules = None
            if op.by_address:
                source = op.sources[0]
                assert source.valid_address(resolution.address)
                schedules = await source.fetch_address(Fetcher(session, source.hosts), now_kyiv(), resolution.address)
            return path, resolution, schedules

    try:
        path, resolution, schedules = twice(search)
    except NotApplied as err:
        pytest.skip(f"the operator shows no address search while schedules do not apply: {err}")
    except SearchUnavailable as err:
        # The operator's own search is broken (Zhytomyr's from 25.11 to 27.12.2026): people get told so and
        # pick from the list. Said in the job summary, so it is not forgotten.
        _summary(f"- **{operator_id}** адреса: пошук на сайті оператора не працює ({err})")
        pytest.skip(f"the operator's address search does not work: {err}")
    address = ", ".join(c.label for c in path)
    # Some operators show an address's group only while schedules apply: they say why.
    assert resolution.groups or resolution.reason, f"{operator_id}: {address} is in no group ({resolution.other})"
    assert set(resolution.groups) <= set(op.groups), f"{operator_id}: unknown groups {resolution.groups}"
    line = f"- **{operator_id}** адреса: {cell(address)} → {', '.join(resolution.groups)}"
    if schedules is not None:
        for schedule in schedules.values():
            assert set(schedule.mentioned_groups()) <= set(op.groups)
            assert not schedule.unparsed_groups(), f"{operator_id}: unparsed groups {schedule.unparsed_groups()}"
        line += f"; графік: {', '.join(f'{d:%d.%m}' for d in schedules) or 'не опубліковано'}"
    _summary(line)


@pytest.mark.parametrize("operator, source", CASES, ids=[f"{o.id}-{s.name}" for o, s in CASES])
def test_source(operator, source):
    if source.ukraine_only and ABROAD:
        pytest.skip("the site blocks requests from outside Ukraine; the bot's own alerts cover it")
    async def fetch():
        async with new_session() as session:
            return await source.fetch(Fetcher(session, source.hosts), now_kyiv())

    try:
        schedules = twice(fetch)
    except SourceBlocked as err:
        # Bot protection on GitHub's IPs comes and goes; it says nothing about the format,
        # and the bot falls back to the operator's next source when it happens. A fallback
        # behind it is no news either: we never get around it, and the status check says when
        # the operator's primary source is down too.
        if ABROAD or source is not operator.sources[0]:
            pytest.skip(f"blocked by the site's bot protection: {err}")
        raise
    except SiteMaintenance as err:
        # The site itself says so. Of a fallback it is said in the summary; a primary source is a failure.
        if source is operator.sources[0]:
            raise
        _summary(f"- **{operator.id}** / {source.name}: на сайті оператора технічні роботи")
        pytest.skip(f"the fallback's site is under maintenance: {err}")
    except NoPicture as err:
        # 29.12.2026: Volyn's server gave {} to this runner and the picture to Ukraine. The bot checks from there.
        if not ABROAD:
            raise
        _summary(f"- **{operator.id}** / {source.name}: сервер не віддав картинку з-за кордону")
        pytest.skip(f"no picture for this connection from abroad: {err}")
    except SourceStopped as err:
        # 31.12.2026: Odesa's file in the mirror stayed on the day before while DTEK's page answered: five red
        # runs. A mirror that is the operator's first source (Kyiv region) is a failure.
        if source is operator.sources[0]:
            raise
        _summary(f"- **{operator.id}** / {source.name}: запасне джерело не оновлюється ({cell(str(err))})")
        pytest.skip(f"the fallback is no longer updated: {err}")
    except FetchError as err:
        # 28.12.2026: GitHub answered 503 for the mirror's file, and the whole run was red. An operator
        # with no working source at all is the status check's to report, every three hours.
        if source is operator.sources[0] or not site_down(err):
            raise
        _summary(f"- **{operator.id}** / {source.name}: запасне джерело недоступне ({cell(str(err))})")
        pytest.skip(f"the fallback's site is down: {err}")
    unknown_groups = set()
    lines = []
    for day, schedule in schedules.items():
        extra = set(schedule.mentioned_groups()) - set(operator.groups)
        assert not extra, f"{operator.id}: groups the registry does not know: {sorted(extra)}"
        unknown_groups |= set(schedule.unparsed_groups())
        lines.append(f"{day:%d.%m}: {len(schedule.groups)} груп, нерозпізнано {len(schedule.unknown)}")
    _summary(f"- **{operator.id}** / {source.name}: " + ("; ".join(lines) or "графіків немає"))
    assert not unknown_groups, f"{operator.id}: unparsed groups {sorted(unknown_groups)}"
