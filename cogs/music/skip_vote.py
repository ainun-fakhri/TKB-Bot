"""Vote skip, command skip, dan forceskip."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord
from discord.ext import commands

import config
import utils
from cogs.music.models import MusicPlayer, Track
from cogs.music.tracks import EMBED_COLOUR

if TYPE_CHECKING:
    from cogs.music.cog import Music

log = logging.getLogger("tkb-bot.music")


class SkipVoteView(discord.ui.View):
    """Tombol vote skip dengan perhitungan mayoritas anggota voice."""

    def __init__(
        self,
        *,
        cog: Music,
        player: MusicPlayer,
        track: Track,
        channel: discord.abc.Messageable | commands.Context,
        initial_voter_id: int | None = None,
    ) -> None:
        super().__init__(timeout=config.MUSIC_SKIP_VOTE_TIMEOUT_SECONDS)
        self.cog = cog
        self.player = player
        self.track = track
        self.channel = channel
        self.votes: set[int] = (
            {initial_voter_id} if initial_voter_id is not None else set()
        )
        self.message: discord.Message | None = None
        self.closed = False

    def attach_message(self, message: discord.Message) -> None:
        self.message = message

    def human_member_ids(self) -> set[int]:
        """Kembalikan ID anggota manusia di voice channel bot."""
        voice_client = self.player.voice_client
        if voice_client is None or voice_client.channel is None:
            return set()
        return {member.id for member in voice_client.channel.members if not member.bot}

    def required_votes(self) -> int:
        return utils.required_skip_votes(len(self.human_member_ids()))

    def is_passed(self) -> bool:
        return len(self.votes) >= self.required_votes()

    @property
    def vote_count(self) -> int:
        return len(self.votes)

    def add_vote(self, user_id: int) -> bool:
        """Tambahkan vote; kembalikan True bila vote baru ditambahkan."""
        if user_id in self.votes:
            return False
        self.votes.add(user_id)
        return True

    def toggle_vote(self, user_id: int) -> bool:
        """Tambah atau hapus vote; kembalikan True bila vote sekarang aktif."""
        if user_id in self.votes:
            self.votes.remove(user_id)
            return False
        self.votes.add(user_id)
        return True

    def prune(self, human_ids: set[int]) -> None:
        """Buang vote dari anggota yang sudah tidak ada di voice channel."""
        self.votes &= human_ids

    def build_embed(self, note: str = "") -> discord.Embed:
        embed = discord.Embed(
            title="\u23ed\ufe0f Vote Skip",
            description=f"[{self.track.title}]({self.track.display_url})",
            colour=EMBED_COLOUR,
        )
        embed.add_field(name="Vote", value=f"{self.vote_count}/{self.required_votes()}")
        embed.add_field(
            name="Anggota voice",
            value=f"{len(self.human_member_ids())} manusia",
        )
        if note:
            embed.add_field(name="Status", value=note, inline=False)
        else:
            embed.set_footer(
                text=f"Vote berlaku {config.MUSIC_SKIP_VOTE_TIMEOUT_SECONDS} detik."
            )
        return embed

    def disable(self) -> None:
        """Nonaktifkan view dan lepaskan referensi dari player bila masih aktif."""
        self.closed = True
        for child in self.children:
            child.disabled = True
        self.stop()
        if getattr(self.player, "skip_vote", None) is self:
            self.player.skip_vote = None

    async def close(self, note: str) -> None:
        """Tutup vote, nonaktifkan tombol, dan perbarui pesan."""
        self.disable()
        if self.message is None:
            return
        try:
            await self.message.edit(embed=self.build_embed(note), view=self)
        except discord.HTTPException:
            log.exception("Gagal memperbarui pesan vote skip")

    async def on_timeout(self) -> None:
        await self.close("⏰ Vote kedaluwarsa.")

    @discord.ui.button(
        label="\u23ed\ufe0f Vote Skip", style=discord.ButtonStyle.secondary
    )
    async def vote_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await self.cog._handle_skip_vote_interaction(self, interaction)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        voice_client = self.player.voice_client
        channel = voice_client.channel if voice_client is not None else None
        members = channel.members if channel is not None else []
        if interaction.user.bot or interaction.user.id not in {
            member.id for member in members
        }:
            await interaction.response.send_message(
                "Kamu harus berada di voice channel yang sama untuk ikut vote skip.",
                ephemeral=True,
            )
            return False
        return True


class SkipVoteMixin:
    """Logika vote skip serta command skip dan forceskip."""

    def _has_active_track(self, player: MusicPlayer) -> bool:
        """True jika ada track sedang diputar, dijeda, disiapkan, atau antrean."""
        return bool(
            player.is_playing or player.is_paused or player.current or player.preparing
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
        channel: discord.abc.Messageable | commands.Context,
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
                await channel.send("\u23ed\ufe0f Lagu dilewati.")
            return

        player.next_playback_token()
        if player.voice_client:
            player.voice_client.stop()
        player.current = None
        player.is_playing = False
        player.is_paused = False
        if announce:
            await channel.send("\u23ed\ufe0f Lagu dilewati.")
        await self.play_next(player, channel)

    async def _submit_skip_vote(
        self,
        player: MusicPlayer,
        track: Track,
        channel: discord.abc.Messageable | commands.Context,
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
                cog=self,
                player=player,
                track=track,
                channel=channel,
                initial_voter_id=user_id,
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
            await vote.message.edit(embed=vote.build_embed(), view=vote)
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
                "\u274c Vote sudah ditutup atau lagu berganti.",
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

    @commands.hybrid_command(help="Lewati ke lagu berikutnya")
    async def skip(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await ctx.send("\u274c Command musik hanya bisa dipakai di server.")
            return
        player = self.get_player(ctx.guild)
        player.refresh_state()

        if not self._has_active_track(player):
            await ctx.send("\u274c Tidak ada lagu yang diputar.")
            return

        if not await self._require_same_voice(ctx, player):
            return

        track = player.preparing or player.current
        if not track:
            await ctx.send("\u274c Tidak ada lagu yang diputar.")
            return

        # Jika pemutat atau pemutat tidak hadir: skip langsung
        if ctx.author.id == track.requester_id or not self._requester_present(
            player, track
        ):
            await self._perform_skip(player, ctx)
        else:
            # Selain itu: vote
            await self._submit_skip_vote(player, track, ctx, ctx.author.id)

    def _is_admin_or_owner(self, ctx: commands.Context) -> bool:
        """True jika pengguna adalah admin atau owner server."""
        permissions = getattr(ctx.author, "guild_permissions", None)
        return bool(
            getattr(permissions, "administrator", False)
            or getattr(ctx.guild, "owner_id", None) == ctx.author.id
        )

    @commands.hybrid_command(
        help="Lewati lagu segera tanpa vote (admin/owner)",
        aliases=["fs"],
    )
    async def forceskip(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await ctx.send("\u274c Command musik hanya bisa dipakai di server.")
            return
        if not self._is_admin_or_owner(ctx):
            await ctx.send("\u274c Command ini hanya untuk admin atau owner server.")
            return

        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not self._has_active_track(player):
            await ctx.send("\u274c Tidak ada lagu yang diputar.")
            return

        await self._perform_skip(player, ctx)
