"""Helper murni TKB-Bot: fungsi tanpa I/O agar mudah diuji."""

import random
import time
from collections.abc import Callable
from datetime import date
from typing import Any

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


def parse_quote_payload(payload: object) -> tuple[str, str]:
    """Validasi payload ZenQuotes dan kembalikan pasangan (quote, author)."""
    if not isinstance(payload, list) or not payload:
        raise ValueError("payload quote harus list tidak kosong")

    item = payload[0]
    if not isinstance(item, dict):
        raise ValueError("elemen pertama payload quote harus object")

    quote = item.get("q")
    author = item.get("a")
    if not isinstance(quote, str) or not quote.strip():
        raise ValueError("field quote tidak valid")
    if not isinstance(author, str) or not author.strip():
        raise ValueError("field author tidak valid")

    return quote.strip(), author.strip()


def parse_cat_fact_payload(payload: object) -> str:
    """Validasi payload catfact.ninja dan kembalikan teks faktanya."""
    if not isinstance(payload, dict):
        raise ValueError("payload fakta kucing harus object")

    fact = payload.get("fact")
    if not isinstance(fact, str) or not fact.strip():
        raise ValueError("field fact tidak valid")

    return fact.strip()


class TTLCache:
    """Cache satu nilai dengan masa berlaku dan opsi fallback stale."""

    def __init__(
        self,
        ttl_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._value: Any | None = None
        self._stored_at = 0.0

    def get(self, *, allow_stale: bool = False) -> Any | None:
        """Kembalikan nilai cache; `allow_stale` mengabaikan masa berlaku."""
        if self._value is None:
            return None
        if allow_stale or (self._clock() - self._stored_at) < self._ttl_seconds:
            return self._value
        return None

    def set(self, value: Any) -> None:
        """Simpan nilai baru dan catat waktunya."""
        self._value = value
        self._stored_at = self._clock()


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
