"""Konfigurasi terpusat untuk TKB-Bot.

Semua nilai yang bisa berubah (prefix, zona waktu, endpoint, cooldown)
dikumpulkan di sini agar tidak tersebar di dalam cog.
"""

from zoneinfo import ZoneInfo

# Command
PREFIX = ">"

# Zona waktu dan jadwal sholat
TIMEZONE = ZoneInfo("Asia/Jakarta")
SHOLAT_CITY_ID = 1638
SHOLAT_CITY_NAME = "Kota Surabaya"

# HTTP
API_TIMEOUT_SECONDS = 10

# Endpoint eksternal
QUOTE_API_URL = "https://zenquotes.io/api/random"
CAT_FACT_API_URL = "https://catfact.ninja/fact"
SHOLAT_API_URL = (
    "https://api.myquran.com/v1/sholat/jadwal/{city_id}/{year}/{month}/{day}"
)

# Cooldown command yang memanggil API eksternal
API_COOLDOWN_RATE = 1
API_COOLDOWN_PER = 10

# Cache response API (detik)
QUOTE_CACHE_TTL_SECONDS = 60
