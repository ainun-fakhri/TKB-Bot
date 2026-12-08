# Help dropdown & Music improvements implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add category dropdown to help command and add aliases, queue pagination, and remove command to music feature.

**Architecture:** 
- Help uses a dropdown select menu to filter by category, then shows paginated results with existing navigation buttons.
- Music feature adds command aliases, implements queue display as paginated embed with consistent format (no bold), and adds a remove command for queue management.

**Tech Stack:** discord.py 2.3.2, python-discord UI components (Select, Button)

**Spec:** User request for help dropdown with category filtering and music aliases/pagination/remove.

## Global Constraints

- Format: Use plain text in queue display (no bold markdown)
- Queue pagination: max 10 items per page
- Categories > 5 commands: paginate with ⏪◀️▶️⏩ buttons
- Music aliases: exact as specified (>p, >q, >np, >vol)
- Must support existing help pagination alongside dropdown

---

## Review Focus

1. **Dropdown interaction check** - Dropdown must only respond to the user who triggered help, not others
2. **Queue format consistency** - All queue displays must use "N. title - artist (duration)" without bold
3. **Alias collision** - >np, >p, >q, >vol must not conflict with existing commands or cause ambiguity
4. **Remove index validation** - >remove must properly validate queue position and handle edge cases (1-indexed user input, 0-indexed internal)
5. **State cleanup** - Views and dropdowns must timeout properly and not leak memory on cog unload

---

## Task 1: Help dropdown for category filtering

**Files:**
- Modify: `cogs/help.py:82-160` (HelpView class)
- Modify: `cogs/help.py:231-273` (help command and integration)

**Interfaces:**
- Consumes: `utils.HelpEntry`, `utils.HelpPage`, `utils.HelpGroup`, `utils.build_help_pages`
- Produces: `HelpCategorySelect` (new Select subclass), modified `HelpView` with dropdown logic

**Steps:**

- [ ] **Step 1: Create HelpCategorySelect class**

Add after line 80 in `cogs/help.py`:

```python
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
                f"Command ini bukan milik Anda. "
                f"Jalankan `{self.prefix}help` sendiri.",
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
```

- [ ] **Step 2: Create HelpCategoryView for pagination within selected category**

Add after HelpCategorySelect class:

```python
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
    
    @discord.ui.button(label="◀️ Sebelumnya", style=discord.ButtonStyle.secondary)
    async def previous(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        self.page = max(0, self.page - 1)
        await self._show(interaction)
    
    @discord.ui.button(label="Berikutnya ▶️", style=discord.ButtonStyle.secondary)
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
                f"Command ini bukan milik Anda. "
                f"Jalankan `{self.prefix}help` sendiri.",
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
```

- [ ] **Step 3: Create HelpOverviewView with category dropdown for initial help command**

Replace HelpView class (lines 82-160) with:

```python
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
```

- [ ] **Step 4: Update help command to use new HelpOverviewView with dropdown**

Replace the help command implementation (lines 231-273) to integrate dropdown:

```python
@commands.command(help="Menampilkan daftar command atau detail satu command")
async def help(
    self,
    ctx: commands.Context,
    *,
    name: str | None = None,
) -> None:
    prefix = ctx.prefix or config.PREFIX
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
        title="📖 Daftar Command",
        description=(
            f"Gunakan dropdown di bawah untuk memilih kategori.\n"
            f"Atau ketik `{prefix}help <command>` untuk detail satu command."
        ),
        colour=EMBED_COLOUR,
    )
    embed.set_thumbnail(url=THUMBNAIL_URL)
    embed.set_footer(
        text=f"Prefix {prefix} • {len(entries)} command total"
    )
    
    message = await ctx.send(embed=embed, view=view)
    view.attach_message(message)
```

- [ ] **Step 5: Run tests to verify help dropdown works**

