"""Ekstraksi lagu dari YouTube, SoundCloud, dan Spotify."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
from typing import Any, Optional

import aiohttp
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

import config
import utils
from cogs.music.models import MusicPlayer, Track
from cogs.music.tracks import (
    YDL_BASE_OPTIONS,
    first_entry,
    track_from_entry,
    track_from_flat_entry,
)

log = logging.getLogger("tkb-bot.music")


class ExtractionMixin:
    """Method ekstraksi, resolusi stream, dan prefetch."""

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
