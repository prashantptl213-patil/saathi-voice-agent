"""News via Currents API: used when a key is set, falls back to DuckDuckGo otherwise or on errors."""
import asyncio

import httpx

from backend.core.config import settings
from backend.tools import builtin

SAMPLE = {"status": "ok", "news": [
    {"title": "Metro Yellow Line opens", "description": "BMRCL opens the line.", "url": "https://www.thehindu.com/a",
     "published": "2026-11-25 09:30:00 +0000"},
    {"title": "Second story", "description": "x" * 500, "url": "https://example.com/b", "published": "2026-11-24 10:00:00 +0000"},
]}


def _fake_transport(seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=SAMPLE)
    return httpx.MockTransport(handler)


def _patch_client(monkeypatch, transport):
    real = httpx.AsyncClient
    monkeypatch.setattr(builtin.httpx, "AsyncClient", lambda **kw: real(transport=transport, **kw))


def test_currents_used_when_key_set(monkeypatch):
    seen = []
    monkeypatch.setattr(settings, "currents_api_key", "test-key")
    _patch_client(monkeypatch, _fake_transport(seen))
    res = asyncio.run(builtin.web_search("latest news on Bangalore metro", news=True, max_results=5))
    assert res["source"] == "Currents API"
    assert res["results"][0]["title"] == "Metro Yellow Line opens"
    assert res["results"][0]["site"] == "thehindu.com"
    assert len(res["results"][1]["snippet"]) == 300
    req = seen[0]
    assert req.url.path.endswith("/search") and req.url.params["keywords"] == "on Bangalore metro"
    assert req.headers["Authorization"] == "test-key" and "test-key" not in str(req.url)


def test_headlines_without_topic_use_latest(monkeypatch):
    seen = []
    monkeypatch.setattr(settings, "currents_api_key", "test-key")
    _patch_client(monkeypatch, _fake_transport(seen))
    asyncio.run(builtin._currents_news("aaj ki latest news", 5))
    assert seen[0].url.path.endswith("/latest-news") and seen[0].url.params["country"] == "IN"


def test_falls_back_to_web_search(monkeypatch):
    monkeypatch.setattr(settings, "currents_api_key", "test-key")

    async def boom(*a):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(builtin, "_currents_news", boom)
    monkeypatch.setattr(builtin, "_search_sync", lambda q, n, news: [{"title": "ddg", "url": "https://x.in/1"}])
    res = asyncio.run(builtin.web_search("cricket news", news=True))
    assert res["results"][0]["title"] == "ddg" and "source" not in res


def test_no_key_skips_currents(monkeypatch):
    monkeypatch.setattr(settings, "currents_api_key", "")

    async def never(*a):
        raise AssertionError("Currents called without a key")
    monkeypatch.setattr(builtin, "_currents_news", never)
    monkeypatch.setattr(builtin, "_search_sync", lambda q, n, news: [])
    assert asyncio.run(builtin.web_search("news", news=True))["results"] == []