Run: `pytest tests/cogs/test_help.py -v` (or create if doesn't exist)

Expected: Dropdown appears, responds only to author, navigates between pages

- [ ] **Step 6: Commit help feature**

```bash
git add cogs/help.py
git commit -m "feat: add category dropdown to help command"
```

---

## Task 2: Music command aliases

**Files:**
- Modify: `cogs/music.py:856-1083` (command definitions)

**Interfaces:**
- Consumes: Existing command definitions (play, queue, np, volume)
- Produces: Same commands with aliases parameter set

**Steps:**

- [ ] **Step 1: Add aliases to >play command**

Modify line 856:

```python
@commands.command(help="Putar lagu dari judul, link YouTube, atau link Spotify", aliases=["p"])
```

- [ ] **Step 2: Add aliases to >queue command**

Modify line 1033 (find queue command):

```python
@commands.command(help="Lihat antrean lagu", aliases=["q"])
```

- [ ] **Step 3: Add aliases to >np command**

Modify line 1011 (find np command):

```python
@commands.command(help="Lihat lagu yang sedang diputar", aliases=["np"])
```

- [ ] **Step 4: Add aliases to >volume command**

Modify line 1058 (find volume command):

```python
@commands.command(help="Atur volume musik (0-100)", aliases=["vol"])
```

- [ ] **Step 5: Verify aliases work**

Run: `python main.py` and test commands:
- `>p <song>` works like `>play`
- `>q` works like `>queue`
- `>np` works like `>nowplaying`
- `>vol [level]` works like `>volume`

- [ ] **Step 6: Commit aliases**

```bash
git add cogs/music.py
git commit -m "feat: add aliases for music commands (p, q, np, vol)"
```

---

## Task 3: Queue pagination with new embed format

**Files:**
- Create: `cogs/music_queue_view.py` (new file for queue pagination view)
- Modify: `cogs/music.py:1033-1057` (queue command and display)

**Interfaces:**
- Consumes: `MusicPlayer`, `Track`, `discord.ui.View`, `discord.ui.Button`
- Produces: `MusicQueueView` class, modified queue command output

**Steps:**

- [ ] **Step 1: Create MusicQueueView class in new file**

Create `cogs/music_queue_view.py`:

```python
"""Tampilan antrean musik dengan pagination."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord
from discord.ext import commands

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
```

- [ ] **Step 2: Import MusicQueueView in music.py**

Add at top of `cogs/music.py` after line 23:

```python
from cogs.music_queue_view import MusicQueueView
```

- [ ] **Step 3: Modify queue command to use MusicQueueView**

Replace queue command (lines 1033-1057):

```python
@commands.command(help="Lihat antrean lagu", aliases=["q"])
async def queue(self, ctx: commands.Context) -> None:
    player = self.get_player(ctx.guild)
    player.refresh_state()
    if not player.queue:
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
```

- [ ] **Step 4: Verify queue display format**

Run: `>q` and verify format is "N. title - artist (duration)" without bold

- [ ] **Step 5: Commit queue pagination**

```bash
git add cogs/music_queue_view.py cogs/music.py
git commit -m "feat: add queue pagination with new embed format"
```

---

## Task 4: Queue remove command

**Files:**
- Modify: `cogs/music.py:1083+` (add new command at end)

**Interfaces:**
- Consumes: `MusicPlayer.queue`, `ctx.guild`, `ctx.send`
- Produces: `remove` command that deletes track by 1-indexed position

**Steps:**

- [ ] **Step 1: Add remove command**

Add before `setup()` function (before line 1085):

```python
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
```

- [ ] **Step 2: Test remove command**

Run: 
- `>play <song1>` and `>play <song2>` to queue 2 songs
- `>q` to verify both are queued
- `>remove 1` to remove first song
- `>q` to verify only song 2 remains

- [ ] **Step 3: Test edge cases**

Run:
- `>remove 0` (should error: out of range)
- `>remove 999` (should error: out of range)
- `>remove 1` on empty queue (should error: antrean kosong)

- [ ] **Step 4: Commit remove command**

```bash
git add cogs/music.py
git commit -m "feat: add remove command to delete songs from queue by position"
```

---

## Task 5: Integration test and cleanup

**Files:**
- Test: Verify all features work together

**Steps:**

- [ ] **Step 1: Test help dropdown workflow**

Run:
- `>help` - should show dropdown
- Select category from dropdown - should paginate within category
- Use ◀️ ▶️ buttons - should navigate pages

- [ ] **Step 2: Test music aliases**

Run:
- `>p <song>` - should work like `>play`
- `>q` - should show queue with pagination
- `>np` - should work like `>nowplaying`
- `>vol 75` - should set volume

- [ ] **Step 3: Test queue remove workflow**

Run full sequence:
- `>p <song1>`, `>p <song2>`, `>p <song3>` to queue 3 songs
- `>q` to verify queue shows 3 songs in format "N. title - artist (duration)"
- `>remove 2` to remove middle song
- `>q` to verify song 2 is gone and songs are renumbered

- [ ] **Step 4: Verify no memory leaks on cog reload**

Run bot reload test (if applicable) - views should timeout properly

- [ ] **Step 5: Final commit**

```bash
git add -A
git commit -m "feat: help dropdown and music features complete"
```

---

## Skipped & when to add

- Advanced features like shuffle, loop, liked queue: add when user requests or usage patterns justify
- Persistence: queue/volume per guild beyond session: add when needed (requires DB)
- Batch operations (remove multiple by range): add if usage shows demand
