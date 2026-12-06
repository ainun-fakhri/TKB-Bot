"""Helper murni TKB-Bot: fungsi tanpa I/O agar mudah diuji."""

import random
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, TypeVar

MIN_GALLERY_ID = 100_000
MAX_GALLERY_ID = 599_999

T = TypeVar("T")

CITY_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")

INDONESIAN_DAYS = (
    "Senin",
    "Selasa",
    "Rabu",
    "Kamis",
    "Jumat",
    "Sabtu",
    "Minggu",
)
INDONESIAN_MONTHS = (
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
)


@dataclass(frozen=True)
class SholatCity:
    """Satu kabupaten/kota pada data lokasi jadwal sholat."""

    id: str
    name: str


@dataclass(frozen=True)
class SholatProvince:
    """Provinsi beserta daftar kabupaten/kotanya."""

    name: str
    cities: tuple[SholatCity, ...]


@dataclass(frozen=True)
class SholatSchedule:
    """Jadwal sholat harian hasil validasi response API."""

    city: str
    subuh: str
    dzuhur: str
    ashar: str
    maghrib: str
    isya: str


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


def format_location_name(value: str) -> str:
    """Ubah nama lokasi API menjadi bentuk yang enak dibaca."""
    formatted = value.strip().title()
    if formatted.startswith("Dki "):
        formatted = f"DKI {formatted[4:]}"
    elif formatted.startswith("Di "):
        formatted = f"DI {formatted[3:]}"
    return formatted


def parse_sholat_locations_payload(payload: object) -> tuple[SholatProvince, ...]:
    """Validasi data lokasi sholat dan kembalikan provinsi beserta kotanya."""
    if not isinstance(payload, dict):
        raise ValueError("payload lokasi sholat harus object")

    provinces_payload = payload.get("provinces")
    if not isinstance(provinces_payload, list) or not provinces_payload:
        raise ValueError("field provinces harus list tidak kosong")

    provinces: list[SholatProvince] = []
    seen_provinces: set[str] = set()
    seen_city_ids: set[str] = set()

    for province_item in provinces_payload:
        if not isinstance(province_item, dict):
            raise ValueError("setiap provinsi harus object")

        province_name = province_item.get("name")
        if not isinstance(province_name, str) or not province_name.strip():
            raise ValueError("field name provinsi tidak valid")
        province_name = province_name.strip()
        if province_name in seen_provinces:
            raise ValueError(f"provinsi duplikat: {province_name}")
        seen_provinces.add(province_name)

        cities_payload = province_item.get("cities")
        if not isinstance(cities_payload, list) or not cities_payload:
            raise ValueError(f"provinsi {province_name} tidak memiliki kota")

        cities: list[SholatCity] = []
        for city_item in cities_payload:
            if not isinstance(city_item, dict):
                raise ValueError("setiap kota harus object")

            city_id = city_item.get("id")
            if not isinstance(city_id, str) or not CITY_ID_PATTERN.fullmatch(city_id):
                raise ValueError(f"id kota tidak valid: {city_id!r}")
            if city_id in seen_city_ids:
                raise ValueError(f"id kota duplikat: {city_id}")
            seen_city_ids.add(city_id)

            city_name = city_item.get("name")
            if not isinstance(city_name, str) or not city_name.strip():
                raise ValueError(f"nama kota tidak valid untuk id {city_id}")

            cities.append(SholatCity(id=city_id, name=city_name.strip()))

        provinces.append(
            SholatProvince(name=province_name, cities=tuple(cities)),
        )

    return tuple(provinces)


def parse_sholat_payload(payload: object, expected_date: date) -> SholatSchedule:
    """Validasi response jadwal myQuran v3 untuk satu tanggal."""
    if not isinstance(payload, dict):
        raise ValueError("payload jadwal sholat harus object")
    if payload.get("status") is not True:
        raise ValueError("status response jadwal sholat tidak sukses")

    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError("field data jadwal sholat tidak valid")

    city = data.get("kabko")
    if not isinstance(city, str) or not city.strip():
        raise ValueError("field kabko tidak valid")

    jadwal = data.get("jadwal")
    if not isinstance(jadwal, dict):
        raise ValueError("field jadwal tidak valid")

    date_key = expected_date.isoformat()
    entry = jadwal.get(date_key)
    if not isinstance(entry, dict):
        raise ValueError(f"jadwal tanggal {date_key} tidak ditemukan")

    times: dict[str, str] = {}
    for field in ("subuh", "dzuhur", "ashar", "maghrib", "isya"):
        value = entry.get(field)
        if not isinstance(value, str) or not TIME_PATTERN.fullmatch(value.strip()):
            raise ValueError(f"field {field} tidak valid")
        times[field] = value.strip()

    return SholatSchedule(city=city.strip(), **times)


def paginate(
    items: Sequence[T],
    page: int,
    page_size: int,
) -> tuple[tuple[T, ...], int, int]:
    """Potong `items` per halaman dan kembalikan item, total halaman, halaman."""
    if page_size < 1:
        raise ValueError("page_size harus lebih dari 0")

    total_pages = max(1, (len(items) + page_size - 1) // page_size)
    current_page = max(0, min(page, total_pages - 1))
    start = current_page * page_size
    return tuple(items[start : start + page_size]), total_pages, current_page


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


class KeyedTTLCache:
    """Cache banyak nilai berdasarkan key, dengan masa berlaku dan batas isi."""

    def __init__(
        self,
        ttl_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        max_entries: int = 1024,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries harus lebih dari 0")
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._max_entries = max_entries
        self._values: dict[object, tuple[Any, float]] = {}

    def get(self, key: object, *, allow_stale: bool = False) -> Any | None:
        """Kembalikan nilai untuk `key`; `allow_stale` mengabaikan TTL."""
        entry = self._values.get(key)
        if entry is None:
            return None
        value, stored_at = entry
        if allow_stale or (self._clock() - stored_at) < self._ttl_seconds:
            return value
        return None

    def set(self, key: object, value: Any) -> None:
        """Simpan nilai baru untuk `key` dan buang entri lama bila perlu."""
        if len(self._values) >= self._max_entries:
            self._evict()
        self._values[key] = (value, self._clock())

    def _evict(self) -> None:
        now = self._clock()
        expired = [
            key
            for key, (_, stored_at) in self._values.items()
            if now - stored_at >= self._ttl_seconds
        ]
        for key in expired:
            del self._values[key]

        if len(self._values) >= self._max_entries:
            oldest = min(
                self._values,
                key=lambda key: self._values[key][1],
            )
            del self._values[oldest]


def format_sholat_date(value: date) -> str:
    """Format tanggal jadwal sholat dalam bahasa Indonesia."""
    return (
        f"{INDONESIAN_DAYS[value.weekday()]}, "
        f"{value.day} {INDONESIAN_MONTHS[value.month - 1]} {value.year}"
    )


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
        f"Tanggal: {format_sholat_date(date)}",
        f"Subuh: {subuh} WIB",
        f"Dzuhur: {dzuhur} WIB",
        f"Ashar: {ashar} WIB",
        f"Maghrib: {maghrib} WIB",
        f"Isya: {isya} WIB",
    ]
    return "\n".join(lines)
