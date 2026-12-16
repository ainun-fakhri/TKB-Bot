"""Konfigurasi terpusat untuk TKB-Bot.

Semua nilai yang bisa berubah (prefix, zona waktu, endpoint, cooldown)
dikumpulkan di sini agar tidak tersebar di dalam cog.
"""

from pathlib import Path
from zoneinfo import ZoneInfo

# Command
PREFIX = ">"

BASE_DIR = Path(__file__).resolve().parent

# Zona waktu dan jadwal sholat
TIMEZONE = ZoneInfo("Asia/Jakarta")
SHOLAT_API_URL = "https://api.myquran.com/v3/sholat/jadwal/{city_id}/{period}"
SHOLAT_LOCATIONS_PATH = BASE_DIR / "data" / "sholat_locations.json"
SHOLAT_FALLBACK_CITY_ID = "4734ba6f3de83d861c3176a6273cac6d"
SHOLAT_FALLBACK_CITY_NAME = "KOTA SURABAYA"
SHOLAT_FALLBACK_PROVINCE_NAME = "JAWA TIMUR"

# HTTP
API_TIMEOUT_SECONDS = 10

# Endpoint eksternal
QUOTE_API_URL = "https://zenquotes.io/api/random"
CAT_FACT_API_URL = "https://catfact.ninja/fact"

# Cooldown command yang memanggil API eksternal
API_COOLDOWN_RATE = 1
API_COOLDOWN_PER = 10

# Cache response API (detik)
QUOTE_CACHE_TTL_SECONDS = 60
SHOLAT_CACHE_TTL_SECONDS = 3600

# Tampilan dropdown jadwal sholat
SHOLAT_PAGE_SIZE = 25
SHOLAT_VIEW_TIMEOUT_SECONDS = 300

# Tampilan command help
HELP_VIEW_TIMEOUT_SECONDS = 180
HELP_PAGE_SIZE = 5
HELP_CATEGORY_ORDER = ("Umum", "Hiburan", "Akademik", "Jadwal Sholat", "NSFW", "Musik")
HELP_CATEGORY_NAMES = {
    "Help": "Umum",
    "Fun": "Hiburan",
    "Productive": "Akademik",
    "Sholat": "Jadwal Sholat",
    "Nsfw": "NSFW",
    "Music": "Musik",
}

# Konfigurasi musik
MUSIC_MAX_QUEUE = 100
MUSIC_MAX_TRACK_SECONDS = 900
MUSIC_IDLE_DISCONNECT_SECONDS = 300
MUSIC_EMPTY_CHANNEL_DISCONNECT_SECONDS = 180
MUSIC_EXTRACT_TIMEOUT_SECONDS = 60
MUSIC_DEFAULT_VOLUME = 100
MUSIC_PREFETCH_COUNT = 3
MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS = 20
MUSIC_SKIP_VOTE_TIMEOUT_SECONDS = 120
MUSIC_AUTOPLAY_BATCH = 2
MUSIC_AUTOPLAY_MIX_LIMIT = 25
MUSIC_AUTOPLAY_HISTORY_LIMIT = 200

# Voice: timeout, adopsi koneksi yang sedang berjalan, dan pemulihan otomatis
MUSIC_VOICE_CONNECT_TIMEOUT_SECONDS = 60
MUSIC_VOICE_ATTACH_TIMEOUT_SECONDS = 30
MUSIC_VOICE_RECOVERY_GRACE_SECONDS = 35
MUSIC_VOICE_RECOVERY_POLL_SECONDS = 1.0
MUSIC_VOICE_RECONNECT_ATTEMPTS = 3
MUSIC_VOICE_RECONNECT_BACKOFF_SECONDS = 2

# Spotify (opsional; fallback metadata tanpa credential memakai oEmbed)
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_TRACK_API_URL = "https://api.spotify.com/v1/tracks/{track_id}"
SPOTIFY_OEMBED_URL = "https://open.spotify.com/oembed"
SPOTIFY_TRACK_PAGE_URL = "https://open.spotify.com/track/{track_id}"
SPOTIFY_TOKEN_TTL_MARGIN_SECONDS = 60
