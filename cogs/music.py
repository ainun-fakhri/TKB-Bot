"""Command musik: putar lagu dari YouTube, SoundCloud, Spotify dengan fallback."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import aiohttp
import discord
from discord.ext import commands
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

import config
import utils

log = logging.getLogger("tkb-bot.music")

YDL_BASE_OPTIONS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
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
    playback_token: int = 0

    def add_to_queue(self, track: Track) -> int:
        """Tambah track ke antrean, kembalikan posisi."""
        if len(self.queue) >= config.MUSIC_MAX_QUEUE:
            raise ValueError(
                f"Antrean penuh ({config.MUSIC_MAX_QUEUE} track). "
                "Tunggu track selesai atau gunakan `>skip`."
            )
        self.queue.append(track)
        return len(self.queue)

    def next_playback_token(self) -> int:
        """Tandai playback baru dan batalkan callback playback lama."""
        self.playback_token += 1
        return self.playback_token

    async def disconnect(self) -> None:
        """Putuskan voice dan bersihkan state."""
        self.next_playback_token()
        self.cancel_idle_disconnect()
        if self.voice_client and self.voice_client.is_connected():
            await self.voice_client.disconnect()
        self.voice_client = None
        self.current = None
        self.is_playing = False
        self.is_paused = False
        self.queue.clear()

    def cancel_idle_disconnect(self) -> None:
        """Batalkan jadwal idle disconnect yang sedang berjalan."""
        if self.idle_task and not self.idle_task.done():
            self.idle_task.cancel()
        self.idle_task = None

    def schedule_idle_disconnect(self) -> None:
        """Jadwalkan disconnect otomatis jika tidak ada yang bermain."""
        self.cancel_idle_disconnect()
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

    async def _extract(
        self,
        query: str,
        default_search: str,
        source: str,
    ) -> Optional[Track]:
        """Ekstrak track dari satu sumber memakai yt-dlp."""
        options = {**YDL_BASE_OPTIONS, "default_search": default_search}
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

        stream_url = entry.get("url")
        if not isinstance(stream_url, str) or not stream_url:
            log.warning("Hasil %s tidak punya URL stream: %s", source, query)
            return None

        try:
            duration = int(entry.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0

        return Track(
            title=str(entry.get("title") or "Unknown"),
            url=stream_url,
            duration_seconds=duration,
            uploader=str(entry.get("uploader") or source),
            thumbnail=str(entry.get("thumbnail") or ""),
        )

    async def extract_youtube(self, query: str) -> Optional[Track]:
        """Ekstrak track dari YouTube via yt-dlp."""
        return await self._extract(query, "ytsearch", "YouTube")

    async def extract_soundcloud(self, query: str) -> Optional[Track]:
        """Ekstrak track dari SoundCloud via yt-dlp."""
        return await self._extract(query, "scsearch", "SoundCloud")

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

    async def play_next(
        self,
        player: MusicPlayer,
        channel: discord.TextChannel,
    ) -> None:
        """Putar track berikutnya dari antrean."""
        if not player.queue:
            player.is_playing = False
            player.is_paused = False
            player.current = None
            player.schedule_idle_disconnect()
            return

        player.cancel_idle_disconnect()
        track = player.queue.pop(0)

        if not player.voice_client or not player.voice_client.is_connected():
            player.is_playing = False
            await channel.send("❌ Bot terputus dari voice channel.")
            return

        token = player.next_playback_token()
        player.current = track

        try:
            source = discord.FFmpegPCMAudio(
                track.url,
                before_options=(
                    "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5"
                ),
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
                try:
                    asyncio.run_coroutine_threadsafe(
                        self._on_track_finished(player, token, channel),
                        self.client.loop,
                    )
                except RuntimeError:
                    log.debug("Event loop sudah berhenti; abaikan callback playback")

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
            await channel.send(embed=embed)
        except Exception as e:
            log.exception("Gagal putar track: %s", track.title)
            await channel.send(
                f"❌ Gagal memutar **{track.title}**: {str(e)[:100]}"
            )
            player.is_playing = False
            player.current = None
            await self.play_next(player, channel)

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

        if not player.voice_client or not player.voice_client.is_connected():
            try:
                player.voice_client = await ctx.author.voice.channel.connect()
            except Exception as e:
                await ctx.send(f"❌ Gagal join voice channel: {str(e)[:100]}")
                return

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
            position = player.add_to_queue(track)
        except ValueError as e:
            await ctx.send(f"❌ {str(e)}")
            return

        if player.is_playing or player.is_paused:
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
            return

        await self.play_next(player, ctx.channel)

    @commands.command(help="Jeda lagu yang sedang diputar")
    async def pause(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        if not player.voice_client or not player.is_playing or player.is_paused:
            await ctx.send("❌ Tidak ada lagu yang sedang diputar.")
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
        if not (player.is_playing or player.is_paused):
            await ctx.send("❌ Tidak ada lagu yang diputar.")
            return

        player.next_playback_token()
        if player.voice_client:
            player.voice_client.stop()
        player.current = None
        player.is_playing = False
        player.is_paused = False
        await ctx.send("⏭️ Lagu dilewati.")
        await self.play_next(player, ctx.channel)

    @commands.command(help="Hentikan musik dan hapus antrean")
    async def stop(self, ctx: commands.Context) -> None:
        player = self.get_player(ctx.guild)
        if not (player.is_playing or player.is_paused or player.current):
            await ctx.send("❌ Tidak ada lagu yang diputar.")
            return

        player.next_playback_token()
        if player.voice_client:
            player.voice_client.stop()
        player.queue.clear()
        player.current = None
        player.is_playing = False
        player.is_paused = False
        await ctx.send("⏹️ Musik dihentikan dan antrean dihapus.")
        player.schedule_idle_disconnect()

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
        embed.add_field(
            name="Status",
            value="⏸️ Dijeda" if player.is_paused else "▶️ Diputar",
            inline=True,
        )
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
        lines = [
            f"**{i + 1}. {track.title}** ({track.duration_text})"
            for i, track in enumerate(player.queue[:10])
        ]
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
