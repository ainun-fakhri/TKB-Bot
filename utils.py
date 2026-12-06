"""Helper murni TKB-Bot: fungsi tanpa I/O agar mudah diuji."""

import random
from datetime import date

MIN_GALLERY_ID = 100_000
MAX_GALLERY_ID = 599_999


def random_gallery_id(rng: random.Random | None = None) -> str:
    """Kembalikan ID galeri 6 digit acak pada rentang yang valid."""
    generator = rng or random
    return str(generator.randint(MIN_GALLERY_ID, MAX_GALLERY_ID))


def is_nsfw_channel(channel: object) -> bool:
    """True bila channel adalah channel NSFW; aman untuk DM atau channel None.

    discord.py menyediakan `is_nsfw()` sebagai method pada guild channel,
    sedangkan sebagian objek hanya punya atribut `nsfw`.
    """
    is_nsfw = getattr(channel, "is_nsfw", None)
    if callable(is_nsfw):
        return bool(is_nsfw())
    if isinstance(is_nsfw, bool):
        return is_nsfw
    return bool(getattr(channel, "nsfw", False))


def format_sholat_schedule(
    *,
    city: str,
    date: date,
    subuh: str,
    dzuhur: str,
    ashar: str,
    maghrib: str,
    isya: str,
) -> str:
    """Susun teks jadwal sholat yang siap dikirim ke Discord."""
    lines = [
        f"Berikut Jadwal Sholat {city}",
        f"Tanggal: {date.day}/{date.month}/{date.year}",
        f"Subuh: {subuh} WIB",
        f"Dzuhur: {dzuhur} WIB",
        f"Ashar: {ashar} WIB",
        f"Maghrib: {maghrib} WIB",
        f"Isya: {isya} WIB",
    ]
    return "\n".join(lines)
