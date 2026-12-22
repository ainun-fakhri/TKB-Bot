"""Test offline untuk command API di `cogs.fun`."""

import asyncio
from types import SimpleNamespace

import aiohttp
import pytest

import config
import utils
from cogs.fun import Fun


class _FakeContext:
    def __init__(self) -> None:
        self.messages: list[str] = []
        self.deferred = False

    async def defer(self) -> None:
        self.deferred = True

    async def send(self, message: str) -> None:
        self.messages.append(message)


def _quote_payload() -> list[dict[str, str]]:
    return [{"q": "Hidup itu indah", "a": "Penulis"}]


def test_get_quote_formats_and_caches_response(monkeypatch) -> None:
    calls = 0

    async def run():
        nonlocal calls
        cog = Fun(client=SimpleNamespace())
        try:

            async def fake_fetch_json(url: str):
                nonlocal calls
                calls += 1
                assert url == config.QUOTE_API_URL
                return _quote_payload()

            monkeypatch.setattr(cog, "fetch_json", fake_fetch_json)
            return await cog._get_quote(), await cog._get_quote()
        finally:
            await cog.cog_unload()

    assert asyncio.run(run()) == ("Hidup itu indah -Penulis",) * 2
    assert calls == 1


@pytest.mark.parametrize("failure", ["timeout", "client_error", "invalid_payload"])
def test_get_quote_reports_unavailable_when_api_fails_without_cache(
    monkeypatch,
    failure: str,
) -> None:
    async def run():
        cog = Fun(client=SimpleNamespace())
        try:

            async def fake_fetch_json(url: str):
                if failure == "timeout":
                    raise asyncio.TimeoutError
                if failure == "client_error":
                    raise aiohttp.ClientError("boom")
                return [{"q": "", "a": "Penulis"}]

            monkeypatch.setattr(cog, "fetch_json", fake_fetch_json)
            return await cog._get_quote()
        finally:
            await cog.cog_unload()

    assert asyncio.run(run()) == "Maaf, layanan quote sedang tidak tersedia."


def test_get_quote_falls_back_to_stale_cache_on_timeout(monkeypatch) -> None:
    async def run():
        cog = Fun(client=SimpleNamespace())
        try:
            cog.quote_cache = utils.TTLCache(0)
            cog.quote_cache.set("Quote lama -Penulis")

            async def fake_fetch_json(url: str):
                raise asyncio.TimeoutError

            monkeypatch.setattr(cog, "fetch_json", fake_fetch_json)
            return await cog._get_quote()
        finally:
            await cog.cog_unload()

    assert asyncio.run(run()) == "Quote lama -Penulis"


def test_quote_command_sends_cached_quote() -> None:
    async def run():
        cog = Fun(client=SimpleNamespace())
        try:
            cog.quote_cache.set("Hidup itu indah -Penulis")
            ctx = _FakeContext()
            await cog.quote.callback(cog, ctx)
            return ctx.messages
        finally:
            await cog.cog_unload()

    assert asyncio.run(run()) == ["Hidup itu indah -Penulis"]


def test_cat_command_sends_validated_fact(monkeypatch) -> None:
    async def run():
        cog = Fun(client=SimpleNamespace())
        try:

            async def fake_fetch_json(url: str):
                assert url == config.CAT_FACT_API_URL
                return {"fact": "Kucing tidur 16 jam sehari."}

            monkeypatch.setattr(cog, "fetch_json", fake_fetch_json)
            ctx = _FakeContext()
            await cog.cat.callback(cog, ctx)
            return ctx.messages
        finally:
            await cog.cog_unload()

    assert asyncio.run(run()) == ["Kucing tidur 16 jam sehari."]


@pytest.mark.parametrize("failure", ["timeout", "invalid_payload"])
def test_cat_command_sends_fallback_on_failure(monkeypatch, failure: str) -> None:
    async def run():
        cog = Fun(client=SimpleNamespace())
        try:

            async def fake_fetch_json(url: str):
                if failure == "timeout":
                    raise asyncio.TimeoutError
                return {"fact": 123}

            monkeypatch.setattr(cog, "fetch_json", fake_fetch_json)
            ctx = _FakeContext()
            await cog.cat.callback(cog, ctx)
            return ctx.messages
        finally:
            await cog.cog_unload()

    assert asyncio.run(run()) == ["Maaf, layanan fakta kucing sedang tidak tersedia."]


def test_quote_command_defers_interaction_before_network() -> None:
    async def run():
        cog = Fun(client=SimpleNamespace())
        try:

            async def fake_fetch_json(url: str):
                raise asyncio.TimeoutError

            cog.quote_cache.set("Hidup itu indah -Penulis")
            ctx = _FakeContext()
            await cog.quote.callback(cog, ctx)
            return ctx.deferred
        finally:
            await cog.cog_unload()

    assert asyncio.run(run()) is True


def test_cat_command_defers_interaction_before_network(monkeypatch) -> None:
    async def run():
        cog = Fun(client=SimpleNamespace())
        try:

            async def fake_fetch_json(url: str):
                return {"fact": "Kucing tidur 16 jam sehari."}

            monkeypatch.setattr(cog, "fetch_json", fake_fetch_json)
            ctx = _FakeContext()
            await cog.cat.callback(cog, ctx)
            return ctx.deferred
        finally:
            await cog.cog_unload()

    assert asyncio.run(run()) is True
