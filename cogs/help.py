"""Command bantuan: daftar command per kategori dan detail satu command."""

from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

import config
import utils

log = logging.getLogger("tkb-bot.help")

THUMBNAIL_URL = (
    "https://cdn.discordapp.com/attachments/887546857180516359/921423025218420836/"
    "LOGO_CE_tok.png"
)
EMBED_COLOUR = discord.Color.from_rgb(0, 230, 64)


class HelpCategorySelect(discord.ui.Select):
    """Dropdown untuk memilih kategori help."""

    def __init__(
        self,
        *,
        cog: Help,
        author_id: int,
        groups: tuple[utils.HelpGroup, ...],
        all_entries_count: int,
        prefix: str,
    ) -> None:
        # Create options from groups
        options = [
            discord.SelectOption(
                label=group.category,
                value=group.category,
                description=f"{len(group.entries)} command",
            )
            for group in groups
        ]
        super().__init__(
            placeholder="Pilih kategori...",
            options=options,
            min_values=1,
            max_values=1,
        )
        self.cog = cog
        self.author_id = author_id
        self.groups = {group.category: group for group in groups}
        self.all_entries_count = all_entries_count
        self.prefix = prefix
        self.message: discord.Message | None = None
        self.current_category: str | None = None
        self.current_page: int = 0

    def attach_message(self, message: discord.Message) -> None:
        self.message = message

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                f"Command ini bukan milik Anda. Jalankan `{self.prefix}help` sendiri.",
                ephemeral=True,
            )
            return

        self.current_category = self.values[0]
        self.current_page = 0

        group = self.groups[self.current_category]
        pages = utils.build_help_pages((group,), config.HELP_PAGE_SIZE)

        if not pages:
            await interaction.response.send_message(
                "Tidak ada command di kategori ini.",
                ephemeral=True,
            )
            return

        embed = build_overview_embed(
            pages[0],
            page_index=0,
            page_count=len(pages),
            command_count=len(group.entries),
            prefix=self.prefix,
        )

        view = HelpCategoryView(
            cog=self.cog,
            author_id=self.author_id,
            pages=pages,
            prefix=self.prefix,
            category_select=self,
        )
        self.cog.register_view(view)

        try:
            await interaction.response.edit_message(embed=embed, view=view)
        except discord.HTTPException:
            log.exception("Gagal menampilkan kategori help")


