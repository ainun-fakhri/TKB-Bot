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
from cogs.music.autoplay import AutoplayMixin
from cogs.music.extraction import ExtractionMixin
from cogs.music.models import MusicPlayer, Track
from cogs.music.playback import PlaybackMixin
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


class Music(ExtractionMixin, AutoplayMixin, VoiceMixin, PlaybackMixin, commands.Cog):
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
