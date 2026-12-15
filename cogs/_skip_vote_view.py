"""Tampilan vote skip untuk pemutaran musik."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord

import config
import utils

if TYPE_CHECKING:
    from cogs.music import Music, MusicPlayer, Track

log = logging.getLogger("tkb-bot.music")

EMBED_COLOUR = discord.Color.from_rgb(0, 230, 64)


class SkipVoteView(discord.ui.View):
    """Tombol vote skip dengan perhitungan mayoritas anggota voice."""

    def __init__(
        self,
        *,
        cog: Music,
        player: MusicPlayer,
        track: Track,
        channel: discord.abc.Messageable,
        initial_voter_id: int | None = None,
    ) -> None:
        super().__init__(timeout=config.MUSIC_SKIP_VOTE_TIMEOUT_SECONDS)
        self.cog = cog
        self.player = player
        self.track = track
        self.channel = channel
        self.votes: set[int] = {initial_voter_id} if initial_voter_id is not None else set()
        self.message: discord.Message | None = None
        self.closed = False

    def attach_message(self, message: discord.Message) -> None:
        self.message = message

    def human_member_ids(self) -> set[int]:
        """Kembalikan ID anggota manusia di voice channel bot."""
        voice_client = self.player.voice_client
        if voice_client is None or voice_client.channel is None:
            return set()
        return {
            member.id
            for member in voice_client.channel.members
            if not member.bot
        }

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
            title="⏭️ Vote Skip",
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

    @discord.ui.button(label="⏭️ Vote Skip", style=discord.ButtonStyle.secondary)
    async def vote_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await self.cog._handle_skip_vote_interaction(self, interaction)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.bot:
            return False
        voice_client = self.player.voice_client
        channel = voice_client.channel if voice_client is not None else None
        members = channel.members if channel is not None else []
        if interaction.user.id not in {member.id for member in members}:
            await interaction.response.send_message(
                "Kamu harus berada di voice channel yang sama untuk ikut vote skip.",
                ephemeral=True,
            )
            return False
        return True
