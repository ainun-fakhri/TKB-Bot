"""Package cog musik: YouTube, Spotify, dan SoundCloud dengan fallback."""

from __future__ import annotations

import discord
from discord.ext import commands
from yt_dlp import YoutubeDL

from cogs._music_queue_view import MusicQueueView
from cogs.music.autoplay import autoplay_candidates
from cogs.music.cog import Music
from cogs.music.models import MusicPlayer, Track
from cogs.music.skip_vote import SkipVoteView
from cogs.music.tracks import (
    EMBED_COLOUR,
    YDL_BASE_OPTIONS,
    first_entry,
    track_from_entry,
    track_from_flat_entry,
    track_from_spotify_metadata,
)

__all__ = [
    "EMBED_COLOUR",
    "Music",
    "MusicPlayer",
    "MusicQueueView",
    "SkipVoteView",
    "Track",
    "YDL_BASE_OPTIONS",
    "YoutubeDL",
    "autoplay_candidates",
    "discord",
    "first_entry",
    "track_from_entry",
    "track_from_flat_entry",
    "track_from_spotify_metadata",
]


async def setup(client: commands.Bot) -> None:
    await client.add_cog(Music(client))
