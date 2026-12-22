"""Tampilan dan command antrean musik."""

from __future__ import annotations

import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import config
import utils
from cogs.music.models import MusicPlayer
from cogs.music.tracks import EMBED_COLOUR

log = logging.getLogger("tkb-bot.music")

QUEUE_PAGE_SIZE = 10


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
        """Hitung total halaman berdasarkan panjang antrean terlihat."""
        visible = self.player.visible_queue()
        if not visible:
            return 1
        return (len(visible) + QUEUE_PAGE_SIZE - 1) // QUEUE_PAGE_SIZE

    def _build_queue_embed(self) -> discord.Embed:
        """Buat embed antrean untuk halaman saat ini."""
        total_pages = self._get_total_pages()
        start_idx = self.page * QUEUE_PAGE_SIZE
        end_idx = start_idx + QUEUE_PAGE_SIZE

        visible = self.player.visible_queue()
        tracks = visible[start_idx:end_idx]

        lines = []
        for i, track in enumerate(tracks, start=start_idx + 1):
            lines.append(
                f"{i}. {track.title} - {track.uploader} ({track.duration_text})"
            )

        description = "\n".join(lines) if lines else "(kosong)"

        embed = discord.Embed(
            title=f"\U0001f4cb Antrean ({len(visible)} track)",
            description=description,
            colour=EMBED_COLOUR,
        )
        embed.set_footer(text=f"Halaman {self.page + 1}/{total_pages}")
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

    @discord.ui.button(label="◀\ufe0f", style=discord.ButtonStyle.secondary)
    async def previous(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        self.page = max(0, self.page - 1)
        await self._show(interaction)

    @discord.ui.button(label="▶\ufe0f", style=discord.ButtonStyle.secondary)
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


class QueueMixin:
    """Command antrean, now playing, shuffle, volume, dan remove."""

    @commands.hybrid_command(help="Lihat lagu yang sedang diputar", aliases=["np"])
    async def nowplaying(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await ctx.send("\u274c Command musik hanya bisa dipakai di server.")
            return
        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not player.current:
            await ctx.send("\u274c Tidak ada lagu yang diputar.")
            return
        embed = discord.Embed(
            title="▶\ufe0f Sekarang diputar",
            description=f"[{player.current.title}]({player.current.display_url})",
            colour=EMBED_COLOUR,
        )
        embed.add_field(name="Durasi", value=player.current.duration_text, inline=True)
        if player.preparing is not None:
            status = "⏳ Menyiapkan"
        elif player.is_paused:
            status = "⏸\ufe0f Dijeda"
        else:
            status = "▶\ufe0f Diputar"
        embed.add_field(name="Status", value=status, inline=True)
        embed.add_field(
            name="Autoplay",
            value="aktif" if player.autoplay else "nonaktif",
            inline=True,
        )
        if player.current.thumbnail:
            embed.set_thumbnail(url=player.current.thumbnail)
        await ctx.send(embed=embed)

    @commands.hybrid_command(help="Lihat antrean lagu", aliases=["q"])
    async def queue(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await ctx.send("\u274c Command musik hanya bisa dipakai di server.")
            return
        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not player.visible_queue():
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
                    "\u274c Antrean kosong."
                    if not player.current
                    else "Tidak ada antrian"
                )
            return

        view = MusicQueueView(
            author_id=ctx.author.id,
            player=player,
            prefix=(
                config.PREFIX
                if ctx.interaction is not None
                else (ctx.prefix or config.PREFIX)
            ),
        )

        embed = view._build_queue_embed()
        message = await ctx.send(embed=embed, view=view)
        view.attach_message(message)

    @commands.hybrid_command(help="Acak urutan antrean lagu")
    async def shuffle(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await ctx.send("\u274c Command musik hanya bisa dipakai di server.")
            return
        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not player.queue:
            await ctx.send("\u274c Antrean kosong.")
            return
        count = player.shuffle_queue()
        if count < 2:
            await ctx.send("\u274c Butuh minimal 2 lagu di antrean untuk diacak.")
            return
        await ctx.send(f"\U0001f500 Antrean diacak ({count} lagu).")

    @commands.hybrid_command(help="Atur volume musik (0-100)", aliases=["vol"])
    @app_commands.describe(
        level="Volume 0-100; kosongkan untuk melihat volume saat ini"
    )
    async def volume(
        self,
        ctx: commands.Context,
        level: Optional[int] = None,
    ) -> None:
        if ctx.guild is None:
            await ctx.send("\u274c Command musik hanya bisa dipakai di server.")
            return
        player = self.get_player(ctx.guild)
        if level is None:
            await ctx.send(f"\U0001f50a Volume saat ini: {player.volume}%")
            return

        player.volume = utils.clamp(level, 0, 100)
        if player.voice_client and player.voice_client.source:
            player.voice_client.source.volume = player.volume / 100.0
        await ctx.send(f"\U0001f50a Volume diatur ke {player.volume}%")

    @commands.hybrid_command(help="Hapus lagu dari antrean berdasarkan nomor")
    @app_commands.describe(position="Nomor lagu di antrean (mulai dari 1)")
    async def remove(
        self,
        ctx: commands.Context,
        position: int,
    ) -> None:
        if ctx.guild is None:
            await ctx.send("\u274c Command musik hanya bisa dipakai di server.")
            return

        player = self.get_player(ctx.guild)
        player.refresh_state()

        visible = player.visible_queue()
        if not visible:
            await ctx.send("\u274c Antrean kosong.")
            return

        # Validasi posisi (user input adalah 1-indexed)
        if position < 1 or position > len(visible):
            await ctx.send(f"\u274c Nomor antrean harus antara 1 dan {len(visible)}.")
            return

        # Convert ke 0-indexed pada antrean terlihat, lalu hapus dari antrean asli
        target = visible[position - 1]
        index = next(
            index for index, track in enumerate(player.queue) if track is target
        )
        removed_track = player.queue.pop(index)

        await ctx.send(
            f"\u2705 Lagu dihapus: **{removed_track.title}** - {removed_track.uploader}"
        )
