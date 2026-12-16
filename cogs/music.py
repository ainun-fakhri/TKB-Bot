"""Command musik: putar lagu dari YouTube, SoundCloud, Spotify dengan fallback."""

from __future__ import annotations

import asyncio
import io
import logging
import os
import random
import shlex
import shutil
import time
from dataclasses import dataclass, field
from typing import Any, Collection, Optional

import aiohttp
import discord
from discord.ext import commands
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

import config
import utils
from cogs._music_queue_view import MusicQueueView
from cogs._skip_vote_view import SkipVoteView

log = logging.getLogger("tkb-bot.music")

YDL_BASE_OPTIONS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
    "socket_timeout": config.MUSIC_EXTRACT_TIMEOUT_SECONDS,
}

EMBED_COLOUR = discord.Color.from_rgb(0, 230, 64)


@dataclass
class Track:
    """Satu lagu dalam antrean.

    `url` kosong berarti stream belum di-resolve; `query` menyimpan cara
    mendapatkannya saat giliran diputar.
    """

    title: str
    url: str = ""
    duration_seconds: int = 0
    webpage_url: str = ""
    uploader: str = "Unknown"
    thumbnail: str = ""
    http_headers: dict[str, str] = field(default_factory=dict)
    query: Optional[utils.MusicQuery] = None
    resolve_failed: bool = False
    requester_id: int = 0
    source: str = "user"

    @property
    def duration_text(self) -> str:
        return utils.format_duration(self.duration_seconds)

    @property
    def display_url(self) -> str:
        """URL halaman lagu untuk ditampilkan; fallback ke URL stream."""
        return self.webpage_url or self.url

    @property
    def is_resolved(self) -> bool:
        """True bila stream URL sudah tersedia untuk pemutaran."""
        return bool(self.url)


@dataclass
class MusicPlayer:
    """State musik per guild."""

    guild_id: int
    cog: Music
    queue: list[Track] = field(default_factory=list)
    current: Optional[Track] = None
    voice_client: Optional[discord.VoiceClient] = None
    is_playing: bool = False
    is_paused: bool = False
    volume: int = config.MUSIC_DEFAULT_VOLUME
    idle_task: Optional[asyncio.Task] = None
    empty_task: Optional[asyncio.Task] = None
    reconnect_task: Optional[asyncio.Task] = None
    playback_token: int = 0
    manual_disconnect: bool = False
    last_text_channel: Optional[discord.abc.Messageable] = None
    connect_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    playback_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    prefetch_task: Optional[asyncio.Task] = field(default=None, repr=False)
    resolve_tasks: dict[int, asyncio.Task] = field(
        default_factory=dict, repr=False
    )
    preparing: Optional[Track] = None
    drop_prepared_track: bool = False
    skip_vote: Optional[SkipVoteView] = None
    autoplay: bool = False
    last_played: Optional[Track] = None
    played_ids: list[str] = field(default_factory=list)

    def _ensure_queue_space(self) -> None:
        """Lempar `ValueError` bila antrean sudah penuh."""
        if len(self.queue) >= config.MUSIC_MAX_QUEUE:
            raise ValueError(
                f"Antrean penuh ({config.MUSIC_MAX_QUEUE} track). "
                "Tunggu track selesai atau gunakan `>skip`."
            )

    def add_to_queue(self, track: Track) -> int:
        """Tambah track ke ujung antrean, kembalikan posisi."""
        self._ensure_queue_space()
        self.queue.append(track)
        return len(self.queue)

    def insert_request(self, track: Track) -> int:
        """Sisipkan permintaan pengguna sebelum track autoplay pertama."""
        self._ensure_queue_space()
        index = 0
        for position, queued in enumerate(self.queue):
            if queued.source != "autoplay":
                index = position + 1
        self.queue.insert(index, track)
        return index + 1

    def shuffle_queue(self) -> int:
        """Acak antrean lagu yang belum diputar; kembalikan jumlah lagu."""
        if len(self.queue) < 2:
            return 0
        random.shuffle(self.queue)
        return len(self.queue)

    def remember_played(self, video_id: str) -> None:
        """Catat ID video yang sudah diputar, batasi riwayat secara FIFO."""
        if not video_id:
            return
        self.played_ids.append(video_id)
        limit = config.MUSIC_AUTOPLAY_HISTORY_LIMIT
        if len(self.played_ids) > limit:
            del self.played_ids[: len(self.played_ids) - limit]

    def reset_autoplay(self) -> None:
        """Matikan autoplay dan bersihkan seed serta riwayat sesi."""
        self.autoplay = False
        self.last_played = None
        self.played_ids.clear()

    def next_playback_token(self) -> int:
        """Tandai playback baru dan batalkan callback playback lama."""
        self.playback_token += 1
        return self.playback_token

    def cancel_prefetch(self) -> None:
        """Batalkan penjadwal prefetch tanpa membatalkan resolve berjalan."""
        if self.prefetch_task and not self.prefetch_task.done():
            self.prefetch_task.cancel()
        self.prefetch_task = None

    async def disconnect(self) -> None:
        """Putuskan voice dan bersihkan state.

        `manual_disconnect` membuat listener `on_voice_state_update` tidak
        menganggap ini sebagai koneksi terputus tak terduga.
        """
        vote = self.skip_vote
        self.skip_vote = None
        if vote:
            await vote.close("Vote berakhir karena bot keluar dari voice.")

        self.manual_disconnect = True
        self.drop_prepared_track = self.preparing is not None
        self.next_playback_token()
        self.cancel_prefetch()
        self.cancel_idle_disconnect()
        self.cancel_empty_disconnect()
        self.cancel_reconnect()
        voice = self.voice_client
        if voice and voice.is_connected():
            try:
                await voice.disconnect()
            except Exception:
                log.exception("Gagal memutus voice di guild %d", self.guild_id)
        self.voice_client = None
        self.current = None
        self.is_playing = False
        self.is_paused = False
        self.queue.clear()
        self.reset_autoplay()

    def refresh_state(self) -> None:
        """Sinkronkan flag player dengan kondisi voice client sebenarnya."""
        voice = self.voice_client
        if voice is not None and not voice.is_connected():
            self.voice_client = None
            voice = None

        if voice is None:
            self.is_playing = False
            self.is_paused = False
            self.current = None
            return

        self.is_playing = voice.is_playing() or voice.is_paused()
        self.is_paused = voice.is_paused()

    def handle_disconnect(self) -> Optional[Track]:
        """Bersihkan state setelah voice benar-benar putus.

        Track yang terhenti dikembalikan ke depan antrean agar bisa dilanjutkan.
        Kembalikan track yang terhenti, atau `None`.
        """
        self.cancel_idle_disconnect()
        self.cancel_empty_disconnect()
        self.cancel_reconnect()
        self.cancel_prefetch()
        self.skip_vote = None
        self.next_playback_token()
        interrupted = None if self.preparing is not None else self.current
        self.voice_client = None
        self.current = None
        self.is_playing = False
        self.is_paused = False
        if interrupted is not None and len(self.queue) < config.MUSIC_MAX_QUEUE:
            self.queue.insert(0, interrupted)
        return interrupted

    def cancel_reconnect(self) -> None:
        """Batalkan proses pemulihan voice yang sedang berjalan."""
        if self.reconnect_task and not self.reconnect_task.done():
            self.reconnect_task.cancel()
        self.reconnect_task = None

    def cancel_idle_disconnect(self) -> None:
        """Batalkan jadwal idle disconnect yang sedang berjalan."""
        if self.idle_task and not self.idle_task.done():
            self.idle_task.cancel()
        self.idle_task = None

    def cancel_empty_disconnect(self) -> None:
        """Batalkan jadwal disconnect karena channel hanya berisi bot."""
        if self.empty_task and not self.empty_task.done():
            self.empty_task.cancel()
        self.empty_task = None

    def schedule_idle_disconnect(self) -> None:
        """Jadwalkan disconnect otomatis jika tidak ada yang bermain."""
        self.cancel_idle_disconnect()
        self.idle_task = asyncio.create_task(
            self._idle_disconnect_countdown()
        )

    def schedule_idle_disconnect_if_idle(self) -> None:
        """Jadwalkan idle disconnect bila terhubung tanpa lagu/antrean."""
        if (
            self.voice_client is not None
            and self.voice_client.is_connected()
            and not self.is_playing
            and not self.is_paused
            and self.current is None
            and not self.queue
        ):
            self.schedule_idle_disconnect()

    def schedule_empty_disconnect(self, channel_id: int) -> None:
        """Jadwalkan disconnect bila tidak ada human di voice channel bot."""
        self.cancel_empty_disconnect()
        self.empty_task = asyncio.create_task(
            self._empty_disconnect_countdown(channel_id)
        )

    async def _idle_disconnect_countdown(self) -> None:
        try:
            await asyncio.sleep(config.MUSIC_IDLE_DISCONNECT_SECONDS)
            if (
                self.voice_client
                and self.voice_client.is_connected()
                and not self.is_playing
            ):
                log.info(
                    "Idle disconnect guild %d setelah %d detik",
                    self.guild_id,
                    config.MUSIC_IDLE_DISCONNECT_SECONDS,
                )
                self.idle_task = None
                await self.disconnect()
        except asyncio.CancelledError:
            pass

    async def _empty_disconnect_countdown(self, channel_id: int) -> None:
        try:
            await asyncio.sleep(config.MUSIC_EMPTY_CHANNEL_DISCONNECT_SECONDS)
            voice = self.voice_client
            if voice is None or not voice.is_connected():
                return
            channel = voice.channel
            if channel is None or channel.id != channel_id:
                return
            if Music._has_human_members(channel):
                return
            log.info(
                "Disconnect guild %d: voice channel '%s' hanya berisi bot",
                self.guild_id,
                getattr(channel, "name", channel_id),
            )
            self.empty_task = None
            await self.disconnect()
        except asyncio.CancelledError:
            pass


