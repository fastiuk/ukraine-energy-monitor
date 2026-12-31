"""What makes the daily live run (``test_live.py``) red, without the network."""

from types import SimpleNamespace

import aiohttp
import pytest
import test_live

from ua_outages import Fetcher, FetchError, NoPicture, SourceStopped
from ua_outages.providers.base import SourceFormatError

URL = "https://mirror.example/data/odesa.json"


class Session:
    """Answers every request with one HTTP status, or fails with an exception."""

    def __init__(self, answer):
        self.answer = answer
        self.asked = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def request(self, method, url, **options):
        self.asked += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return Answer(self.answer, url)


class Answer:
    def __init__(self, status, url):
        self.status, self.url, self.headers = status, url, {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None


class Source:
    ukraine_only = False
    hosts = frozenset({"mirror.example"})
    name = "source"

    async def fetch(self, http, now):
        await http.get(URL)


def check(monkeypatch, answer, *, fallback):
    """One source's live test: what it raised, and how many times the site was asked."""
    session, source = Session(answer), Source()
    monkeypatch.setattr(test_live, "new_session", lambda: session)
    monkeypatch.setattr(test_live, "RETRY_AFTER", 0)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    op = SimpleNamespace(id="dtek-oem", groups=(), sources=(Source(), source) if fallback else (source,))
    with pytest.raises((FetchError, pytest.skip.Exception)) as caught:
        test_live.test_source(op, source)
    return caught.value, session.asked


DOWN = [503, 500, 429, TimeoutError(), aiohttp.ServerDisconnectedError()]


@pytest.mark.parametrize("answer", DOWN, ids=repr)
def test_a_fallback_that_is_down_is_noted_not_a_failure(monkeypatch, capsys, answer):
    result, asked = check(monkeypatch, answer, fallback=True)
    assert isinstance(result, pytest.skip.Exception) and asked >= 2  # asked again first
    assert "**dtek-oem** / source: запасне джерело недоступне" in capsys.readouterr().out


@pytest.mark.parametrize("answer", DOWN, ids=repr)
def test_a_primary_source_that_is_down_is_a_failure(monkeypatch, answer):
    assert isinstance(check(monkeypatch, answer, fallback=False)[0], FetchError)


@pytest.mark.parametrize("answer", [404, 403, 410])
def test_a_fallback_that_moved_is_a_failure(monkeypatch, answer):
    assert isinstance(check(monkeypatch, answer, fallback=True)[0], FetchError)


def test_a_fallback_in_another_format_is_a_failure(monkeypatch):
    class Changed(Source):
        async def fetch(self, http, now):
            raise SourceFormatError("the format changed")

    source = Changed()
    monkeypatch.setattr(test_live, "RETRY_AFTER", 0)
    with pytest.raises(SourceFormatError):
        test_live.test_source(SimpleNamespace(id="dtek-oem", groups=(), sources=(Source(), source)), source)


@pytest.mark.parametrize("fallback", [True, False])
def test_a_mirror_that_stopped_is_a_failure_only_as_the_first_source(monkeypatch, capsys, fallback):
    """Odesa's file stayed on 30.12.2026 for a day while DTEK's page answered."""

    class Stopped(Source):
        async def fetch(self, http, now):
            raise SourceStopped("outage-data-ua: the mirror stopped on 2026-12-30")

    source = Stopped()
    monkeypatch.setattr(test_live, "RETRY_AFTER", 0)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    op = SimpleNamespace(id="dtek-oem", groups=(), sources=(Source(), source) if fallback else (source,))
    with pytest.raises(pytest.skip.Exception if fallback else SourceStopped):
        test_live.test_source(op, source)
    assert ("запасне джерело не оновлюється" in capsys.readouterr().out) is fallback


@pytest.mark.parametrize("abroad", [True, False])
def test_no_picture_is_a_failure_only_in_ukraine(monkeypatch, capsys, abroad):
    """Volyn's server gave {} to one of GitHub's runners on 29.12.2026, and the picture to Ukraine."""

    class Empty(Source):
        asked = 0

        async def fetch(self, http, now):
            self.asked += 1
            raise NoPicture("Volyn: the server gave an empty {} instead of the picture")

    source = Empty()
    monkeypatch.setattr(test_live, "RETRY_AFTER", 0)
    monkeypatch.setattr(test_live, "ABROAD", abroad)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    with pytest.raises(pytest.skip.Exception if abroad else NoPicture):
        test_live.test_source(SimpleNamespace(id="volyn-oe", groups=(), sources=(source,)), source)
    assert source.asked == 2
    assert ("сервер не віддав картинку з-за кордону" in capsys.readouterr().out) is abroad
