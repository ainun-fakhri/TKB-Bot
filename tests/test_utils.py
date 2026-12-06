"""Test untuk helper murni di `utils.py` dan nilai konfigurasi penting."""

import random
from datetime import date
from types import SimpleNamespace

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
    assert "Tanggal: 6/12/2026" in text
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
