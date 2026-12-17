"""Command musik: putar lagu dari YouTube, SoundCloud, Spotify dengan fallback."""

from __future__ import annotations

import logging
from typing import Optional

import aiohttp
import discord
from discord.ext import commands

import config
from cogs.music.autoplay import AutoplayMixin
from cogs.music.extraction import ExtractionMixin
from cogs.music.models import MusicPlayer
from cogs.music.playback import PlaybackMixin
from cogs.music.queue import QueueMixin
from cogs.music.skip_vote import SkipVoteMixin
from cogs.music.voice import VoiceMixin

log = logging.getLogger("tkb-bot.music")


class Music(
    ExtractionMixin,
    AutoplayMixin,
    VoiceMixin,
    PlaybackMixin,
    SkipVoteMixin,
    QueueMixin,
    commands.Cog,
):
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

    async def _require_same_voice(
        self,
        ctx: commands.Context,
        player: MusicPlayer,
    ) -> bool:
        """Pastikan pengguna berada di voice channel yang sama dengan bot."""
        if ctx.guild is None:
            await ctx.send("\u274c Command musik hanya bisa dipakai di server.")
            return False

        author_voice = getattr(ctx.author, "voice", None)
        author_channel = getattr(author_voice, "channel", None)
        if author_channel is None:
            await ctx.send(
                "\u274c Anda harus berada di voice channel yang sama dengan bot."
            )
            return False

        bot_channel = player.voice_client.channel if player.voice_client else None
        if bot_channel is None:
            await ctx.send("\u274c Bot tidak ada di voice channel.")
            return False
        if author_channel.id != bot_channel.id:
            await ctx.send(
                "\u274c Anda harus berada di voice channel yang sama dengan bot."
            )
            return False
        return True

