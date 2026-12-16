"""Test untuk helper murni di `utils.py` dan nilai konfigurasi penting."""

import copy
import json
import random
from datetime import date
from types import SimpleNamespace

import pytest

import config
import utils


def test_random_gallery_id_is_six_digits_within_range() -> None:
    rng = random.Random(0)
    for _ in range(1_000):
        gallery_id = utils.random_gallery_id(rng=rng)
        assert len(gallery_id) == 6
        assert gallery_id[0] != "0"
        assert utils.MIN_GALLERY_ID <= int(gallery_id) <= utils.MAX_GALLERY_ID


def test_random_gallery_id_is_reproducible_with_seeded_rng() -> None:
    assert utils.random_gallery_id(rng=random.Random(42)) == utils.random_gallery_id(
        rng=random.Random(42)
    )


def test_format_sholat_schedule_contains_all_fields() -> None:
    text = utils.format_sholat_schedule(
        city="Kota Surabaya",
        date=date(2026, 12, 6),
        subuh="04:00",
        dzuhur="11:30",
        ashar="14:55",
        maghrib="17:41",
        isya="18:55",
    )

    assert text.startswith("Berikut Jadwal Sholat Kota Surabaya")
    assert "Tanggal: Minggu, 6 Desember 2026" in text
    assert "Subuh: 04:00 WIB" in text
    assert "Dzuhur: 11:30 WIB" in text
    assert "Ashar: 14:55 WIB" in text
    assert "Maghrib: 17:41 WIB" in text
    assert "Isya: 18:55 WIB" in text


def test_config_timezone_is_jakarta() -> None:
    assert config.TIMEZONE.key == "Asia/Jakarta"
    assert config.PREFIX == ">"


def test_is_nsfw_channel_with_bool_attribute() -> None:
    assert utils.is_nsfw_channel(SimpleNamespace(is_nsfw=True)) is True
    assert utils.is_nsfw_channel(SimpleNamespace(is_nsfw=False)) is False


def test_is_nsfw_channel_calls_method_when_available() -> None:
    assert utils.is_nsfw_channel(SimpleNamespace(is_nsfw=lambda: True)) is True
    assert utils.is_nsfw_channel(SimpleNamespace(is_nsfw=lambda: False)) is False


def test_is_nsfw_channel_falls_back_to_nsfw_attribute() -> None:
    assert utils.is_nsfw_channel(SimpleNamespace(nsfw=True)) is True
    assert utils.is_nsfw_channel(SimpleNamespace(nsfw=False)) is False


def test_is_nsfw_channel_false_for_missing_attribute() -> None:
    assert utils.is_nsfw_channel(object()) is False
    assert utils.is_nsfw_channel(None) is False


def test_parse_quote_payload_valid() -> None:
    payload = [{"q": " Stay hungry ", "a": " Someone ", "h": "ignored"}]

    assert utils.parse_quote_payload(payload) == ("Stay hungry", "Someone")


def test_parse_quote_payload_invalid() -> None:
    invalid_payloads = [
        None,
        {},
        [],
        ["bukan object"],
        [None],
        [{"a": "author"}],
        [{"q": "quote"}],
        [{"q": "", "a": "author"}],
        [{"q": "quote", "a": "   "}],
        [{"q": 1, "a": "author"}],
        [{"q": "quote", "a": None}],
    ]

    for payload in invalid_payloads:
        with pytest.raises(ValueError):
            utils.parse_quote_payload(payload)


def test_parse_cat_fact_payload_valid() -> None:
    assert utils.parse_cat_fact_payload({"fact": " Kucing tidur ", "length": 13}) == (
        "Kucing tidur"
    )


def test_parse_cat_fact_payload_invalid() -> None:
    invalid_payloads = [None, [], {}, {"fact": ""}, {"fact": "   "}, {"fact": 42}]

    for payload in invalid_payloads:
        with pytest.raises(ValueError):
            utils.parse_cat_fact_payload(payload)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_ttl_cache_hit_expiry_and_stale() -> None:
    clock = FakeClock()
    cache = utils.TTLCache(60, clock=clock)

    assert cache.get() is None
    assert cache.get(allow_stale=True) is None

    cache.set("quote")
    assert cache.get() == "quote"

    clock.now = 59
    assert cache.get() == "quote"

    clock.now = 60
    assert cache.get() is None
    assert cache.get(allow_stale=True) == "quote"

    cache.set("quote baru")
    assert cache.get() == "quote baru"


def test_ttl_cache_zero_ttl_is_immediately_stale() -> None:
    cache = utils.TTLCache(0)
    cache.set("value")

    assert cache.get() is None
    assert cache.get(allow_stale=True) == "value"