class HelpCategoryView(discord.ui.View):
    """Navigasi halaman help untuk kategori yang dipilih."""

    def __init__(
        self,
        *,
        cog: Help,
        author_id: int,
        pages: tuple[utils.HelpPage, ...],
        prefix: str,
        category_select: HelpCategorySelect,
    ) -> None:
        super().__init__(timeout=config.HELP_VIEW_TIMEOUT_SECONDS)
        self.cog = cog
        self.author_id = author_id
        self.pages = pages
        self.prefix = prefix
        self.category_select = category_select
        self.page = 0
        self.message: discord.Message | None = None
        self.add_item(category_select)
        self._sync_buttons()

    def attach_message(self, message: discord.Message) -> None:
        self.message = message

    async def _show(self, interaction: discord.Interaction) -> None:
        self._sync_buttons()
        embed = build_overview_embed(
            self.pages[self.page],
            page_index=self.page,
            page_count=len(self.pages),
            command_count=len(self.pages[self.page].entries),
            prefix=self.prefix,
        )
        try:
            await interaction.response.edit_message(embed=embed, view=self)
        except discord.HTTPException:
            log.exception("Gagal memperbarui halaman help")

    def _sync_buttons(self) -> None:
        self.previous.disabled = self.page <= 0
        self.next.disabled = self.page >= len(self.pages) - 1

    @discord.ui.button(label="◀\ufe0f Sebelumnya", style=discord.ButtonStyle.secondary)
    async def previous(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        self.page = max(0, self.page - 1)
        await self._show(interaction)

    @discord.ui.button(label="Berikutnya ▶\ufe0f", style=discord.ButtonStyle.secondary)
    async def next(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        self.page = min(len(self.pages) - 1, self.page + 1)
        await self._show(interaction)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                f"Command ini bukan milik Anda. Jalankan `{self.prefix}help` sendiri.",
                ephemeral=True,
            )
            return False
        return True

    async def on_timeout(self) -> None:
        self.cog.forget_view(self)
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


class HelpOverviewView(discord.ui.View):
    """Tampilan awal help dengan dropdown untuk memilih kategori."""

    def __init__(
        self,
        *,
        cog: Help,
        author_id: int,
        groups: tuple[utils.HelpGroup, ...],
        all_entries_count: int,
        prefix: str,
    ) -> None:
        super().__init__(timeout=config.HELP_VIEW_TIMEOUT_SECONDS)
        self.cog = cog
        self.author_id = author_id
        self.message: discord.Message | None = None

        select = HelpCategorySelect(
            cog=cog,
            author_id=author_id,
            groups=groups,
            all_entries_count=all_entries_count,
            prefix=prefix,
        )
        self.add_item(select)

    def attach_message(self, message: discord.Message) -> None:
        self.message = message

    async def on_timeout(self) -> None:
        self.cog.forget_view(self)
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


def build_overview_embed(
    page: utils.HelpPage,
    *,
    page_index: int,
    page_count: int,
    command_count: int,
    prefix: str,
) -> discord.Embed:
    """Susun embed satu halaman daftar command."""
    title = f"\U0001f4d6 Daftar Command — {page.category}"
    if page.parts > 1:
        title += f" ({page.part}/{page.parts})"

    embed = discord.Embed(
        title=title,
        description=f"Prefix: `{prefix}` • {command_count} command",
        colour=EMBED_COLOUR,
    )
    for entry in page.entries:
        value = utils.truncate_text(entry.description)
        if entry.aliases:
            value += f"\nAlias: {utils.format_aliases(prefix, entry.aliases)}"
        embed.add_field(name=entry.label, value=value, inline=False)

    embed.set_thumbnail(url=THUMBNAIL_URL)
    embed.set_footer(
        text=(
            f"Halaman {page_index + 1}/{page_count} • "
            f"{prefix}help <command> untuk detail"
        )
    )
    return embed


def build_detail_embed(entry: utils.HelpEntry, prefix: str) -> discord.Embed:
    """Susun embed detail untuk satu command."""
    title = entry.name + (" (NSFW)" if entry.is_nsfw else "")
    embed = discord.Embed(
        title=title,
        description=entry.description,
        colour=EMBED_COLOUR,
    )
    embed.add_field(name="Penggunaan", value=f"`{entry.usage}`", inline=True)
    embed.add_field(
        name="Alias",
        value=utils.format_aliases(prefix, entry.aliases),
        inline=True,
    )
    embed.add_field(name="Kategori", value=entry.category, inline=True)
    if entry.is_nsfw:
        embed.add_field(
            name="Catatan",
            value="Hanya bisa dijalankan di channel bertanda NSFW.",
            inline=False,
        )
    embed.set_thumbnail(url=THUMBNAIL_URL)
    embed.set_footer(text=f"Prefix {prefix} • {prefix}help untuk daftar command")
    return embed


class HelpView(discord.ui.View):
    """Navigasi halaman help; hanya pemanggil command yang boleh memakai."""

    def __init__(
        self,
        *,
        cog: Help,
        author_id: int,
        pages: tuple[utils.HelpPage, ...],
        command_count: int,
        prefix: str,
    ) -> None:
        super().__init__(timeout=config.HELP_VIEW_TIMEOUT_SECONDS)
        self.cog = cog
        self.author_id = author_id
        self.pages = pages
        self.command_count = command_count
        self.prefix = prefix
        self.page = 0
        self.message: discord.Message | None = None
        self._sync_buttons()

    def attach_message(self, message: discord.Message) -> None:
        self.message = message

    async def _show(self, interaction: discord.Interaction) -> None:
        self._sync_buttons()
        embed = build_overview_embed(
            self.pages[self.page],
            page_index=self.page,
            page_count=len(self.pages),
            command_count=self.command_count,
            prefix=self.prefix,
        )
        try:
            await interaction.response.edit_message(embed=embed, view=self)
        except discord.HTTPException:
            log.exception("Gagal memperbarui halaman help")

    def _sync_buttons(self) -> None:
        self.previous.disabled = self.page <= 0
        self.next.disabled = self.page >= len(self.pages) - 1

    @discord.ui.button(label="Sebelumnya", style=discord.ButtonStyle.secondary)
    async def previous(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        self.page = max(0, self.page - 1)
        await self._show(interaction)

    @discord.ui.button(label="Berikutnya", style=discord.ButtonStyle.secondary)
    async def next(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        self.page = min(len(self.pages) - 1, self.page + 1)
        await self._show(interaction)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                f"Command ini bukan milik Anda. Jalankan `{self.prefix}help` sendiri.",
                ephemeral=True,
            )
            return False
        return True

    async def on_timeout(self) -> None:
        self.cog.forget_view(self)
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


class Help(commands.Cog):
    """Command bantuan untuk melihat daftar dan detail command bot."""

    def __init__(self, client: commands.Bot) -> None:
        self.client = client
        self.views: set[HelpView] = set()

    async def cog_unload(self) -> None:
        for view in list(self.views):
            view.stop()
        self.views.clear()

    def register_view(self, view: HelpView) -> None:
        self.views.add(view)

    def forget_view(self, view: HelpView) -> None:
        self.views.discard(view)

    def build_entries(self, prefix: str) -> tuple[utils.HelpEntry, ...]:
        """Ubah command yang terdaftar menjadi entri help yang siap ditampilkan."""
        entries: list[utils.HelpEntry] = []
        for command in self.client.commands:
            if command.hidden or not command.enabled:
                continue
            cog_name = command.cog_name
            entries.append(
                utils.HelpEntry(
                    name=command.name,
                    description=command.short_doc or "Tidak ada deskripsi",
                    usage=utils.format_command_usage(
                        prefix,
                        command.name,
                        command.signature,
                    ),
                    aliases=tuple(command.aliases),
                    category=config.HELP_CATEGORY_NAMES.get(
                        cog_name,
                        cog_name or "Umum",
                    ),
                    is_nsfw=cog_name == "Nsfw",
                )
            )
        return tuple(entries)

    async def send_detail(
        self,
        ctx: commands.Context,
        query: str,
        entries: tuple[utils.HelpEntry, ...],
        prefix: str,
    ) -> None:
        """Kirim detail satu command, atau saran bila namanya tidak dikenal."""
        entry, suggestions = utils.resolve_help_entry(
            query,
            entries,
            prefixes=(prefix, config.PREFIX),
        )
        if entry is not None:
            await ctx.send(embed=build_detail_embed(entry, prefix))
            return

        if suggestions:
            hint = (
                " Mungkin maksud Anda: "
                + ", ".join(f"`{prefix}{name}`" for name in suggestions)
                + "?"
            )
        else:
            hint = f" Jalankan `{prefix}help` untuk melihat daftar command."
        await ctx.send(f"Command `{query}` tidak ditemukan.{hint}")

    @commands.hybrid_command(help="Menampilkan daftar command atau detail satu command")
    @app_commands.describe(name="Nama command yang ingin dilihat detailnya")
    async def help(
        self,
        ctx: commands.Context,
        *,
        name: str | None = None,
    ) -> None:
        prefix = (
            config.PREFIX
            if ctx.interaction is not None
            else (ctx.prefix or config.PREFIX)
        )
        entries = self.build_entries(prefix)

        query = (name or "").strip()
        if query:
            await self.send_detail(ctx, query, entries, prefix)
            return

        groups = utils.group_help_entries(entries, config.HELP_CATEGORY_ORDER)
        if not groups:
            await ctx.send("Belum ada command yang bisa ditampilkan.")
            return

        # Tampilkan dropdown untuk memilih kategori
        view = HelpOverviewView(
            cog=self,
            author_id=ctx.author.id,
            groups=groups,
            all_entries_count=len(entries),
            prefix=prefix,
        )
        self.register_view(view)

        # Embed awal menunjukkan instruksi memilih kategori
        embed = discord.Embed(
            title="\U0001f4d6 Daftar Command",
            description=(
                f"Gunakan dropdown di bawah untuk memilih kategori.\n"
                f"Atau ketik `{prefix}help <command>` atau `/help` untuk detail "
                "satu command."
            ),
            colour=EMBED_COLOUR,
        )
        embed.set_thumbnail(url=THUMBNAIL_URL)
        embed.set_footer(text=f"Prefix {prefix} • {len(entries)} command total")

        message = await ctx.send(embed=embed, view=view)
        view.attach_message(message)


async def setup(client: commands.Bot) -> None:
    await client.add_cog(Help(client))
