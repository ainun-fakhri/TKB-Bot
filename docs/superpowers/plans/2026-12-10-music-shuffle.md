# Music Shuffle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tambahkan command `>shuffle` untuk mengacak antrean lagu yang belum diputar.

**Architecture:** Acak list `MusicPlayer.queue` in-place dengan `random.shuffle`; lagu yang sedang diputar (`player.current`) tidak disentuh. Logika shuffle diletakkan di method `MusicPlayer.shuffle_queue()` agar bisa diuji tanpa Discord.

**Tech Stack:** Python 3.11+, discord.py, pytest.

**Spec:** `docs/superpowers/specs/2026-12-10-music-shuffle-design.md` (ringkasan desain yang disetujui; dokumen ini adalah sumber kebenaran perilaku)

## Global Constraints

- Prefix command `>`; setiap command wajib punya `help=`.
- Tidak ada I/O jaringan atau API eksternal untuk fitur ini.
- Antrean maksimum tetap `config.MUSIC_MAX_QUEUE` (50); shuffle tidak mengubah jumlah track.
- Pesan error dan sukses berbahasa Indonesia, konsisten dengan command musik lain.
- Jangan commit `.env` atau rahasia.
- Commit memakai Conventional Commits.

## Review Focus

- Antrean kosong: user melihat `❌ Antrean kosong.`, bukan error.
- Antrean berisi satu lagu: user melihat `❌ Butuh minimal 2 lagu di antrean untuk diacak.`; urutan tidak berubah.
- Lagu aktif: `player.current` tetap lagu yang sama setelah shuffle dan playback tidak terhenti.
- Isi antrean: shuffle tidak menambah, menghapus, atau menggandakan track.
- Command muncul otomatis di `>help` kategori Musik dengan deskripsi yang benar.

---

### Task 1: Command `>shuffle` dan method `shuffle_queue`

**Files:**
- Modify: `cogs/music.py` (import, `MusicPlayer` sekitar baris 73-81, command setelah `queue` sekitar baris 1399)
- Test: `tests/test_music.py` (setelah test `test_music_player_queue_limit`, sekitar baris 181)
- Modify: `README.md` (tabel command musik, setelah baris `>remove`)

**Interfaces:**
- Consumes: `MusicPlayer.queue: list[Track]`, `MusicPlayer.current: Optional[Track]`, `Music.get_player(ctx.guild)`.
- Produces: `MusicPlayer.shuffle_queue(self) -> int` — mengacak antrean jika berisi >= 2 track dan mengembalikan jumlah track; mengembalikan `0` tanpa mengubah apa pun jika < 2 track. Command `Music.shuffle(ctx)`.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_music.py` after `test_music_player_queue_limit`:

```python
def test_shuffle_queue_reorders_upcoming_tracks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    for title in ("a", "b", "c"):
        player.add_to_queue(_track(title))
    player.current = _track("aktif")

    monkeypatch.setattr("random.shuffle", lambda items: items.reverse())

    assert player.shuffle_queue() == 3
    assert [track.title for track in player.queue] == ["c", "b", "a"]
    assert player.current.title == "aktif"


def test_shuffle_queue_needs_two_tracks() -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]

    assert player.shuffle_queue() == 0
    assert player.queue == []

    player.add_to_queue(_track("satu"))
    assert player.shuffle_queue() == 0
    assert [track.title for track in player.queue] == ["satu"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `poetry run pytest tests/test_music.py::test_shuffle_queue_reorders_upcoming_tracks tests/test_music.py::test_shuffle_queue_needs_two_tracks -v`
Expected: FAIL with `AttributeError: 'MusicPlayer' object has no attribute 'shuffle_queue'`.

- [ ] **Step 3: Implement `MusicPlayer.shuffle_queue`**

Add `import random` to the imports at the top of `cogs/music.py` (alphabetical, after `os`/before `shlex`). Then add this method to `MusicPlayer` right after `add_to_queue`:

```python
    def shuffle_queue(self) -> int:
        """Acak antrean lagu yang belum diputar; kembalikan jumlah lagu."""
        if len(self.queue) < 2:
            return 0
        random.shuffle(self.queue)
        return len(self.queue)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `poetry run pytest tests/test_music.py::test_shuffle_queue_reorders_upcoming_tracks tests/test_music.py::test_shuffle_queue_needs_two_tracks -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Add the `>shuffle` command**

Insert after the `queue` command in `cogs/music.py`, before `volume`:

```python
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
```

- [ ] **Step 6: Update README command table**

Add this row to the music command table in `README.md`, after the `>remove` row:

```markdown
| `>shuffle` | Acak urutan antrean lagu |
```

- [ ] **Step 7: Run full verification**

Run:

```bash
poetry run pytest
poetry run python -m compileall -q main.py config.py utils.py cogs tests scripts
poetry run python - <<'PY'
import asyncio
import main

async def check():
    await main.load()
    command = main.client.get_command("shuffle")
    print("shuffle command:", command is not None)
    print("help:", command.help if command else None)
    await main.client.close()

asyncio.run(check())
PY
```

Expected: all tests pass, compileall exits 0, and output shows `shuffle command: True` with `help: Acak urutan antrean lagu`.

- [ ] **Step 8: Commit**

```bash
git add cogs/music.py tests/test_music.py README.md docs/superpowers/plans/2026-12-10-music-shuffle.md docs/superpowers/specs/2026-12-10-music-shuffle-design.md
git commit -m "feat(music): tambah command shuffle antrean"
```