def test_config_quote_cache_ttl_is_positive() -> None:
    assert config.QUOTE_CACHE_TTL_SECONDS > 0


def test_format_location_name() -> None:
    assert utils.format_location_name("KAB. ACEH BARAT") == "Kab. Aceh Barat"
    assert utils.format_location_name("KOTA BANDA ACEH") == "Kota Banda Aceh"
    assert utils.format_location_name("DKI JAKARTA") == "DKI Jakarta"
    assert utils.format_location_name("DI YOGYAKARTA") == "DI Yogyakarta"


def test_format_sholat_date() -> None:
    assert (
        utils.format_sholat_date(date(2026, 12, 6))
        == "Minggu, 6 Desember 2026"
    )


def _locations_payload() -> dict:
    return {
        "provinces": [
            {
                "name": "JAWA TIMUR",
                "cities": [
                    {"id": "a" * 32, "name": "KOTA SURABAYA"},
                    {"id": "b" * 32, "name": "KAB. MALANG"},
                ],
            },
            {
                "name": "BALI",
                "cities": [{"id": "c" * 32, "name": "KOTA DENPASAR"}],
            },
        ]
    }


def test_parse_sholat_locations_payload_valid() -> None:
    provinces = utils.parse_sholat_locations_payload(_locations_payload())

    assert len(provinces) == 2
    assert provinces[0].name == "JAWA TIMUR"
    assert provinces[0].cities[0] == utils.SholatCity(
        id="a" * 32,
        name="KOTA SURABAYA",
    )


@pytest.mark.parametrize(
    "mutator",
    [
        lambda payload: payload.clear(),
        lambda payload: payload.update(provinces=[]),
        lambda payload: payload["provinces"].append({}),
        lambda payload: payload["provinces"][0].update(name=" "),
        lambda payload: payload["provinces"][0].update(cities=[]),
        lambda payload: payload["provinces"][0]["cities"][0].update(id="xyz"),
        lambda payload: payload["provinces"][0]["cities"][0].update(name=""),
        lambda payload: payload["provinces"].append(
            copy.deepcopy(payload["provinces"][0])
        ),
        lambda payload: payload["provinces"][0]["cities"][1].update(
            id=payload["provinces"][0]["cities"][0]["id"]
        ),
    ],
)
def test_parse_sholat_locations_payload_invalid(mutator) -> None:
    payload = _locations_payload()
    mutator(payload)

    with pytest.raises(ValueError):
        utils.parse_sholat_locations_payload(payload)


def test_sholat_locations_file_is_complete() -> None:
    payload = json.loads(
        config.SHOLAT_LOCATIONS_PATH.read_text(encoding="utf-8")
    )
    provinces = utils.parse_sholat_locations_payload(payload)

    assert len(provinces) == 38
    assert sum(len(province.cities) for province in provinces) == 517

    city_ids = [
        city.id for province in provinces for city in province.cities
    ]
    assert len(city_ids) == len(set(city_ids)) == 517

    jawa_timur = next(
        province for province in provinces if province.name == "JAWA TIMUR"
    )
    assert any(
        city.name == "KOTA SURABAYA" and city.id == config.SHOLAT_FALLBACK_CITY_ID
        for city in jawa_timur.cities
    )


def _schedule_payload() -> dict:
    return {
        "status": True,
        "message": "success",
        "data": {
            "id": "a" * 32,
            "kabko": "KOTA SURABAYA",
            "prov": "JAWA TIMUR",
            "jadwal": {
                "2026-12-06": {
                    "tanggal": "Minggu, 06/12/2026",
                    "imsak": "03:31",
                    "subuh": "03:41",
                    "terbit": "05:01",
                    "dhuha": "05:30",
                    "dzuhur": "11:24",
                    "ashar": "14:49",
                    "maghrib": "17:39",
                    "isya": "18:55",
                }
            },
        },
    }


def test_parse_sholat_payload_valid() -> None:
    schedule = utils.parse_sholat_payload(
        _schedule_payload(),
        expected_date=date(2026, 12, 6),
    )

    assert schedule == utils.SholatSchedule(
        city="KOTA SURABAYA",
        subuh="03:41",
        dzuhur="11:24",
        ashar="14:49",
        maghrib="17:39",
        isya="18:55",
    )


