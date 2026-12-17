"""Command musik: putar lagu dari YouTube, SoundCloud, Spotify dengan fallback."""

from __future__ import annotations

import asyncio
import io
import logging
import os
import shlex
import shutil
import time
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
from cogs.music.extraction import ExtractionMixin
from cogs.music.models import MusicPlayer, Track
from cogs.music.tracks import (
    EMBED_COLOUR,
    YDL_BASE_OPTIONS,
    first_entry,
    track_from_entry,
    track_from_flat_entry,
    track_from_spotify_metadata,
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


class Music(ExtractionMixin, commands.Cog):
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
