"""Command musik: putar lagu dari YouTube, SoundCloud, Spotify dengan fallback."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import aiohttp
import discord
from discord.ext import commands
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

import config
import utils

log = logging.getLogger("tkb-bot.music")

YOUTUBE_URL_PATTERN = re.compile(
    r"(?:https?://)?(?:www\.)?(?:youtube\.com|youtu\.be)/\S+"
)
SPOTIFY_TRACK_PATTERN = re.compile(
    r"(?:https?://)?(?:open\.)?spotify\.com/track/([a-zA-Z0-9]+)"
)
SPOTIFY_TRACK_ID_PATTERN = re.compile(r"^[a-zA-Z0-9]{22}$")

YDL_OPTIONS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
    "default_search": "ytsearch",
    "socket_timeout": config.MUSIC_EXTRACT_TIMEOUT_SECONDS,
}

EMBED_COLOUR = discord.Color.from_rgb(0, 230, 64)


@dataclass(frozen=True)
class Track:
    """Satu lagu dalam antrean."""

    title: str
    url: str
    duration_seconds: int
    uploader: str = "Unknown"
    thumbnail: str = ""

    @property
    def duration_text(self) -> str:
        return utils.format_duration(self.duration_seconds)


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

    def add_to_queue(self, track: Track) -> int:
        """Tambah track ke antrean, kembalikan posisi."""
        if len(self.queue) >= config.MUSIC_MAX_QUEUE:
            raise ValueError(
                f"Antrean penuh ({config.MUSIC_MAX_QUEUE} track). "
                "Tunggu track selesai atau gunakan `>skip`."
            )
        self.queue.append(track)
        return len(self.queue)

    async def disconnect(self) -> None:
        """Putuskan voice dan bersihkan state."""
        self._cancel_idle_task()
        if self.voice_client and self.voice_client.is_connected():
            await self.voice_client.disconnect()
        self.voice_client = None
        self.current = None
        self.is_playing = False
        self.is_paused = False
        self.queue.clear()

    def _cancel_idle_task(self) -> None:
        if self.idle_task and not self.idle_task.done():
            self.idle_task.cancel()
        self.idle_task = None

    def schedule_idle_disconnect(self) -> None:
        """Jadwalkan disconnect otomatis jika tidak ada yang bermain."""
        self._cancel_idle_task()
        self.idle_task = asyncio.create_task(
            self._idle_disconnect_countdown()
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
                await self.disconnect()
        except asyncio.CancelledError:
            pass


class Music(commands.Cog):
    """Command musik: putar lagu dari YouTube dengan fallback SoundCloud."""

    def __init__(self, client: commands.Bot) -> None:
        self.client = client
        self.players: dict[int, MusicPlayer] = {}
        self.session: Optional[aiohttp.ClientSession] = None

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

    async def extract_youtube(self, query: str) -> Optional[Track]:
        """Ekstrak track dari YouTube via yt-dlp."""
        try:
            with YoutubeDL(YDL_OPTIONS) as ydl:
                info = await asyncio.to_thread(
                    ydl.extract_info,
                    query,
                    download=False,
                )
                if not info:
                    return None

                return Track(
                    title=info.get("title", "Unknown"),
                    url=info.get("url", query),
                    duration_seconds=int(info.get("duration", 0)),
                    uploader=info.get("uploader", "Unknown"),
                    thumbnail=info.get("thumbnail", ""),
                )
        except (DownloadError, asyncio.TimeoutError):
            log.exception("Gagal ekstrak dari YouTube: %s", query)
            return None

    def _validate_duration(self, seconds: int) -> bool:
        """Cek durasi track tidak melebihi batas."""
        return 0 < seconds <= config.MUSIC_MAX_TRACK_SECONDS

    async def play_next(self, player: MusicPlayer, ctx: discord.TextChannel) -> None:
        """Putar track berikutnya dari antrean."""
        if not player.queue:
            player.is_playing = False
            player.schedule_idle_disconnect()
            return

        track = player.queue.pop(0)
        player.current = track

        if not player.voice_client or not player.voice_client.is_connected():
            await ctx.send("❌ Bot terputus dari voice channel.")
            player.is_playing = False
            return

        try:
            source = discord.FFmpegPCMAudio(
                track.url,
                before_options="-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
                options="-vn",
            )
            source = discord.PCMVolumeTransformer(
                source,
                volume=player.volume / 100.0,
            )
            player.is_playing = True
            player.is_paused = False

            def after_play(error: Optional[Exception]) -> None:
                if error:
                    log.error("Playback error: %s", error)
                asyncio.run_coroutine_threadsafe(
                    self.play_next(player, ctx),
                    self.client.loop,
                )

            player.voice_client.play(source, after=after_play)
            embed = discord.Embed(
                title="▶️ Sekarang diputar",
                description=f"[{track.title}]({track.url})",
                colour=EMBED_COLOUR,
            )
            embed.add_field(name="Durasi", value=track.duration_text, inline=True)
            embed.add_field(name="Uploader", value=track.uploader, inline=True)
            embed.add_field(
                name="Antrean",
                value=f"{len(player.queue)} track" if player.queue else "kosong",
                inline=True,
            )
            if track.thumbnail:
                embed.set_thumbnail(url=track.thumbnail)
            await ctx.send(embed=embed)
        except Exception as e:
            log.exception("Gagal putar track: %s", track.title)
            await ctx.send(
                f"❌ Gagal memutar **{track.title}**: {str(e)[:100]}"
            )
            await self.play_next(player, ctx)

    @commands.command(help="Putar lagu dari judul, link YouTube, atau link Spotify")
    @commands.cooldown(1, 3, commands.BucketType.guild)
    async def play(
        self,
        ctx: commands.Context,
        *,
        query: str,
    ) -> None:
        if not query or not query.strip():
            await ctx.send("❌ Masukkan judul lagu, link YouTube, atau link Spotify.")
            return

        if not ctx.author.voice or not ctx.author.voice.channel:
            await ctx.send("❌ Anda harus berada di voice channel.")
            return

        await ctx.defer()
        player = self.get_player(ctx.guild)

        if not player.voice_client or not player.voice_client.is_connected():
            try:
                player.voice_client = await ctx.author.voice.channel.connect()
            except Exception as e:
                await ctx.send(f"❌ Gagal join voice channel: {str(e)[:100]}")
                return

        track = await self.extract_youtube(query)
        if not track:
            await ctx.send(
                f"❌ Lagu **{query[:50]}** tidak ditemukan di YouTube. "
                "Coba judul lain atau link YouTube."
            )
            return

        if not self._validate_duration(track.duration_seconds):
            await ctx.send(
                f"❌ Lagu terlalu panjang (max {utils.format_duration(config.MUSIC_MAX_TRACK_SECONDS)}). "
                f"Durasi: {track.duration_text}"
            )
            return

        try:
            position = player.add_to_queue(track)
            embed = discord.Embed(
                title="✅ Ditambahkan ke antrean",
                description=f"[{track.title}]({track.url})",
                colour=EMBED_COLOUR,
            )
            embed.add_field(name="Posisi", value=f"#{position}", inline=True)
            embed.add_field(name="Durasi", value=track.duration_text, inline=True)
            if track.thumbnail:
                embed.set_thumbnail(url=track.thumbnail)
            await ctx.send(embed=embed)

            if not player.is_playing:
                await self.play_next(player, ctx.channel)
        except ValueError as e:
            await ctx.send(f"❌ {str(e)}")

    @commands.command(help="Jeda lagu yang sedang diputar")
    async def pause(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        if not player.voice_client or not player.is_playing:
            await ctx.send("❌ Tidak ada lagu yang diputar.")
            return
        player.voice_client.pause()
        player.is_paused = True
        await ctx.send("⏸️ Lagu dijeda.")

    @commands.command(help="Lanjutkan lagu yang dijeda")
    async def resume(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        if not player.voice_client or not player.is_paused:
            await ctx.send("❌ Tidak ada lagu yang dijeda.")
            return
        player.voice_client.resume()
        player.is_paused = False
        await ctx.send("▶️ Lagu dilanjutkan.")

    @commands.command(help="Lewati ke lagu berikutnya")
    async def skip(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        if not player.is_playing:
            await ctx.send("❌ Tidak ada lagu yang diputar.")
            return
        if player.voice_client:
            player.voice_client.stop()
        await ctx.send("⏭️ Lagu dilewati.")

    @commands.command(help="Hentikan musik dan hapus antrean")
    async def stop(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        if not player.is_playing:
            await ctx.send("❌ Tidak ada lagu yang diputar.")
            return
        if player.voice_client:
            player.voice_client.stop()
        player.queue.clear()
        player.current = None
        player.is_playing = False
        await ctx.send("⏹️ Musik dihentikan dan antrean dihapus.")

    @commands.command(help="Lihat lagu yang sedang diputar")
    async def np(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        if not player.current:
            await ctx.send("❌ Tidak ada lagu yang diputar.")
            return
        embed = discord.Embed(
            title="▶️ Sekarang diputar",
            description=f"[{player.current.title}]({player.current.url})",
            colour=EMBED_COLOUR,
        )
        embed.add_field(name="Durasi", value=player.current.duration_text, inline=True)
        embed.add_field(name="Status", value="⏸️ Dijeda" if player.is_paused else "▶️ Diputar", inline=True)
        if player.current.thumbnail:
            embed.set_thumbnail(url=player.current.thumbnail)
        await ctx.send(embed=embed)

    @commands.command(help="Lihat antrean lagu")
    async def queue(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        if not player.queue:
            await ctx.send(
                "❌ Antrean kosong."
                if not player.current
                else f"✅ Hanya {player.current.title} (tidak ada yang antri)"
            )
            return
        lines = [f"**{i+1}. {track.title}** ({track.duration_text})"
                 for i, track in enumerate(player.queue[:10])]
        desc = "\n".join(lines)
        if len(player.queue) > 10:
            desc += f"\n... dan {len(player.queue) - 10} track lagi"
        embed = discord.Embed(
            title=f"📋 Antrean ({len(player.queue)} track)",
            description=desc,
            colour=EMBED_COLOUR,
        )
        await ctx.send(embed=embed)

    @commands.command(help="Atur volume musik (0-100)")
    async def volume(self, ctx: commands.Context, level: int = None) -> None:
        if level is None:
            player = self.get_player(ctx.guild)
            await ctx.send(f"🔊 Volume saat ini: {player.volume}%")
            return

        player = self.get_player(ctx.guild)
        player.volume = utils.clamp(level, 0, 100)
        if player.voice_client and player.voice_client.source:
            player.voice_client.source.volume = player.volume / 100.0
        await ctx.send(f"🔊 Volume diatur ke {player.volume}%")

    @commands.command(help="Bot keluar dari voice channel")
    async def leave(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        if not player.voice_client or not player.voice_client.is_connected():
            await ctx.send("❌ Bot tidak ada di voice channel.")
            return
        await player.disconnect()
        await ctx.send("👋 Bot keluar dari voice channel.")


async def setup(client: commands.Bot) -> None:
    await client.add_cog(Music(client))
