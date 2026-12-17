"""Loop pemutaran, playlist, dan command playback musik."""

from __future__ import annotations

import asyncio
import io
import logging
from typing import Optional

import discord
from discord.ext import commands

import config
import utils
from cogs.music.models import MusicPlayer, Track
from cogs.music.tracks import EMBED_COLOUR, track_from_spotify_metadata

log = logging.getLogger("tkb-bot.music")


class PlaybackMixin:
    """Loop pemutaran, pemuatan playlist, serta play/pause/resume/stop."""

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
                        f"\u26a0\ufe0f Lewati **{track.title}**: tidak tersedia."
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
                    "\u26a0\ufe0f Lewati "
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
                    "\u274c Bot terputus dari voice channel. Lagu tetap di antrean."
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
                    stderr_text = stderr_buffer.getvalue().decode(
                        errors="replace"
                    ).strip()
                    failed = self._is_playback_failure(error, stderr_text)
                    if failed:
                        log.error(
                            "Playback error di guild %d untuk '%s': %s%s",
                            player.guild_id,
                            track.title,
                            error or "ffmpeg gagal membuka stream",
                            f" | ffmpeg: {stderr_text[-500:]}"
                            if stderr_text
                            else "",
                        )
                    try:
                        if failed and not track.stream_retried:
                            track.stream_retried = True
                            log.info(
                                "Mencoba ulang '%s' dengan URL stream baru "
                                "di guild %d",
                                track.title,
                                player.guild_id,
                            )
                            coro = self._retry_failed_track(
                                player, track, token, channel
                            )
                        elif failed:
                            coro = self._on_track_finished(
                                player,
                                token,
                                channel,
                                notice=(
                                    f"\u26a0\ufe0f Lewati **{track.title}**: "
                                    "gagal memutar stream."
                                ),
                            )
                        else:
                            coro = self._on_track_finished(
                                player, token, channel
                            )
                        asyncio.run_coroutine_threadsafe(
                            coro,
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
                if not track.stream_retried:
                    embed = discord.Embed(
                        title="▶\ufe0f Sekarang diputar",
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
                    f"\u274c Gagal memutar **{track.title}**: {str(e)[:100]}"
                )
                player.is_playing = False
                player.is_paused = False
                player.current = None
                continue

        player.is_playing = False
        player.is_paused = False
        player.current = None
        player.schedule_idle_disconnect()

    @staticmethod
    def _is_playback_failure(
        error: Optional[Exception],
        stderr_text: str,
    ) -> bool:
        """True bila ffmpeg gagal memutar stream, termasuk race tanpa error."""
        if error is not None:
            return True
        lowered = stderr_text.lower()
        return any(
            marker in lowered
            for marker in (
                "error opening input",
                "server returned",
                "http error",
                "invalid data found when processing input",
            )
        )

    async def _retry_failed_track(
        self,
        player: MusicPlayer,
        track: Track,
        token: int,
        channel: discord.TextChannel,
    ) -> None:
        """Resolve ulang stream yang gagal lalu putar track yang sama sekali lagi."""
        async with player.playback_lock:
            if token != player.playback_token:
                return
            player.current = None
            player.is_playing = False
            player.is_paused = False
            track.url = ""
            track.http_headers = {}
            track.resolve_failed = False
            player.queue.insert(0, track)
            await self._play_next_locked(player, channel)

    async def _on_track_finished(
        self,
        player: MusicPlayer,
        token: int,
        channel: discord.TextChannel,
        *,
        notice: Optional[str] = None,
    ) -> None:
        """Lanjutkan antrean hanya bila playback ini belum dibatalkan."""
        if token != player.playback_token:
            return
        if notice:
            await self._notify(channel, notice)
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
            await ctx.send("\u274c Masukkan judul lagu, link YouTube, link Spotify, atau link playlist.")
            return

        if ctx.guild is None:
            await ctx.send("\u274c Command musik hanya bisa dipakai di server.")
            return

        if not ctx.author.voice or not ctx.author.voice.channel:
            await ctx.send("\u274c Anda harus berada di voice channel.")
            return

        try:
            music_query = utils.classify_music_query(query)
        except ValueError:
            await ctx.send("\u274c Kata kunci lagu tidak boleh kosong.")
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
                    f"\u274c Lagu **{query[:50]}** tidak ditemukan di YouTube maupun "
                    "SoundCloud. Coba judul lain atau link YouTube."
                )
                return

            if not utils.is_track_duration_allowed(
                track.duration_seconds,
                config.MUSIC_MAX_TRACK_SECONDS,
            ):
                await ctx.send(
                    "\u274c Lagu terlalu panjang "
                    f"(max {utils.format_duration(config.MUSIC_MAX_TRACK_SECONDS)}). "
                    f"Durasi: {track.duration_text}"
                )
                return

            try:
                track.requester_id = ctx.author.id
                position = player.insert_request(track)
            except ValueError as e:
                await ctx.send(f"\u274c {str(e)}")
                return

            if (
                player.is_playing
                or player.is_paused
                or player.preparing is not None
            ):
                embed = discord.Embed(
                    title="\u2705 Ditambahkan ke antrean",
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
                f"\u274c Antrean penuh ({config.MUSIC_MAX_QUEUE} track). "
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
                "\u274c Gagal memuat playlist YouTube. "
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
            await ctx.send("\u274c Tidak ada track valid dari playlist.")
            return

        embed = discord.Embed(
            title="\u2705 Playlist ditambahkan",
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
                f"\u274c Antrean penuh ({config.MUSIC_MAX_QUEUE} track). "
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
                "\u274c Gagal memuat playlist Spotify. "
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
            await ctx.send("\u274c Tidak ada track valid dari playlist.")
            return

        embed = discord.Embed(
            title="\u2705 Playlist ditambahkan",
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

    @commands.command(help="Jeda lagu yang sedang diputar")
    async def pause(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not player.voice_client or not player.is_playing or player.is_paused:
            await ctx.send("\u274c Tidak ada lagu yang sedang diputar.")
            return
        player.voice_client.pause()
        player.is_paused = True
        await ctx.send("⏸\ufe0f Lagu dijeda.")

    @commands.command(help="Lanjutkan lagu yang dijeda")
    async def resume(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not player.voice_client or not player.is_paused:
            await ctx.send("\u274c Tidak ada lagu yang dijeda.")
            return
        player.voice_client.resume()
        player.is_paused = False
        await ctx.send("▶\ufe0f Lagu dilanjutkan.")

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
            await ctx.send("\u274c Tidak ada lagu yang diputar.")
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
        await ctx.send("\u23f9\ufe0f Musik dihentikan dan antrean dihapus.")
        player.schedule_idle_disconnect()
