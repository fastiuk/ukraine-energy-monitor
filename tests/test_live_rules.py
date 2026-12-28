"""What makes the daily live run (``test_live.py``) red, without the network."""

from types import SimpleNamespace

import aiohttp
import pytest
import test_live

from ua_outages import Fetcher, FetchError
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
