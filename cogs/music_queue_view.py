"""Tampilan antrean musik dengan pagination."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord

import config

if TYPE_CHECKING:
    from cogs.music import MusicPlayer

log = logging.getLogger("tkb-bot.music")

QUEUE_PAGE_SIZE = 10
EMBED_COLOUR = discord.Color.from_rgb(0, 230, 64)


class MusicQueueView(discord.ui.View):
    """Navigasi halaman antrean musik dengan 4 tombol."""
    
    def __init__(
        self,
        *,
        author_id: int,
        player: MusicPlayer,
        prefix: str,
    ) -> None:
        super().__init__(timeout=config.HELP_VIEW_TIMEOUT_SECONDS)
        self.author_id = author_id
        self.player = player
        self.prefix = prefix
        self.page = 0
        self.message: discord.Message | None = None
        self._sync_buttons()
    
    def attach_message(self, message: discord.Message) -> None:
        self.message = message
    
    def _get_total_pages(self) -> int:
        """Hitung total halaman berdasarkan panjang antrean."""
        if not self.player.queue:
            return 1
        return (len(self.player.queue) + QUEUE_PAGE_SIZE - 1) // QUEUE_PAGE_SIZE
    
    def _build_queue_embed(self) -> discord.Embed:
        """Buat embed antrean untuk halaman saat ini."""
        total_pages = self._get_total_pages()
        start_idx = self.page * QUEUE_PAGE_SIZE
        end_idx = start_idx + QUEUE_PAGE_SIZE
        
        tracks = self.player.queue[start_idx:end_idx]
        
        lines = []
        for i, track in enumerate(tracks, start=start_idx + 1):
            lines.append(
                f"{i}. {track.title} - {track.uploader} ({track.duration_text})"
            )
        
        description = "\n".join(lines) if lines else "(kosong)"
        
        embed = discord.Embed(
            title=f"📋 Antrean ({len(self.player.queue)} track)",
            description=description,
            colour=EMBED_COLOUR,
        )
        embed.set_footer(
            text=f"Halaman {self.page + 1}/{total_pages}"
        )
        return embed
    
    def _sync_buttons(self) -> None:
        """Update status tombol berdasarkan posisi halaman."""
        total_pages = self._get_total_pages()
        self.first.disabled = self.page == 0
        self.previous.disabled = self.page == 0
        self.next.disabled = self.page >= total_pages - 1
        self.last.disabled = self.page >= total_pages - 1
    
    async def _show(self, interaction: discord.Interaction) -> None:
        """Update embed dan button di pesan."""
        self._sync_buttons()
        embed = self._build_queue_embed()
        try:
            await interaction.response.edit_message(embed=embed, view=self)
        except discord.HTTPException:
            log.exception("Gagal memperbarui halaman antrean")
    
    @discord.ui.button(label="⏪", style=discord.ButtonStyle.secondary)
    async def first(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        self.page = 0
        await self._show(interaction)
    
    @discord.ui.button(label="◀️", style=discord.ButtonStyle.secondary)
    async def previous(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        self.page = max(0, self.page - 1)
        await self._show(interaction)
    
    @discord.ui.button(label="▶️", style=discord.ButtonStyle.secondary)
    async def next(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        total_pages = self._get_total_pages()
        self.page = min(total_pages - 1, self.page + 1)
        await self._show(interaction)
    
    @discord.ui.button(label="⏩", style=discord.ButtonStyle.secondary)
    async def last(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        total_pages = self._get_total_pages()
        self.page = total_pages - 1
        await self._show(interaction)
    
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Antrean ini bukan milik Anda.",
                ephemeral=True,
            )
            return False
        return True
    
    async def on_timeout(self) -> None:
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass
