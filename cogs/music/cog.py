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
from cogs.music.autoplay import AutoplayMixin
from cogs.music.extraction import ExtractionMixin
from cogs.music.models import MusicPlayer, Track
from cogs.music.playback import PlaybackMixin
from cogs.music.skip_vote import SkipVoteMixin
from cogs.music.voice import VoiceMixin
from cogs.music.tracks import (
    EMBED_COLOUR,
    YDL_BASE_OPTIONS,
    first_entry,
    track_from_entry,
    track_from_flat_entry,
    track_from_spotify_metadata,
)

log = logging.getLogger("tkb-bot.music")


class Music(ExtractionMixin, AutoplayMixin, VoiceMixin, PlaybackMixin, SkipVoteMixin, commands.Cog):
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
