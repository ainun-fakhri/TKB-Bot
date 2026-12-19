"""Test offline untuk cog `sholat`: lokasi, embed, dan fallback jadwal."""

import asyncio
from datetime import date
from types import SimpleNamespace

import aiohttp
import pytest

import config
import utils
from cogs.sholat import (
    Sholat,
    SholatRateLimited,
    SholatUnavailable,
    SholatView,
)


def _schedule_payload(day: date = date(2026, 12, 6)) -> dict:
    return {
        "status": True,
        "data": {
            "kabko": "KOTA SURABAYA",
            "jadwal": {
                day.isoformat(): {
                    "subuh": "03:41",
                    "dzuhur": "11:24",
                    "ashar": "14:49",
                    "maghrib": "17:39",
                    "isya": "18:55",
                }
            },
        },
    }


def _schedule() -> utils.SholatSchedule:
    return utils.SholatSchedule(
        city="KOTA SURABAYA",
        subuh="03:41",
        dzuhur="11:24",
        ashar="14:49",
        maghrib="17:39",
        isya="18:55",
    )


def _city() -> utils.SholatCity:
    return utils.SholatCity(id=config.SHOLAT_FALLBACK_CITY_ID, name="KOTA SURABAYA")


def test_load_locations_reads_packaged_data() -> None:
    cog = Sholat.__new__(Sholat)

    provinces = cog._load_locations()

    assert len(provinces) == 38


@pytest.mark.parametrize("content", [None, "{not json", '{"provinces": []}'])
def test_load_locations_falls_back_on_invalid_file(
    tmp_path,
    monkeypatch,
    content: str | None,
) -> None:
    path = tmp_path / "sholat_locations.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    monkeypatch.setattr(config, "SHOLAT_LOCATIONS_PATH", path)
    cog = Sholat.__new__(Sholat)

    provinces = cog._load_locations()

    assert provinces == (
        utils.SholatProvince(
            name=config.SHOLAT_FALLBACK_PROVINCE_NAME,
            cities=(
                utils.SholatCity(
                    id=config.SHOLAT_FALLBACK_CITY_ID,
                    name=config.SHOLAT_FALLBACK_CITY_NAME,
                ),
            ),
        ),
    )


def test_build_schedule_embed_formats_fields() -> None:
    embed = Sholat.build_schedule_embed(_schedule(), date(2026, 12, 6))

    assert embed.title == "\U0001f54c Jadwal Sholat Kota Surabaya"
    assert embed.description == "Minggu, 6 Desember 2026"
    assert [(field.name, field.value) for field in embed.fields] == [
        ("\U0001f304 Subuh", "**03:41** WIB"),
        ("\u2600\ufe0f Dzuhur", "**11:24** WIB"),
        ("\U0001f324\ufe0f Ashar", "**14:49** WIB"),
        ("\U0001f307 Maghrib", "**17:39** WIB"),
        ("\U0001f319 Isya", "**18:55** WIB"),
    ]
    assert embed.footer.text == "Sumber: myQuran \u00b7 Kemenag RI"


def test_get_schedule_caches_successful_response(monkeypatch) -> None:
    day = date(2026, 12, 6)
    calls = 0

    async def run():
        nonlocal calls
        cog = Sholat(client=SimpleNamespace())
        try:

            async def fake_fetch_json(url: str):
                nonlocal calls
                calls += 1
                assert url == config.SHOLAT_API_URL.format(
                    city_id=config.SHOLAT_FALLBACK_CITY_ID,
                    period=day.isoformat(),
                )
                return _schedule_payload(day)

            monkeypatch.setattr(cog, "fetch_json", fake_fetch_json)
            return await cog.get_schedule(_city(), day), await cog.get_schedule(
                _city(), day
            )
        finally:
            await cog.cog_unload()

    first, second = asyncio.run(run())
    assert first == second == _schedule()
    assert calls == 1


def test_get_schedule_falls_back_to_stale_cache(monkeypatch) -> None:
    day = date(2026, 12, 6)
    city = _city()

    async def run():
        cog = Sholat(client=SimpleNamespace())
        try:
            cog.cache = utils.KeyedTTLCache(0)
            cog.cache.set((city.id, day.isoformat()), _schedule())

            async def fake_fetch_json(url: str):
                raise asyncio.TimeoutError

            monkeypatch.setattr(cog, "fetch_json", fake_fetch_json)
            return await cog.get_schedule(city, day)
        finally:
            await cog.cog_unload()

    assert asyncio.run(run()) == _schedule()


@pytest.mark.parametrize(
    "failure",
    ["timeout", "client_error", "invalid_payload", "http_500"],
)
def test_get_schedule_raises_unavailable_without_cache(
    monkeypatch,
    failure: str,
) -> None:
    day = date(2026, 12, 6)

    async def run():
        cog = Sholat(client=SimpleNamespace())
        try:

            async def fake_fetch_json(url: str):
                if failure == "timeout":
                    raise asyncio.TimeoutError
                if failure == "client_error":
                    raise aiohttp.ClientError("boom")
                if failure == "http_500":
                    raise aiohttp.ClientResponseError(None, (), status=500)
                return {"status": False}

            monkeypatch.setattr(cog, "fetch_json", fake_fetch_json)
            with pytest.raises(SholatUnavailable):
                await cog.get_schedule(_city(), day)
        finally:
            await cog.cog_unload()

    asyncio.run(run())


def test_get_schedule_reports_rate_limit(monkeypatch) -> None:
    day = date(2026, 12, 6)

    async def run():
        cog = Sholat(client=SimpleNamespace())
        try:

            async def fake_fetch_json(url: str):
                raise aiohttp.ClientResponseError(
                    None,
                    (),
                    status=429,
                    message="rate limited",
                    headers={"Retry-After": "30"},
                )

            monkeypatch.setattr(cog, "fetch_json", fake_fetch_json)
            with pytest.raises(SholatRateLimited) as exc_info:
                await cog.get_schedule(_city(), day)
            return exc_info.value.retry_after
        finally:
            await cog.cog_unload()

    assert asyncio.run(run()) == "30"


def test_sholat_view_rejects_other_user() -> None:
    sent: list[tuple[str, bool]] = []

    class _Response:
        async def send_message(self, message: str, *, ephemeral: bool = False) -> None:
            sent.append((message, ephemeral))

    view = SholatView(cog=Sholat.__new__(Sholat), author_id=42)
    other = SimpleNamespace(user=SimpleNamespace(id=99), response=_Response())
    owner = SimpleNamespace(user=SimpleNamespace(id=42), response=_Response())

    assert asyncio.run(view.interaction_check(other)) is False
    assert asyncio.run(view.interaction_check(owner)) is True
    assert sent == [("Command ini bukan milik Anda. Jalankan `>sholat` sendiri.", True)]
