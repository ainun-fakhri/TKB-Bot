"""Autoplay rekomendasi YouTube saat antrean habis."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Collection, Optional

import discord
from discord import app_commands
from discord.ext import commands
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

import config
import utils
from cogs.music.models import MusicPlayer, Track
from cogs.music.tracks import (
    YDL_BASE_OPTIONS,
    first_entry,
    track_from_flat_entry,
)

log = logging.getLogger("tkb-bot.music")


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


class AutoplayMixin:
    """Seed, mix, refill, dan command autoplay."""

    async def find_autoplay_seed(self, track: Track) -> str:
        """Cari video ID YouTube sebagai seed rekomendasi autoplay."""
        video_id = utils.youtube_video_id(track.webpage_url)
        if video_id:
            return video_id

        query_text = " ".join(part for part in (track.title, track.uploader) if part)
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
            log.warning("Gagal mencari seed autoplay untuk '%s'", track.title)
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

        mix_url = f"https://www.youtube.com/watch?v={seed_id}&list=RD{seed_id}"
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
            log.exception("Error tak terduga saat ambil mix autoplay: %s", seed_id)
            return []

        if not isinstance(info, dict):
            return []
        entries = info.get("entries")
        if not isinstance(entries, list):
            return []
        return [entry for entry in entries if isinstance(entry, dict)]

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
                "\U0001f3b5 Autoplay: tidak menemukan rekomendasi, musik berhenti."
            )
            return []

        entries = await self.fetch_autoplay_mix(seed_id)
        if token != player.playback_token:
            return []

        known = set(player.played_ids) | {
            utils.youtube_video_id(track.webpage_url) for track in player.queue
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
                "\U0001f3b5 Autoplay: tidak menemukan rekomendasi, musik berhenti."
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

        return added

    @commands.hybrid_command(
        help="Aktifkan/matikan autoplay rekomendasi YouTube saat antrean habis",
        aliases=["ap"],
    )
    @app_commands.describe(
        action="Tindakan: on, off, atau status; kosongkan untuk toggle"
    )
    @app_commands.choices(
        action=[
            app_commands.Choice(name="on", value="on"),
            app_commands.Choice(name="off", value="off"),
            app_commands.Choice(name="status", value="status"),
        ]
    )
    async def autoplay(
        self,
        ctx: commands.Context,
        action: Optional[str] = None,
    ) -> None:
        if ctx.guild is None:
            await ctx.send("\u274c Command musik hanya bisa dipakai di server.")
            return

        player = self.get_player(ctx.guild)
        player.refresh_state()
        choice = (action or "").strip().lower()

        if choice == "status":
            state = "aktif" if player.autoplay else "nonaktif"
            await ctx.send(f"\U0001f501 Autoplay: **{state}**.")
            return

        if choice == "off" or (not choice and player.autoplay):
            player.autoplay = False
            await ctx.send("\u23f9\ufe0f Autoplay **nonaktif**.")
            return

        if choice not in ("", "on"):
            await ctx.send(
                f"\u274c Gunakan `{config.PREFIX}autoplay on`, "
                f"`{config.PREFIX}autoplay off`, atau "
                f"`{config.PREFIX}autoplay status`."
            )
            return

        if not player.voice_client or not player.voice_client.is_connected():
            await ctx.send(
                "\u274c Bot belum berada di voice channel. Gunakan `>join` atau "
                "`>play` dulu."
            )
            return
        if not await self._require_same_voice(ctx, player):
            return

        player.autoplay = True
        await ctx.send(
            "\U0001f501 Autoplay **aktif** — rekomendasi YouTube akan diputar "
            "otomatis saat antrean habis."
        )