def first_entry(info: object) -> dict[str, Any] | None:
    """Ambil entri pertama dari hasil yt-dlp (video tunggal atau hasil search)."""
    if not isinstance(info, dict):
        return None

    entries = info.get("entries")
    if isinstance(entries, list):
        if not entries or not isinstance(entries[0], dict):
            return None
        return entries[0]

    return info


def track_from_entry(entry: dict[str, Any], source: str) -> Optional[Track]:
    """Bangun `Track` dari satu entri hasil yt-dlp.

    `url` menyimpan URL stream langsung untuk pemutaran, sedangkan
    `webpage_url` menyimpan halaman lagu yang bisa dibuka pengguna.
    """
    stream_url = entry.get("url")
    if not isinstance(stream_url, str) or not stream_url:
        return None

    webpage_url = ""
    for key in ("webpage_url", "original_url"):
        value = entry.get(key)
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            webpage_url = value
            break

    try:
        duration = int(entry.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0

    raw_headers = entry.get("http_headers")
    http_headers = (
        {
            str(key): str(value)
            for key, value in raw_headers.items()
            if isinstance(key, str) and isinstance(value, str)
        }
        if isinstance(raw_headers, dict)
        else {}
    )

    return Track(
        title=str(entry.get("title") or "Unknown"),
        url=stream_url,
        duration_seconds=duration,
        webpage_url=webpage_url,
        uploader=str(entry.get("uploader") or source),
        thumbnail=str(entry.get("thumbnail") or ""),
        http_headers=http_headers,
    )


def _entry_thumbnail(entry: dict[str, Any]) -> str:
    """Ambil thumbnail dari entri yt-dlp, termasuk daftar `thumbnails`."""
    thumbnail = entry.get("thumbnail")
    if isinstance(thumbnail, str) and thumbnail:
        return thumbnail

    thumbnails = entry.get("thumbnails")
    if isinstance(thumbnails, list):
        for item in reversed(thumbnails):
            if isinstance(item, dict):
                url = item.get("url")
                if isinstance(url, str) and url:
                    return url
    return ""


def track_from_flat_entry(
    entry: dict[str, Any],
    source: str,
) -> Optional[Track]:
    """Bangun `Track` belum resolved dari entri flat playlist yt-dlp."""
    if not isinstance(entry, dict):
        return None

    webpage_url = ""
    for key in ("webpage_url", "original_url"):
        value = entry.get(key)
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            webpage_url = value
            break

    if not webpage_url:
        video_id = entry.get("id")
        if isinstance(video_id, str) and video_id:
            webpage_url = f"https://www.youtube.com/watch?v={video_id}"

    if not webpage_url:
        raw_url = entry.get("url")
        if isinstance(raw_url, str) and raw_url.startswith(
            ("http://", "https://")
        ):
            webpage_url = raw_url

    if not webpage_url:
        return None

    try:
        duration = int(entry.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0

    return Track(
        title=str(entry.get("title") or "Unknown"),
        duration_seconds=duration,
        webpage_url=webpage_url,
        uploader=str(entry.get("uploader") or source),
        thumbnail=_entry_thumbnail(entry),
        query=utils.MusicQuery(kind="youtube", value=webpage_url),
    )


def autoplay_candidates(
    entries: object,
    seed_id: str,
    played_ids: Collection[str],
    limit: int,
    max_seconds: int,
) -> list[Track]:
    """Saring entri flat YouTube Mix menjadi track autoplay yang layak."""
    if limit <= 0 or not isinstance(entries, list):
        return []

    tracks: list[Track] = []
    seen: set[str] = set()
    for entry in entries:
        if len(tracks) >= limit:
            break
        if not isinstance(entry, dict):
            continue
        video_id = entry.get("id")
        if not isinstance(video_id, str) or not video_id:
            continue
        if video_id == seed_id or video_id in played_ids or video_id in seen:
            continue
        if entry.get("live_status") in ("is_live", "is_upcoming"):
            continue
        try:
            duration = int(entry.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0
        if not utils.is_track_duration_allowed(duration, max_seconds):
            continue
        track = track_from_flat_entry(entry, "YouTube")
        if track is None:
            continue
        track.source = "autoplay"
        seen.add(video_id)
        tracks.append(track)
    return tracks


def track_from_spotify_metadata(metadata: utils.SpotifyTrackMetadata) -> Track:
    """Bangun `Track` belum resolved dari metadata Spotify."""
    webpage_url = (
        config.SPOTIFY_TRACK_PAGE_URL.format(track_id=metadata.track_id)
        if metadata.track_id
        else ""
    )
    return Track(
        title=metadata.title,
        duration_seconds=metadata.duration_seconds,
        webpage_url=webpage_url,
        uploader=metadata.artist or "Spotify",
        thumbnail=metadata.thumbnail,
        query=utils.MusicQuery(
            kind="search",
            value=metadata.search_query,
        ),
    )


class Music(commands.Cog):
    """Command musik: YouTube, Spotify, dan SoundCloud dengan fallback."""

    def __init__(self, client: commands.Bot) -> None:
        self.client = client
        self.players: dict[int, MusicPlayer] = {}
        self.session: Optional[aiohttp.ClientSession] = None
        self._spotify_token = ""
        self._spotify_token_expires_at = 0.0

    async def cog_load(self) -> None:
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=config.API_TIMEOUT_SECONDS)
        )

    async def cog_unload(self) -> None:
        for player in list(self.players.values()):
            await player.disconnect()
        self.players.clear()
        if self.session:
            await self.session.close()

    def get_player(self, guild: discord.Guild) -> MusicPlayer:
        """Dapatkan atau buat player untuk guild."""
        if guild.id not in self.players:
            self.players[guild.id] = MusicPlayer(
                guild_id=guild.id,
                cog=self,
            )
        return self.players[guild.id]

    @staticmethod
    def ydl_js_runtimes() -> dict[str, dict[str, str]]:
        """Runtime JS untuk yt-dlp: deno (default) dan node bila tersedia."""
        runtimes: dict[str, dict[str, str]] = {"deno": {}}
        node_path = shutil.which("node")
        if node_path:
            runtimes["node"] = {"path": node_path}
        return runtimes

    async def _extract(
        self,
        query: str,
        default_search: str,
        source: str,
    ) -> Optional[Track]:
        """Ekstrak track dari satu sumber memakai yt-dlp."""
        options = {
            **YDL_BASE_OPTIONS,
            "default_search": default_search,
            "js_runtimes": self.ydl_js_runtimes(),
        }
        try:
            with YoutubeDL(options) as ydl:
                info = await asyncio.wait_for(
                    asyncio.to_thread(ydl.extract_info, query, download=False),
                    timeout=config.MUSIC_EXTRACT_TIMEOUT_SECONDS,
                )
        except (DownloadError, asyncio.TimeoutError):
            log.warning("Gagal ekstrak dari %s: %s", source, query)
            return None
        except Exception:
            log.exception("Error tak terduga saat ekstrak dari %s: %s", source, query)
            return None

        entry = first_entry(info)
        if not entry:
            return None

        track = track_from_entry(entry, source)
        if not track:
            log.warning("Hasil %s tidak punya URL stream: %s", source, query)
            return None
        return track

    async def extract_youtube(self, query: str) -> Optional[Track]:
        """Ekstrak track dari YouTube via yt-dlp."""
        return await self._extract(query, "ytsearch", "YouTube")

    async def fetch_youtube_playlist(
        self,
        playlist_id: str,
        limit: int,
    ) -> tuple[list[Track], int]:
        """Ambil daftar lagu playlist YouTube sebagai track lazy.

        Satu request flat saja; stream tiap lagu di-resolve saat giliran.
        Kembalikan track yang siap diantrekan dan jumlah entri yang dilewati.
        """
        if limit <= 0:
            return [], 0

        playlist_url = f"https://www.youtube.com/playlist?list={playlist_id}"
        options_list = {
            **YDL_BASE_OPTIONS,
            "noplaylist": False,
            "ignoreerrors": True,
            "quiet": True,
            "no_warnings": True,
            "extract_flat": "in_playlist",
            "playlistend": limit,
            "js_runtimes": self.ydl_js_runtimes(),
        }

        try:
            with YoutubeDL(options_list) as ydl:
                info = await asyncio.wait_for(
                    asyncio.to_thread(
                        ydl.extract_info,
                        playlist_url,
                        download=False,
                    ),
                    timeout=config.MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS,
                )
        except (DownloadError, asyncio.TimeoutError):
            log.warning(
                "Gagal ambil daftar playlist YouTube: %s", playlist_id
            )
            return [], 0
        except Exception:
            log.exception(
                "Error tak terduga saat ambil daftar playlist YouTube: %s",
                playlist_id,
            )
            return [], 0

        if not isinstance(info, dict):
            return [], 0

        entries = info.get("entries")
        if not isinstance(entries, list):
            return [], 0

        tracks: list[Track] = []
        skipped = 0
        for entry in entries:
            if not isinstance(entry, dict):
                skipped += 1
                continue
            track = track_from_flat_entry(entry, "YouTube")
            if track is None:
                skipped += 1
                continue
            if not utils.is_track_duration_allowed(
                track.duration_seconds,
                config.MUSIC_MAX_TRACK_SECONDS,
            ):
                skipped += 1
                continue
            tracks.append(track)
            if len(tracks) >= limit:
                break

        log.info(
            "Playlist YouTube %s: %d track siap diantrekan, %d dilewati",
            playlist_id,
            len(tracks),
            skipped,
        )
        return tracks, skipped

    async def find_autoplay_seed(self, track: Track) -> str:
        """Cari video ID YouTube sebagai seed rekomendasi autoplay."""
        video_id = utils.youtube_video_id(track.webpage_url)
        if video_id:
            return video_id

        query_text = " ".join(
            part for part in (track.title, track.uploader) if part
        )
        query = f"ytsearch1: {query_text}"
        options = {
            **YDL_BASE_OPTIONS,
            "noplaylist": True,
            "extract_flat": "in_playlist",
            "js_runtimes": self.ydl_js_runtimes(),
        }
        try:
            with YoutubeDL(options) as ydl:
                info = await asyncio.wait_for(
                    asyncio.to_thread(
                        ydl.extract_info,
                        query,
                        download=False,
                    ),
                    timeout=config.MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS,
                )
        except (DownloadError, asyncio.TimeoutError):
            log.warning(
                "Gagal mencari seed autoplay untuk '%s'", track.title
            )
            return ""
        except Exception:
            log.exception(
                "Error tak terduga saat mencari seed autoplay: %s",
                track.title,
            )
            return ""

        entry = first_entry(info)
        if not entry:
            return ""
        entry_id = entry.get("id")
        if isinstance(entry_id, str) and entry_id:
            return entry_id
        return utils.youtube_video_id(str(entry.get("url") or ""))

    async def fetch_autoplay_mix(self, seed_id: str) -> list[dict[str, Any]]:
        """Ambil daftar entri flat YouTube Mix yang berkaitan dengan seed."""
        if not seed_id:
            return []

        mix_url = (
            f"https://www.youtube.com/watch?v={seed_id}&list=RD{seed_id}"
        )
        options = {
            **YDL_BASE_OPTIONS,
            "noplaylist": False,
            "ignoreerrors": True,
            "extract_flat": "in_playlist",
            "playlistend": config.MUSIC_AUTOPLAY_MIX_LIMIT,
            "js_runtimes": self.ydl_js_runtimes(),
        }
        try:
            with YoutubeDL(options) as ydl:
                info = await asyncio.wait_for(
                    asyncio.to_thread(
                        ydl.extract_info,
                        mix_url,
                        download=False,
                    ),
                    timeout=config.MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS,
                )
        except (DownloadError, asyncio.TimeoutError):
            log.warning("Gagal ambil mix autoplay untuk seed %s", seed_id)
            return []
        except Exception:
            log.exception(
                "Error tak terduga saat ambil mix autoplay: %s", seed_id
            )
            return []

        if not isinstance(info, dict):
            return []
        entries = info.get("entries")
        if not isinstance(entries, list):
            return []
        return [entry for entry in entries if isinstance(entry, dict)]

    async def extract_soundcloud(self, query: str) -> Optional[Track]:
        """Ekstrak track dari SoundCloud via yt-dlp."""
        return await self._extract(query, "scsearch", "SoundCloud")

    async def extract_spotify_playlist(
        self,
        playlist_id: str,
        limit: int,
    ) -> tuple[list[utils.SpotifyTrackMetadata], int]:
        """Ambil metadata playlist Spotify sampai `limit` track.

        Kembalikan metadata yang siap diantrekan dan jumlah entri yang
        dilewati (unavailable, terlalu panjang, atau tidak valid).
        """
        if limit <= 0:
            return [], 0

        token = await self._get_spotify_token()
        if not token or not self.session:
            log.warning(
                "Spotify credential tidak tersedia untuk playlist %s",
                playlist_id,
            )
            return [], 0

        tracks_metadata: list[utils.SpotifyTrackMetadata] = []
        skipped = 0
        offset = 0
        page_size = 50

        while True:
            url = f"https://api.spotify.com/v1/playlists/{playlist_id}/tracks"
            params = {
                "offset": offset,
                "limit": min(page_size, limit - len(tracks_metadata)),
            }

            try:
                async with self.session.get(
                    url,
                    headers={"Authorization": f"Bearer {token}"},
                    params=params,
                ) as response:
                    if response.status == 404:
                        log.warning("Spotify playlist tidak ditemukan: %s", playlist_id)
                        break
                    if response.status != 200:
                        log.warning(
                            "Spotify playlist API gagal: HTTP %d", response.status
                        )
                        break
                    payload = await response.json()
            except (aiohttp.ClientError, asyncio.TimeoutError):
                log.exception("Gagal mengambil track dari Spotify playlist")
                break
            except ValueError:
                log.warning("Response Spotify playlist tidak valid JSON")
                break

            if not isinstance(payload, dict):
                break

            items = payload.get("items")
            if not isinstance(items, list):
                break

            if not items:
                break

            for item in items:
                if not isinstance(item, dict):
                    skipped += 1
                    continue

                track_obj = item.get("track")
                if not isinstance(track_obj, dict):
                    skipped += 1
                    continue

                # Skip track unavailable (is_playable=False)
                if track_obj.get("is_playable") is False:
                    skipped += 1
                    log.debug(
                        "Skip Spotify track unavailable: %s",
                        track_obj.get("name", "Unknown"),
                    )
                    continue

                # Skip track yang terlalu panjang
                duration_ms = track_obj.get("duration_ms")
                try:
                    duration_seconds = (
                        duration_ms // 1000
                        if isinstance(duration_ms, int) and duration_ms > 0
                        else 0
                    )
                except (TypeError, ValueError):
                    duration_seconds = 0

                if duration_seconds > config.MUSIC_MAX_TRACK_SECONDS:
                    skipped += 1
                    log.debug(
                        "Skip Spotify track terlalu panjang: %s (%d detik)",
                        track_obj.get("name", "Unknown"),
                        duration_seconds,
                    )
                    continue

                # Parse track metadata
                try:
                    metadata = utils.parse_spotify_track_payload(track_obj)
                    tracks_metadata.append(metadata)
                except ValueError:
                    skipped += 1
                    log.debug(
                        "Skip track Spotify tidak valid: %s",
                        track_obj.get("name", "Unknown"),
                    )
                    continue

                if len(tracks_metadata) >= limit:
                    return tracks_metadata, skipped

            # Pagination
            next_url = payload.get("next")
            if not isinstance(next_url, str) or not next_url:
                break

            offset += len(items)

        return tracks_metadata, skipped

    @staticmethod
    def spotify_credentials() -> Optional[tuple[str, str]]:
        """Ambil credential Spotify dari environment bila lengkap."""
        client_id = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
        client_secret = os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()
        if not client_id or not client_secret:
            return None
        return client_id, client_secret

    async def _get_spotify_token(self) -> Optional[str]:
        """Dapatkan access token Spotify (client credentials) dengan cache."""
        credentials = self.spotify_credentials()
        if not credentials or not self.session:
            return None

        now = time.monotonic()
        if self._spotify_token and now < self._spotify_token_expires_at:
            return self._spotify_token

        try:
            async with self.session.post(
                config.SPOTIFY_TOKEN_URL,
                data={"grant_type": "client_credentials"},
                auth=aiohttp.BasicAuth(*credentials),
            ) as response:
                if response.status != 200:
                    log.warning(
                        "Spotify token gagal: HTTP %d", response.status
                    )
                    return None
                payload = await response.json()
        except (aiohttp.ClientError, asyncio.TimeoutError):
            log.exception("Gagal meminta token Spotify")
            return None

        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            log.warning("Response token Spotify tidak berisi access_token")
            return None

        try:
            expires_in = int(payload.get("expires_in", 3600))
        except (TypeError, ValueError):
            expires_in = 3600

        self._spotify_token = token
        self._spotify_token_expires_at = now + max(
            expires_in - config.SPOTIFY_TOKEN_TTL_MARGIN_SECONDS,
            30,
        )
        return token

    async def _fetch_spotify_oembed(
        self,
        track_id: str,
    ) -> Optional[utils.SpotifyTrackMetadata]:
        """Ambil metadata Spotify lewat oEmbed tanpa credential."""
        if not self.session:
            return None

        params = {"url": config.SPOTIFY_TRACK_PAGE_URL.format(track_id=track_id)}
        try:
            async with self.session.get(
                config.SPOTIFY_OEMBED_URL,
                params=params,
            ) as response:
                if response.status != 200:
                    log.warning("Spotify oEmbed gagal: HTTP %d", response.status)
                    return None
                payload = await response.json()
        except (aiohttp.ClientError, asyncio.TimeoutError):
            log.exception("Gagal mengambil metadata Spotify via oEmbed")
            return None

        try:
            return utils.parse_spotify_oembed_payload(payload)
        except ValueError:
            log.warning("Payload oEmbed Spotify tidak valid")
            return None

    async def fetch_spotify_metadata(
        self,
        track_id: str,
    ) -> Optional[utils.SpotifyTrackMetadata]:
        """Ambil metadata Spotify; Web API bila ada credential, lalu oEmbed."""
        token = await self._get_spotify_token()
        if token and self.session:
            try:
                async with self.session.get(
                    config.SPOTIFY_TRACK_API_URL.format(track_id=track_id),
                    headers={"Authorization": f"Bearer {token}"},
                ) as response:
                    if response.status == 200:
                        payload = await response.json()
                        return utils.parse_spotify_track_payload(payload)
                    log.warning(
                        "Spotify Web API gagal: HTTP %d", response.status
                    )
            except (aiohttp.ClientError, asyncio.TimeoutError):
                log.exception("Gagal mengambil metadata Spotify Web API")
            except ValueError:
                log.warning("Payload Spotify Web API tidak valid")

        return await self._fetch_spotify_oembed(track_id)

    async def resolve_track(
        self,
        query: utils.MusicQuery,
    ) -> Optional[Track]:
        """Cari track dengan urutan YouTube → Spotify/SoundCloud → SoundCloud."""
        search_text = query.value

        if query.kind == "spotify":
            metadata = await self.fetch_spotify_metadata(query.track_id)
            if metadata and metadata.search_query:
                search_text = metadata.search_query
                log.info(
                    "Spotify metadata %s: %s",
                    query.track_id,
                    search_text,
                )

        track = await self.extract_youtube(search_text)
        if track:
            return track

        log.info("YouTube gagal, mencoba SoundCloud: %s", search_text)
        track = await self.extract_soundcloud(search_text)
        if track:
            return track

        if query.kind == "spotify" and search_text != query.value:
            log.info("SoundCloud metadata gagal, coba query asli: %s", query.value)
            return await self.extract_soundcloud(query.value)

        return None

    async def _resolve_stream_for(self, track: Track) -> Optional[Track]:
        """Cari stream untuk track lazy dan isi metadata yang masih kosong."""
        query = track.query or utils.MusicQuery(
            kind="search",
            value=track.webpage_url or track.title,
        )

        try:
            resolved = await self.resolve_track(query)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Gagal resolve stream untuk '%s'", track.title)
            resolved = None

        if resolved is None:
            track.resolve_failed = True
            return None

        track.url = resolved.url
        track.http_headers = dict(resolved.http_headers)
        if not track.webpage_url:
            track.webpage_url = resolved.webpage_url
        if not track.thumbnail:
            track.thumbnail = resolved.thumbnail
        if not track.uploader or track.uploader == "Unknown":
            track.uploader = resolved.uploader
        if track.duration_seconds <= 0:
            track.duration_seconds = resolved.duration_seconds
        return track

    async def resolve_pending(
        self,
        player: MusicPlayer,
        track: Track,
    ) -> Optional[Track]:
        """Resolve stream track sekali saja; pemanggil lain menunggu task sama."""
        if track.is_resolved:
            return track
        if track.resolve_failed:
            return None

        key = id(track)
        task = player.resolve_tasks.get(key)
        if task is None:
            task = asyncio.create_task(self._resolve_stream_for(track))
            player.resolve_tasks[key] = task

            def _cleanup(done: asyncio.Task, track_key: int = key) -> None:
                if player.resolve_tasks.get(track_key) is done:
                    player.resolve_tasks.pop(track_key, None)

            task.add_done_callback(_cleanup)

        return await task

    def schedule_prefetch(self, player: MusicPlayer) -> None:
        """Jadwalkan prefetch bila ada track lazy dan belum ada worker aktif."""
        if player.prefetch_task and not player.prefetch_task.done():
            return
        if not any(
            not track.is_resolved and not track.resolve_failed
            for track in player.queue
        ):
            return

        player.prefetch_task = asyncio.create_task(
            self._prefetch_worker(player)
        )

    async def _prefetch_worker(self, player: MusicPlayer) -> None:
        """Siapkan track-track terdepan secara sekuensial."""
        current = asyncio.current_task()
        try:
            while True:
                window = [
                    track
                    for track in player.queue[: config.MUSIC_PREFETCH_COUNT]
                    if not track.is_resolved and not track.resolve_failed
                ]
                if not window:
                    return
                await asyncio.shield(
                    self.resolve_pending(player, window[0])
                )
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception(
                "Prefetch gagal di guild %d", player.guild_id
            )
        finally:
            if player.prefetch_task is current:
                player.prefetch_task = None

    async def autoplay_refill(
        self,
        player: MusicPlayer,
        channel: discord.abc.Messageable,
        token: int,
    ) -> list[Track]:
        """Tambah lagu rekomendasi YouTube saat antrean habis."""
        remaining = config.MUSIC_MAX_QUEUE - len(player.queue)
        if remaining <= 0 or player.last_played is None:
            return []

        seed_track = player.last_played
        seed_id = await self.find_autoplay_seed(seed_track)
        if token != player.playback_token:
            return []
        if not seed_id:
            await channel.send(
                "🎵 Autoplay: tidak menemukan rekomendasi, musik berhenti."
            )
            return []

        entries = await self.fetch_autoplay_mix(seed_id)
        if token != player.playback_token:
            return []

        known = set(player.played_ids) | {
            utils.youtube_video_id(track.webpage_url)
            for track in player.queue
        }
        known.discard("")
        batch = min(config.MUSIC_AUTOPLAY_BATCH, remaining)
        tracks = autoplay_candidates(
            entries,
            seed_id,
            known,
            batch,
            config.MUSIC_MAX_TRACK_SECONDS,
        )

        if not tracks:
            fallback = await self.extract_youtube(
                f"{seed_track.title} {seed_track.uploader}"
            )
            if token != player.playback_token:
                return []
            if fallback is not None:
                fallback_id = utils.youtube_video_id(fallback.webpage_url)
                if fallback_id not in known:
                    fallback.source = "autoplay"
                    tracks = [fallback]

        if not tracks:
            await channel.send(
                "🎵 Autoplay: tidak menemukan rekomendasi, musik berhenti."
            )
            return []

        added: list[Track] = []
        for track in tracks:
            try:
                player.add_to_queue(track)
            except ValueError:
                break
            added.append(track)

        if not added:
            return []

        await channel.send(
            f"🎶 Autoplay: {len(added)} lagu rekomendasi ditambahkan "
            f"(dari **{seed_track.title}**)."
        )
        return added

    @staticmethod
    def ffmpeg_before_options(track: Track) -> str:
        """Ops ffmpeg sebelum input, termasuk User-Agent dari yt-dlp."""
        options = (
            "-nostdin -reconnect 1 -reconnect_streamed 1 "
            "-reconnect_delay_max 5"
        )
        user_agent = track.http_headers.get("User-Agent")
        if user_agent:
            options += f" -user_agent {shlex.quote(user_agent)}"
        return options

    @staticmethod
    def _voice_state_name(voice: discord.VoiceClient) -> str:
        """Nama state internal VoiceConnectionState ('' bila tidak diketahui)."""
        connection = getattr(voice, "_connection", None)
        state = getattr(connection, "state", None)
        return str(getattr(state, "name", "")).lower()

    async def _force_disconnect(self, voice: discord.VoiceClient) -> None:
        """Paksa putus voice client yang basi/macet agar bisa konek ulang."""
        try:
            await voice.disconnect(force=True)
        except Exception:
            log.debug("Gagal memaksa putus voice client basi", exc_info=True)

    async def _acquire_voice(
        self,
        guild: discord.Guild,
        player: MusicPlayer,
        channel: discord.VoiceChannel,
    ) -> discord.VoiceClient:
        """Dapatkan voice client terhubung ke `channel`.

        `guild.voice_client` adalah sumber kebenaran: discord.py mendaftarkannya
        sebelum handshake selesai. Pemanggil wajib memegang `connect_lock`.
        """
        voice = guild.voice_client

        if voice is not None and not voice.is_connected():
            if self._voice_state_name(voice) == "disconnected":
                log.warning(
                    "Membuang voice client basi di guild %d", player.guild_id
                )
                await self._force_disconnect(voice)
                voice = None
            else:
                connected = await asyncio.to_thread(
                    voice.wait_until_connected,
                    config.MUSIC_VOICE_ATTACH_TIMEOUT_SECONDS,
                )
                if not connected:
                    log.warning(
                        "Voice client guild %d tidak selesai menyambung; dibuang",
                        player.guild_id,
                    )
                    await self._force_disconnect(voice)
                    voice = None

        if voice is None:
            try:
                voice = await channel.connect(
                    timeout=config.MUSIC_VOICE_CONNECT_TIMEOUT_SECONDS
                )
                log.info(
                    "Terhubung ke voice '%s' di guild %d",
                    channel.name,
                    player.guild_id,
                )
            except discord.ClientException as exc:
                if "already connected" not in str(exc).lower():
                    raise
                voice = guild.voice_client
                if voice is None:
                    raise
                if not voice.is_connected():
                    connected = await asyncio.to_thread(
                        voice.wait_until_connected,
                        config.MUSIC_VOICE_ATTACH_TIMEOUT_SECONDS,
                    )
                    if not connected:
                        raise
                log.info(
                    "Mengadopsi voice client guild %d yang sudah ada",
                    player.guild_id,
                )

        if voice.is_connected() and (
            voice.channel is None or voice.channel.id != channel.id
        ):
            await voice.move_to(
                channel,
                timeout=config.MUSIC_VOICE_CONNECT_TIMEOUT_SECONDS,
            )
            log.info(
                "Pindah voice ke '%s' di guild %d",
                channel.name,
                player.guild_id,
            )

        player.voice_client = voice
        return voice

    async def _ensure_voice_client(
        self,
        guild: discord.Guild,
        player: MusicPlayer,
        channel: discord.VoiceChannel,
    ) -> discord.VoiceClient:
        """Serialisasi join/move per guild agar tidak ada connect ganda."""
        async with player.connect_lock:
            player.manual_disconnect = False
            return await self._acquire_voice(guild, player, channel)

    async def ensure_voice(
        self,
        ctx: commands.Context,
        player: MusicPlayer,
    ) -> Optional[discord.VoiceChannel]:
        """Pastikan bot terhubung ke voice channel pengguna."""
        if ctx.guild is None:
            await ctx.send("❌ Command musik hanya bisa dipakai di server.")
            return None

        if not ctx.author.voice or not ctx.author.voice.channel:
            await ctx.send("❌ Anda harus berada di voice channel.")
            return None

        channel = ctx.author.voice.channel
        permissions = channel.permissions_for(ctx.guild.me)
        if not permissions.speak:
            await ctx.send(
                f"❌ Bot tidak punya izin **Speak** di **{channel.name}**."
            )
            return None

        try:
            await self._ensure_voice_client(ctx.guild, player, channel)
        except asyncio.TimeoutError:
            log.exception("Waktu habis join voice channel '%s'", channel.name)
            await ctx.send(
                "❌ Waktu habis saat menyambung ke voice channel. "
                "Cek koneksi jaringan host lalu coba lagi."
            )
            return None
        except discord.Forbidden:
            log.exception("Izin ditolak saat join voice '%s'", channel.name)
            await ctx.send(
                f"❌ Bot tidak punya izin bergabung ke **{channel.name}**."
            )
            return None
        except Exception as e:
            log.exception("Gagal join voice channel '%s'", channel.name)
            await ctx.send(f"❌ Gagal join voice channel: {str(e)[:100]}")
            return None

        return channel

    @staticmethod
    def _has_human_members(channel: discord.VoiceChannel) -> bool:
        """True bila channel berisi minimal satu member non-bot."""
        members = getattr(channel, "members", [])
        return any(not getattr(member, "bot", False) for member in members)

    async def _notify(
        self,
        target: Optional[discord.abc.Messageable],
        content: str,
    ) -> None:
        """Kirim pesan status musik tanpa menggagalkan alur bila channel hilang."""
        if target is None:
            return
        try:
            await target.send(content)
        except Exception:
            log.debug("Gagal mengirim notifikasi musik", exc_info=True)

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        """Catat perubahan voice bot dan tangani koneksi yang benar-benar putus."""
        bot_user = self.client.user
        if bot_user is None:
            return

        guild = member.guild
        if guild is None:
            return

        player = self.players.get(guild.id)
        if player is None:
            return

        if member.id != bot_user.id:
            await self._handle_member_voice_update(player, member, before, after)
            return

        if after.channel is not None:
            if before.channel is None:
                log.info(
                    "Bot masuk voice '%s' di guild %d",
                    after.channel.name,
                    guild.id,
                )
            elif before.channel.id != after.channel.id:
                log.info(
                    "Bot pindah voice '%s' -> '%s' di guild %d",
                    before.channel.name,
                    after.channel.name,
                    guild.id,
                )
            if before.channel is not None and before.channel.id != after.channel.id:
                await self._close_skip_vote(
                    player, "Vote berakhir karena bot pindah voice channel."
                )
            if self._has_human_members(after.channel):
                player.cancel_empty_disconnect()
            else:
                player.schedule_empty_disconnect(after.channel.id)
            return

        if before.channel is None:
            return

        if player.manual_disconnect:
            player.manual_disconnect = False
            player.handle_disconnect()
            log.info(
                "Bot keluar dari voice '%s' di guild %d",
                before.channel.name,
                guild.id,
            )
            return

        log.warning(
            "Bot terputus dari voice '%s' di guild %d",
            before.channel.name,
            guild.id,
        )
        await self._close_skip_vote(
            player, "Vote berakhir karena koneksi voice terputus."
        )
        interrupted = player.handle_disconnect()
        target = player.last_text_channel

        if (
            interrupted is None
            and not player.queue
            and player.preparing is None
        ):
            player.reset_autoplay()
            await self._notify(target, "⚠️ Koneksi voice terputus.")
            return

        await self._notify(
            target,
            "⚠️ Koneksi voice terputus. Mencoba memulihkan...",
        )
        player.cancel_reconnect()
        player.reconnect_task = asyncio.create_task(
            self._recover_voice(player, guild, before.channel)
        )

    async def _handle_member_voice_update(
        self,
        player: MusicPlayer,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        """Atur timer kosong saat human masuk/keluar channel bot."""
        voice = player.voice_client
        if voice is None or not voice.is_connected():
            return
        bot_channel = voice.channel
        if bot_channel is None:
            return

        if not getattr(member, "bot", False):
            if (
                after.channel is not None
                and after.channel.id == bot_channel.id
            ):
                player.cancel_empty_disconnect()

        if (
            before.channel is not None
            and before.channel.id == bot_channel.id
            and not self._has_human_members(bot_channel)
        ):
            player.schedule_empty_disconnect(bot_channel.id)

        # Handle vote lifecycle
        vote = player.skip_vote
        if vote is None or getattr(member, "bot", False):
            return

        # Compute channel transitions
        left_bot_channel = (
            before.channel is not None
            and before.channel.id == bot_channel.id
            and (after.channel is None or after.channel.id != bot_channel.id)
        )
        joined_bot_channel = (
            after.channel is not None
            and after.channel.id == bot_channel.id
            and (before.channel is None or before.channel.id != bot_channel.id)
        )

        # Requester left: close vote without skipping
        if left_bot_channel and member.id == vote.track.requester_id:
            await self._close_skip_vote(
                player, "Pemutar keluar dari voice; skip sekarang bisa langsung."
            )
            return

        # Prune and check quorum
        vote.prune(vote.human_member_ids())
        if vote.is_passed():
            await vote.close("✅ Vote lolos. Lagu dilewati.")
            await self._perform_skip(player, vote.channel, announce=False)
        elif vote.message is not None:
            try:
                await vote.message.edit(embed=vote.build_embed(), view=vote)
            except discord.HTTPException:
                log.exception("Gagal memperbarui embed vote skip")

    async def _recover_voice(
        self,
        player: MusicPlayer,
        guild: discord.Guild,
        channel: discord.VoiceChannel,
    ) -> None:
        """Tunggu reconnect internal discord.py, lalu coba pulihkan sendiri."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + config.MUSIC_VOICE_RECOVERY_GRACE_SECONDS

        while True:
            voice = guild.voice_client
            if voice is not None and voice.is_connected():
                player.voice_client = voice
                log.info(
                    "discord.py memulihkan voice di guild %d",
                    player.guild_id,
                )
                target = player.last_text_channel
                if target is not None and (
                    player.queue or player.preparing is not None
                ):
                    await self.play_next(player, target)
                return
            if voice is None or loop.time() >= deadline:
                break
            await asyncio.sleep(config.MUSIC_VOICE_RECOVERY_POLL_SECONDS)

        target = player.last_text_channel
        for attempt in range(1, config.MUSIC_VOICE_RECONNECT_ATTEMPTS + 1):
            if not player.queue and player.preparing is None:
                return
            await asyncio.sleep(
                config.MUSIC_VOICE_RECONNECT_BACKOFF_SECONDS * attempt
            )
            try:
                await self._ensure_voice_client(guild, player, channel)
            except Exception:
                log.warning(
                    "Percobaan reconnect voice %d/%d gagal",
                    attempt,
                    config.MUSIC_VOICE_RECONNECT_ATTEMPTS,
                    exc_info=True,
                )
                continue

            log.info(
                "Voice tersambung kembali di guild %d", player.guild_id
            )
            await self._notify(target, "🔊 Koneksi voice tersambung kembali.")
            if target is not None:
                await self.play_next(player, target)
            return

        log.error(
            "Gagal memulihkan voice di guild %d setelah %d percobaan",
            player.guild_id,
            config.MUSIC_VOICE_RECONNECT_ATTEMPTS,
        )
        player.reset_autoplay()
        await self._notify(
            target,
            "❌ Gagal memulihkan koneksi voice. "
            "Gunakan `>play` atau `>join` untuk mencoba lagi.",
        )

    async def play_next(
        self,
        player: MusicPlayer,
        channel: discord.TextChannel,
    ) -> None:
        """Putar track berikutnya dari antrean (serial per player)."""
        async with player.playback_lock:
            await self._play_next_locked(player, channel)

    async def _play_next_locked(
        self,
        player: MusicPlayer,
        channel: discord.TextChannel,
    ) -> None:
        """Loop pemutaran; pemanggil wajib memegang `playback_lock`."""
        voice = player.voice_client
        if voice is not None and voice.is_playing():
            log.debug(
                "play_next diabaikan: voice sudah memutar lagu lain di guild %d",
                player.guild_id,
            )
            return

        await self._close_skip_vote(player, "Vote berakhir karena lagu berganti.")

        while True:
            if not player.queue:
                if not player.autoplay:
                    break
                token = player.playback_token
                added = await self.autoplay_refill(player, channel, token)
                if token != player.playback_token:
                    added_ids = {id(track) for track in added}
                    player.queue[:] = [
                        track
                        for track in player.queue
                        if id(track) not in added_ids
                    ]
                    return
                if not added:
                    break
                continue
            player.cancel_idle_disconnect()
            track = player.queue.pop(0)
            resolved: Optional[Track] = track

            if not track.is_resolved:
                token = player.next_playback_token()
                player.drop_prepared_track = False
                player.preparing = track
                player.current = track
                player.is_playing = False
                player.is_paused = False
                try:
                    resolved = await self.resolve_pending(player, track)
                finally:
                    player.preparing = None

                if token != player.playback_token:
                    drop = player.drop_prepared_track
                    player.drop_prepared_track = False
                    player.current = None
                    player.is_playing = False
                    player.is_paused = False
                    if drop:
                        log.info(
                            "Track '%s' dibuang saat disiapkan di guild %d",
                            track.title,
                            player.guild_id,
                        )
                        continue
                    if (
                        resolved is not None
                        and len(player.queue) < config.MUSIC_MAX_QUEUE
                    ):
                        player.queue.insert(0, resolved)
                    return

                if resolved is None or not resolved.is_resolved:
                    player.current = None
                    player.remember_played(
                        utils.youtube_video_id(track.webpage_url)
                    )
                    await channel.send(
                        f"⚠️ Lewati **{track.title}**: tidak tersedia."
                    )
                    continue
                track = resolved

            if not utils.is_track_duration_allowed(
                track.duration_seconds,
                config.MUSIC_MAX_TRACK_SECONDS,
            ):
                player.current = None
                player.is_playing = False
                player.is_paused = False
                player.remember_played(
                    utils.youtube_video_id(track.webpage_url)
                )
                await channel.send(
                    "⚠️ Lewati "
                    f"**{track.title}**: terlalu panjang "
                    f"(max {utils.format_duration(config.MUSIC_MAX_TRACK_SECONDS)})."
                )
                continue

            if not player.voice_client or not player.voice_client.is_connected():
                if len(player.queue) < config.MUSIC_MAX_QUEUE:
                    player.queue.insert(0, track)
                player.is_playing = False
                player.is_paused = False
                player.current = None
                await channel.send(
                    "❌ Bot terputus dari voice channel. Lagu tetap di antrean."
                )
                return

            token = player.next_playback_token()
            player.current = track
            player.last_played = track
            player.remember_played(utils.youtube_video_id(track.webpage_url))
            stderr_buffer = io.BytesIO()

            try:
                source = discord.FFmpegPCMAudio(
                    track.url,
                    before_options=self.ffmpeg_before_options(track),
                    options="-vn",
                    stderr=stderr_buffer,
                )
                source = discord.PCMVolumeTransformer(
                    source,
                    volume=player.volume / 100.0,
                )
                player.is_playing = True
                player.is_paused = False

                def after_play(error: Optional[Exception]) -> None:
                    if error:
                        stderr_text = stderr_buffer.getvalue().decode(
                            errors="replace"
                        ).strip()
                        log.error(
                            "Playback error di guild %d untuk '%s': %s%s",
                            player.guild_id,
                            track.title,
                            error,
                            f" | ffmpeg: {stderr_text[-500:]}"
                            if stderr_text
                            else "",
                        )
                    try:
                        asyncio.run_coroutine_threadsafe(
                            self._on_track_finished(player, token, channel),
                            self.client.loop,
                        )
                    except RuntimeError:
                        log.debug(
                            "Event loop sudah berhenti; "
                            "abaikan callback playback"
                        )

                player.voice_client.play(source, after=after_play)
                connection = getattr(player.voice_client, "_connection", None)
                log.info(
                    "Memutar '%s' di guild %d (channel=%s, dave=%s, "
                    "can_encrypt=%s, is_playing=%s)",
                    track.title,
                    player.guild_id,
                    getattr(player.voice_client.channel, "name", "?"),
                    getattr(connection, "dave_protocol_version", "?"),
                    getattr(connection, "can_encrypt", "?"),
                    player.voice_client.is_playing(),
                )
                embed = discord.Embed(
                    title="▶️ Sekarang diputar",
                    description=f"[{track.title}]({track.display_url})",
                    colour=EMBED_COLOUR,
                )
                embed.add_field(
                    name="Durasi", value=track.duration_text, inline=True
                )
                embed.add_field(
                    name="Uploader", value=track.uploader, inline=True
                )
                embed.add_field(
                    name="Antrean",
                    value=(
                        f"{len(player.queue)} track"
                        if player.queue
                        else "kosong"
                    ),
                    inline=True,
                )
                if track.thumbnail:
                    embed.set_thumbnail(url=track.thumbnail)
                await channel.send(embed=embed)
                self.schedule_prefetch(player)
                return
            except Exception as e:
                log.exception("Gagal putar track: %s", track.title)
                await channel.send(
                    f"❌ Gagal memutar **{track.title}**: {str(e)[:100]}"
                )
                player.is_playing = False
                player.is_paused = False
                player.current = None
                continue

        player.is_playing = False
        player.is_paused = False
        player.current = None
        player.schedule_idle_disconnect()


    async def _on_track_finished(
        self,
        player: MusicPlayer,
        token: int,
        channel: discord.TextChannel,
    ) -> None:
        """Lanjutkan antrean hanya bila playback ini belum dibatalkan."""
        if token != player.playback_token:
            return
        player.is_playing = False
        player.is_paused = False
        player.current = None
        await self.play_next(player, channel)

    @commands.command(help="Putar lagu dari judul, link YouTube, link Spotify, atau playlist YouTube/Spotify", aliases=["p"])
    @commands.cooldown(1, 3, commands.BucketType.guild)
    async def play(
        self,
        ctx: commands.Context,
        *,
        query: str,
    ) -> None:
        if not query or not query.strip():
            await ctx.send("❌ Masukkan judul lagu, link YouTube, link Spotify, atau link playlist.")
            return

        if ctx.guild is None:
            await ctx.send("❌ Command musik hanya bisa dipakai di server.")
            return

        if not ctx.author.voice or not ctx.author.voice.channel:
            await ctx.send("❌ Anda harus berada di voice channel.")
            return

        try:
            music_query = utils.classify_music_query(query)
        except ValueError:
            await ctx.send("❌ Kata kunci lagu tidak boleh kosong.")
            return

        await ctx.defer()
        player = self.get_player(ctx.guild)
        player.last_text_channel = ctx.channel
        player.manual_disconnect = False

        if await self.ensure_voice(ctx, player) is None:
            return

        player.refresh_state()
        player.cancel_idle_disconnect()

        try:
            # Handle playlist
            if music_query.kind == "youtube_playlist":
                await self._play_youtube_playlist(
                    ctx, player, music_query.playlist_id
                )
                return
            elif music_query.kind == "spotify_playlist":
                await self._play_spotify_playlist(
                    ctx, player, music_query.playlist_id
                )
                return

            # Handle single track
            track = await self.resolve_track(music_query)
            if not track:
                await ctx.send(
                    f"❌ Lagu **{query[:50]}** tidak ditemukan di YouTube maupun "
                    "SoundCloud. Coba judul lain atau link YouTube."
                )
                return

            if not utils.is_track_duration_allowed(
                track.duration_seconds,
                config.MUSIC_MAX_TRACK_SECONDS,
            ):
                await ctx.send(
                    "❌ Lagu terlalu panjang "
                    f"(max {utils.format_duration(config.MUSIC_MAX_TRACK_SECONDS)}). "
                    f"Durasi: {track.duration_text}"
                )
                return

            try:
                track.requester_id = ctx.author.id
                position = player.insert_request(track)
            except ValueError as e:
                await ctx.send(f"❌ {str(e)}")
                return

            if (
                player.is_playing
                or player.is_paused
                or player.preparing is not None
            ):
                embed = discord.Embed(
                    title="✅ Ditambahkan ke antrean",
                    description=f"[{track.title}]({track.display_url})",
                    colour=EMBED_COLOUR,
                )
                embed.add_field(name="Posisi", value=f"#{position}", inline=True)
                embed.add_field(name="Durasi", value=track.duration_text, inline=True)
                if track.thumbnail:
                    embed.set_thumbnail(url=track.thumbnail)
                await ctx.send(embed=embed)
                return

            await self.play_next(player, ctx.channel)
        finally:
            player.schedule_idle_disconnect_if_idle()

    async def _play_youtube_playlist(
        self,
        ctx: commands.Context,
        player: MusicPlayer,
        playlist_id: str,
    ) -> None:
        """Isi antrean dengan daftar playlist YouTube secara instan."""
        remaining = config.MUSIC_MAX_QUEUE - len(player.queue)
        if remaining <= 0:
            await ctx.send(
                f"❌ Antrean penuh ({config.MUSIC_MAX_QUEUE} track). "
                "Tunggu lagu selesai atau gunakan `>skip`."
            )
            return

        await ctx.send("⏳ Memuat daftar playlist...")

        tracks: list[Track] = []
        skipped = 0
        for attempt in range(1, 3):
            tracks, skipped = await self.fetch_youtube_playlist(
                playlist_id, remaining
            )
            if tracks or attempt >= 2:
                break
            log.warning(
                "Retry ambil playlist YouTube (attempt %d/2)", attempt
            )
            await asyncio.sleep(2)

        if not tracks:
            await ctx.send(
                "❌ Gagal memuat playlist YouTube. "
                "Cek URL atau coba link yang lain."
            )
            return

        added = 0
        for track in tracks:
            try:
                track.requester_id = ctx.author.id
                player.insert_request(track)
                added += 1
            except ValueError:
                break

        if added == 0:
            await ctx.send("❌ Tidak ada track valid dari playlist.")
            return

        embed = discord.Embed(
            title="✅ Playlist ditambahkan",
            description=(
                f"[{playlist_id}]"
                f"(https://youtube.com/playlist?list={playlist_id})"
            ),
            colour=EMBED_COLOUR,
        )
        embed.add_field(
            name="Track ditambahkan", value=str(added), inline=True
        )
        embed.add_field(
            name="Antrean",
            value=f"{len(player.queue)} / {config.MUSIC_MAX_QUEUE}",
            inline=True,
        )
        total_skipped = skipped + (len(tracks) - added)
        if total_skipped > 0:
            embed.add_field(
                name="Dilewati",
                value=str(total_skipped),
                inline=True,
            )
        await ctx.send(embed=embed)

        if (
            player.is_playing
            or player.is_paused
            or player.preparing is not None
        ):
            self.schedule_prefetch(player)
        else:
            await self.play_next(player, ctx.channel)

    async def _play_spotify_playlist(
        self,
        ctx: commands.Context,
        player: MusicPlayer,
        playlist_id: str,
    ) -> None:
        """Isi antrean dengan metadata playlist Spotify secara instan."""
        remaining = config.MUSIC_MAX_QUEUE - len(player.queue)
        if remaining <= 0:
            await ctx.send(
                f"❌ Antrean penuh ({config.MUSIC_MAX_QUEUE} track). "
                "Tunggu lagu selesai atau gunakan `>skip`."
            )
            return

        await ctx.send("⏳ Memuat daftar playlist...")

        metadata_list: list[utils.SpotifyTrackMetadata] = []
        skipped = 0
        for attempt in range(1, 3):
            metadata_list, skipped = await self.extract_spotify_playlist(
                playlist_id, remaining
            )
            if metadata_list or attempt >= 2:
                break
            log.warning(
                "Retry ambil playlist Spotify (attempt %d/2)", attempt
            )
            await asyncio.sleep(2)

        if not metadata_list:
            await ctx.send(
                "❌ Gagal memuat playlist Spotify. "
                "Cek URL, credential, atau coba link yang lain."
            )
            return

        tracks = [
            track_from_spotify_metadata(metadata)
            for metadata in metadata_list
        ]
        tracks = [
            track
            for track in tracks
            if utils.is_track_duration_allowed(
                track.duration_seconds,
                config.MUSIC_MAX_TRACK_SECONDS,
            )
        ]

        added = 0
        for track in tracks:
            try:
                track.requester_id = ctx.author.id
                player.insert_request(track)
                added += 1
            except ValueError:
                break

        if added == 0:
            await ctx.send("❌ Tidak ada track valid dari playlist.")
            return

        embed = discord.Embed(
            title="✅ Playlist ditambahkan",
            description=f"Spotify Playlist: {playlist_id}",
            colour=EMBED_COLOUR,
        )
        embed.add_field(
            name="Track ditambahkan", value=str(added), inline=True
        )
        embed.add_field(
            name="Antrean",
            value=f"{len(player.queue)} / {config.MUSIC_MAX_QUEUE}",
            inline=True,
        )
        total_skipped = skipped + (len(tracks) - added)
        if total_skipped > 0:
            embed.add_field(
                name="Dilewati",
                value=str(total_skipped),
                inline=True,
            )
        await ctx.send(embed=embed)

        if (
            player.is_playing
            or player.is_paused
            or player.preparing is not None
        ):
            self.schedule_prefetch(player)
        else:
            await self.play_next(player, ctx.channel)

    @commands.command(help="Bot bergabung ke voice channel Anda")
    async def join(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await ctx.send("❌ Command musik hanya bisa dipakai di server.")
            return
        player = self.get_player(ctx.guild)
        player.last_text_channel = ctx.channel
        player.refresh_state()
        before = player.voice_client
        channel = await self.ensure_voice(ctx, player)
        if channel is None:
            return

        player.schedule_idle_disconnect_if_idle()

        if before and before is player.voice_client:
            if before.channel.id == channel.id:
                await ctx.send(f"✅ Bot sudah berada di **{channel.name}**.")
            else:
                await ctx.send(f"🔊 Bot pindah ke **{channel.name}**.")
            return

        await ctx.send(f"🔊 Bot bergabung ke **{channel.name}**.")

    @commands.command(help="Jeda lagu yang sedang diputar")
    async def pause(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not player.voice_client or not player.is_playing or player.is_paused:
            await ctx.send("❌ Tidak ada lagu yang sedang diputar.")
            return
        player.voice_client.pause()
        player.is_paused = True
        await ctx.send("⏸️ Lagu dijeda.")

    @commands.command(help="Lanjutkan lagu yang dijeda")
    async def resume(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not player.voice_client or not player.is_paused:
            await ctx.send("❌ Tidak ada lagu yang dijeda.")
            return
        player.voice_client.resume()
        player.is_paused = False
        await ctx.send("▶️ Lagu dilanjutkan.")

    def _has_active_track(self, player: MusicPlayer) -> bool:
        """True jika ada track sedang diputar, dijeda, disiapkan, atau antrean."""
        return bool(
            player.is_playing
            or player.is_paused
            or player.current
            or player.preparing
        )

    def _requester_present(self, player: MusicPlayer, track: Track) -> bool:
        """True jika pemutat lagu masih ada di voice channel."""
        if track.requester_id == 0:
            return False
        if not player.voice_client or not player.voice_client.channel:
            return False
        return any(
            member.id == track.requester_id and not member.bot
            for member in player.voice_client.channel.members
        )

    async def _close_skip_vote(self, player: MusicPlayer, note: str) -> None:
        """Tutup vote skip dengan catatan."""
        if player.skip_vote:
            await player.skip_vote.close(note)

    async def _perform_skip(
        self,
        player: MusicPlayer,
        channel: discord.abc.Messageable,
        *,
        announce: bool = True,
    ) -> None:
        """Lewati track: tutup vote, tangani preparing, atau stop & play_next."""
        await self._close_skip_vote(player, "Vote berakhir karena lagu dilewati.")

        if player.preparing:
            player.drop_prepared_track = True
            player.next_playback_token()
            player.current = None
            player.is_playing = False
            player.is_paused = False
            if announce:
                await channel.send("⏭️ Lagu dilewati.")
            return

        player.next_playback_token()
        if player.voice_client:
            player.voice_client.stop()
        player.current = None
        player.is_playing = False
        player.is_paused = False
        if announce:
            await channel.send("⏭️ Lagu dilewati.")
        await self.play_next(player, channel)

    async def _submit_skip_vote(
        self,
        player: MusicPlayer,
        track: Track,
        channel: discord.abc.Messageable,
        user_id: int,
    ) -> None:
        """Buat atau tambah vote skip untuk track."""
        # Tutup vote lama untuk track lain
        if player.skip_vote and player.skip_vote.track != track:
            await self._close_skip_vote(player, "Vote berakhir karena lagu berganti.")
            player.skip_vote = None

        # Buat atau tambah ke vote
        if player.skip_vote is None:
            vote = SkipVoteView(
                cog=self, player=player, track=track, channel=channel, initial_voter_id=user_id
            )
        else:
            vote = player.skip_vote
            vote.add_vote(user_id)

        # Prune bot dari daftar member
        vote.prune(vote.human_member_ids())
        player.skip_vote = vote

        # Jika vote instant lolos (semua member vote)
        if vote.message is None and vote.is_passed():
            player.skip_vote = None
            await self._perform_skip(player, channel, announce=True)
            return

        # Kirim atau update embed
        if vote.message is None:
            vote.attach_message(await channel.send(embed=vote.build_embed(), view=vote))
        else:
            await vote.message.edit(embed=vote.build_embed(), view=vote)

        # Jika lolos setelah update: disable, edit, skip
        if vote.is_passed():
            vote.disable()
            await vote.message.edit(
                embed=vote.build_embed(), view=vote
            )
            await self._perform_skip(player, channel, announce=False)

    async def _handle_skip_vote_interaction(
        self, vote: SkipVoteView, interaction: discord.Interaction
    ) -> None:
        """Handle button interaction pada vote skip."""
        player = vote.player
        track = vote.track

        # Tolak jika vote sudah ditutup atau track berubah
        if vote.closed or player.skip_vote is not vote or player.current is not track:
            await interaction.response.send_message(
                "❌ Vote sudah ditutup atau lagu berganti.",
                ephemeral=True,
            )
            return

        # Jika pemutat menekan tombol: skip langsung
        if interaction.user.id == track.requester_id:
            vote.disable()
            await vote.message.edit(embed=vote.build_embed(), view=vote)
            await self._perform_skip(player, vote.channel, announce=False)
            return

        # Selain itu: toggle vote
        vote.toggle_vote(interaction.user.id)
        vote.prune(vote.human_member_ids())

        # Jika lolos: disable, edit, skip
        if vote.is_passed():
            vote.disable()
            await vote.message.edit(embed=vote.build_embed(), view=vote)
            await self._perform_skip(player, vote.channel, announce=False)
        else:
            # Belum lolos: update embed
            await vote.message.edit(embed=vote.build_embed(), view=vote)

    @commands.command(help="Lewati ke lagu berikutnya")
    async def skip(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        player.refresh_state()

        if not self._has_active_track(player):
            await ctx.send("❌ Tidak ada lagu yang diputar.")
            return

        if not await self._require_same_voice(ctx, player):
            return

        track = player.preparing or player.current
        if not track:
            await ctx.send("❌ Tidak ada lagu yang diputar.")
            return

        # Jika pemutat atau pemutat tidak hadir: skip langsung
        if ctx.author.id == track.requester_id or not self._requester_present(
            player, track
        ):
            await self._perform_skip(player, ctx.channel)
        else:
            # Selain itu: vote
            await self._submit_skip_vote(player, track, ctx.channel, ctx.author.id)

    def _is_admin_or_owner(self, ctx: commands.Context) -> bool:
        """True jika pengguna adalah admin atau owner server."""
        permissions = getattr(ctx.author, "guild_permissions", None)
        return bool(
            getattr(permissions, "administrator", False)
            or getattr(ctx.guild, "owner_id", None) == ctx.author.id
        )

    @commands.command(
        help="Lewati lagu segera tanpa vote (admin/owner)",
        aliases=["fs"],
    )
    async def forceskip(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await ctx.send("❌ Command musik hanya bisa dipakai di server.")
            return
        if not self._is_admin_or_owner(ctx):
            await ctx.send("❌ Command ini hanya untuk admin atau owner server.")
            return

        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not self._has_active_track(player):
            await ctx.send("❌ Tidak ada lagu yang diputar.")
            return

        await self._perform_skip(player, ctx.channel)

    @commands.command(help="Hentikan musik dan hapus antrean")
    async def stop(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not (
            player.is_playing
            or player.is_paused
            or player.current
            or player.preparing
        ):
            await ctx.send("❌ Tidak ada lagu yang diputar.")
            return

        if player.preparing is not None:
            player.drop_prepared_track = True
        await self._close_skip_vote(player, "Vote berakhir karena musik dihentikan.")
        player.next_playback_token()
        player.cancel_prefetch()
        if player.voice_client:
            player.voice_client.stop()
        player.queue.clear()
        player.current = None
        player.is_playing = False
        player.is_paused = False
        await ctx.send("⏹️ Musik dihentikan dan antrean dihapus.")
        player.schedule_idle_disconnect()

    @commands.command(help="Lihat lagu yang sedang diputar", aliases=["np"])
    async def nowplaying(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not player.current:
            await ctx.send("❌ Tidak ada lagu yang diputar.")
            return
        embed = discord.Embed(
            title="▶️ Sekarang diputar",
            description=f"[{player.current.title}]({player.current.display_url})",
            colour=EMBED_COLOUR,
        )
        embed.add_field(name="Durasi", value=player.current.duration_text, inline=True)
        if player.preparing is not None:
            status = "⏳ Menyiapkan"
        elif player.is_paused:
            status = "⏸️ Dijeda"
        else:
            status = "▶️ Diputar"
        embed.add_field(name="Status", value=status, inline=True)
        embed.add_field(
            name="Autoplay",
            value="aktif" if player.autoplay else "nonaktif",
            inline=True,
        )
        if player.current.thumbnail:
            embed.set_thumbnail(url=player.current.thumbnail)
        await ctx.send(embed=embed)

    @commands.command(help="Lihat antrean lagu", aliases=["q"])
    async def queue(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not player.queue:
            if player.autoplay:
                if player.current:
                    await ctx.send(
                        "Antrean kosong. Autoplay aktif — rekomendasi akan "
                        "ditambahkan setelah lagu ini selesai."
                    )
                else:
                    await ctx.send("Antrean kosong. Autoplay aktif.")
            else:
                await ctx.send(
                    "❌ Antrean kosong."
                    if not player.current
                    else "Tidak ada antrian"
                )
            return
        
        view = MusicQueueView(
            author_id=ctx.author.id,
            player=player,
            prefix=ctx.prefix or config.PREFIX,
        )
        
        embed = view._build_queue_embed()
        message = await ctx.send(embed=embed, view=view)
        view.attach_message(message)

    @commands.command(help="Acak urutan antrean lagu")
    async def shuffle(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not player.queue:
            await ctx.send("❌ Antrean kosong.")
            return
        count = player.shuffle_queue()
        if count < 2:
            await ctx.send("❌ Butuh minimal 2 lagu di antrean untuk diacak.")
            return
        await ctx.send(f"🔀 Antrean diacak ({count} lagu).")

    @commands.command(help="Atur volume musik (0-100)", aliases=["vol"])
    async def volume(
        self,
        ctx: commands.Context,
        level: Optional[int] = None,
    ) -> None:
        player = self.get_player(ctx.guild)
        if level is None:
            await ctx.send(f"🔊 Volume saat ini: {player.volume}%")
            return

        player.volume = utils.clamp(level, 0, 100)
        if player.voice_client and player.voice_client.source:
            player.voice_client.source.volume = player.volume / 100.0
        await ctx.send(f"🔊 Volume diatur ke {player.volume}%")

    async def _require_same_voice(
        self,
        ctx: commands.Context,
        player: MusicPlayer,
    ) -> bool:
        """Pastikan pengguna berada di voice channel yang sama dengan bot."""
        if ctx.guild is None:
            await ctx.send("❌ Command musik hanya bisa dipakai di server.")
            return False

        author_voice = getattr(ctx.author, "voice", None)
        author_channel = getattr(author_voice, "channel", None)
        if author_channel is None:
            await ctx.send(
                "❌ Anda harus berada di voice channel yang sama dengan bot."
            )
            return False

        bot_channel = player.voice_client.channel if player.voice_client else None
        if bot_channel is None:
            await ctx.send("❌ Bot tidak ada di voice channel.")
            return False
        if author_channel.id != bot_channel.id:
            await ctx.send(
                "❌ Anda harus berada di voice channel yang sama dengan bot."
            )
            return False
        return True

    @commands.command(
        help="Aktifkan/matikan autoplay rekomendasi YouTube saat antrean habis",
        aliases=["ap"],
    )
    async def autoplay(
        self,
        ctx: commands.Context,
        action: Optional[str] = None,
    ) -> None:
        if ctx.guild is None:
            await ctx.send("❌ Command musik hanya bisa dipakai di server.")
            return

        player = self.get_player(ctx.guild)
        player.refresh_state()
        choice = (action or "").strip().lower()

        if choice == "status":
            state = "aktif" if player.autoplay else "nonaktif"
            await ctx.send(f"🔁 Autoplay: **{state}**.")
            return

        if choice == "off" or (not choice and player.autoplay):
            player.autoplay = False
            await ctx.send("⏹️ Autoplay **nonaktif**.")
            return

        if choice not in ("", "on"):
            await ctx.send(
                f"❌ Gunakan `{config.PREFIX}autoplay on`, "
                f"`{config.PREFIX}autoplay off`, atau "
                f"`{config.PREFIX}autoplay status`."
            )
            return

        if not player.voice_client or not player.voice_client.is_connected():
            await ctx.send(
                "❌ Bot belum berada di voice channel. Gunakan `>join` atau "
                "`>play` dulu."
            )
            return
        if not await self._require_same_voice(ctx, player):
            return

        player.autoplay = True
        await ctx.send(
            "🔁 Autoplay **aktif** — rekomendasi YouTube akan diputar "
            "otomatis saat antrean habis."
        )

    @commands.command(help="Bot keluar dari voice channel")
    async def leave(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await ctx.send("❌ Command musik hanya bisa dipakai di server.")
            return
        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not player.voice_client:
            await ctx.send("❌ Bot tidak ada di voice channel.")
            return
        if not await self._require_same_voice(ctx, player):
            return
        await player.disconnect()
        await ctx.send("👋 Bot keluar dari voice channel.")

    @commands.command(help="Hapus lagu dari antrean berdasarkan nomor")
    async def remove(
        self,
        ctx: commands.Context,
        position: int,
    ) -> None:
        if ctx.guild is None:
            await ctx.send("❌ Command musik hanya bisa dipakai di server.")
            return
        
        player = self.get_player(ctx.guild)
        player.refresh_state()
        
        if not player.queue:
            await ctx.send("❌ Antrean kosong.")
            return
        
        # Validasi posisi (user input adalah 1-indexed)
        if position < 1 or position > len(player.queue):
            await ctx.send(
                f"❌ Nomor antrean harus antara 1 dan {len(player.queue)}."
            )
            return
        
        # Convert ke 0-indexed
        removed_track = player.queue.pop(position - 1)
        
        await ctx.send(
            f"✅ Lagu dihapus: **{removed_track.title}** - {removed_track.uploader}"
        )


async def setup(client: commands.Bot) -> None:
    await client.add_cog(Music(client))