@pytest.mark.parametrize(
    "mutator",
    [
        lambda payload: payload.update(status=False),
        lambda payload: payload.update(data=[]),
        lambda payload: payload["data"].update(kabko=""),
        lambda payload: payload["data"].update(jadwal=[]),
        lambda payload: payload["data"]["jadwal"].clear(),
        lambda payload: payload["data"]["jadwal"]["2026-12-06"].update(
            subuh="",
        ),
        lambda payload: payload["data"]["jadwal"]["2026-12-06"].update(
            dzuhur="24:00",
        ),
        lambda payload: payload["data"]["jadwal"]["2026-12-06"].update(
            ashar="4:49",
        ),
        lambda payload: payload["data"]["jadwal"]["2026-12-06"].update(
            maghrib=1739,
        ),
        lambda payload: payload["data"]["jadwal"].update(
            {"2026-12-06": "bukan object"}
        ),
    ],
)
def test_parse_sholat_payload_invalid(mutator) -> None:
    payload = _schedule_payload()
    mutator(payload)

    with pytest.raises(ValueError):
        utils.parse_sholat_payload(payload, expected_date=date(2026, 12, 6))


def test_parse_sholat_payload_rejects_other_date() -> None:
    with pytest.raises(ValueError):
        utils.parse_sholat_payload(
            _schedule_payload(),
            expected_date=date(2026, 12, 7),
        )


def test_paginate_splits_and_clamps_page() -> None:
    items = tuple(range(60))

    first, total_pages, page = utils.paginate(items, 0, 25)
    assert first == tuple(range(25))
    assert total_pages == 3
    assert page == 0

    middle, total_pages, page = utils.paginate(items, 1, 25)
    assert middle == tuple(range(25, 50))
    assert total_pages == 3
    assert page == 1

    last, total_pages, page = utils.paginate(items, 99, 25)
    assert last == tuple(range(50, 60))
    assert total_pages == 3
    assert page == 2

    empty, total_pages, page = utils.paginate((), 5, 25)
    assert empty == ()
    assert total_pages == 1
    assert page == 0

    with pytest.raises(ValueError):
        utils.paginate(items, 0, 0)


def test_keyed_ttl_cache_hit_expiry_and_stale() -> None:
    clock = FakeClock()
    cache = utils.KeyedTTLCache(60, clock=clock)

    assert cache.get("a") is None
    cache.set("a", "jadwal")
    assert cache.get("a") == "jadwal"

    clock.now = 59
    assert cache.get("a") == "jadwal"

    clock.now = 60
    assert cache.get("a") is None
    assert cache.get("a", allow_stale=True) == "jadwal"


def test_keyed_ttl_cache_evicts_when_full() -> None:
    clock = FakeClock()
    cache = utils.KeyedTTLCache(60, clock=clock, max_entries=2)

    cache.set("a", 1)
    clock.now = 1
    cache.set("b", 2)
    clock.now = 2
    cache.set("c", 3)

    assert cache.get("a") is None
    assert cache.get("a", allow_stale=True) is None
    assert cache.get("b") == 2
    assert cache.get("c") == 3


def test_format_duration_formats_minutes_and_hours() -> None:
    assert utils.format_duration(0) == "0:00"
    assert utils.format_duration(45) == "0:45"
    assert utils.format_duration(225) == "3:45"
    assert utils.format_duration(5025) == "1:23:45"

    with pytest.raises(ValueError):
        utils.format_duration(-1)


def test_clamp_bounds() -> None:
    assert utils.clamp(-5, 0, 100) == 0
    assert utils.clamp(50, 0, 100) == 50
    assert utils.clamp(150, 0, 100) == 100


def test_config_sholat_uses_v3() -> None:
    assert "/v3/" in config.SHOLAT_API_URL
    assert "{city_id}" in config.SHOLAT_API_URL
    assert "{period}" in config.SHOLAT_API_URL
    assert config.SHOLAT_PAGE_SIZE == 25
    assert config.SHOLAT_LOCATIONS_PATH.is_file()


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://www.youtube.com/watch?v=hhn-nGSuenM", "hhn-nGSuenM"),
        ("youtube.com/watch?app=desktop&v=hhn-nGSuenM&list=RDhhn-nGSuenM", "hhn-nGSuenM"),
        ("https://youtu.be/hhn-nGSuenM?si=abc", "hhn-nGSuenM"),
        ("https://youtube.com/shorts/hhn-nGSuenM", "hhn-nGSuenM"),
        ("https://music.youtube.com/watch?v=hhn-nGSuenM", "hhn-nGSuenM"),
        ("https://www.youtube.com/live/hhn-nGSuenM", "hhn-nGSuenM"),
        ("https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC", ""),
        ("https://soundcloud.com/artist/song", ""),
        ("Semua Tentang Kita", ""),
        ("", ""),
    ],
)
def test_youtube_video_id(url: str, expected: str) -> None:
    assert utils.youtube_video_id(url) == expected
