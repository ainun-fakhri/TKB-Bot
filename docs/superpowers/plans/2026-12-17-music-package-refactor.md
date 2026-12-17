# Roadmap Refactor Package `cogs/music/` — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. **Update file ini setiap task selesai: centang langkah yang selesai dan perbarui tabel Status Roadmap.**

**Goal:** Memindahkan seluruh kode musik dari `cogs/music.py` ke package `cogs/music/` dengan satu file per fitur tanpa mengubah perilaku.

**Architecture:** Satu class `Music` di `cogs/music/cog.py` dirakit dari mixin per fitur (`ExtractionMixin`, `AutoplayMixin`, `VoiceMixin`, `PlaybackMixin`, `SkipVoteMixin`, `QueueMixin`). Model dan helper murni dipisah ke `models.py` dan `tracks.py`. `cogs/music/__init__.py` menyediakan `setup()` dan re-export API publik. Refactor dilakukan bertahap: task 1 memindahkan file utuh ke package, task berikutnya mengekstrak fitur satu per satu sehingga test tetap hijau di setiap task.

**Tech Stack:** Python 3.11+, Poetry, discord.py 2.7.1, pytest, yt-dlp, aiohttp.

**Spec:** `docs/superpowers/specs/2026-12-17-music-package-refactor-design.md`

## Global Constraints

- Branch kerja: `refactor/music-package` di workspace utama.
- Tidak boleh mengubah perilaku command, pesan, cooldown, timeout, alias, atau kategori `>help`.
- Nama logger tetap `tkb-bot.music`.
- `cogs/music/__init__.py` wajib me-re-export `Music`, `MusicPlayer`, `Track`, `autoplay_candidates`, `first_entry`, `track_from_entry`, `track_from_flat_entry`, `track_from_spotify_metadata`, `MusicQueueView`, `SkipVoteView`, `EMBED_COLOUR`, `YDL_BASE_OPTIONS`, `discord`, `YoutubeDL`.
- Test dan script tidak boleh butuh jaringan, Discord token, atau ffmpeg.
- Framework test: `poetry run pytest`; kompilasi: `poetry run python -m compileall -q main.py config.py utils.py cogs tests scripts`.
- Jangan commit `.env` atau rahasia.
- Setiap task selesai: jalankan verifikasi, centang roadmap ini, lalu commit Conventional Commits.

## Review Focus

- `monkeypatch.setattr("cogs.music.discord.FFmpegPCMAudio", ...)` dan `monkeypatch.setattr("cogs.music.YoutubeDL.extract_info", ...)` tetap bekerja setelah modul dipecah.
- `from cogs.music import ...` (test dan `scripts/check_music.py`) tetap bekerja untuk seluruh simbol publik.
- Loader `main.py` memuat package `cogs.music` tanpa menggandakan atau melewatkan cog lain.
- Semua command dan alias musik tetap terdaftar di cog `Music` dan kategori `>help` tetap "Musik".
- State dan timer `MusicPlayer` tetap berfungsi (idle disconnect, empty channel disconnect, skip vote, autoplay reset).

## Status Roadmap

| Task | Status |
|---|---|
| Task 1 — Bootstrap package dan loader | ✅ Selesai |
| Task 2 — Pisahkan model, track, konstanta | ✅ Selesai |
| Task 3 — Pisahkan ekstraksi | ✅ Selesai |
| Task 4 — Pisahkan autoplay | ✅ Selesai |
| Task 5 — Pisahkan voice | ✅ Selesai |
| Task 6 — Pisahkan playback | ✅ Selesai |
| Task 7 — Pisahkan skip vote | ✅ Selesai |
| Task 8 — Pisahkan antrean dan finalisasi cog | ✅ Selesai |
| Task 9 — Dokumentasi dan verifikasi akhir | ✅ Selesai |

---

### Task 1: Bootstrap package `cogs/music/` dan loader

**Files:**
- Create: `cogs/music/__init__.py`
- Create: `cogs/music/cog.py` (isi awal = salinan utuh `cogs/music.py`)
- Delete: `cogs/music.py`
- Modify: `main.py` (`load()`)
- Modify: `docs/superpowers/plans/2026-12-17-music-package-refactor.md` (status)

**Interfaces:**
- Produces: package `cogs.music` dengan `setup(client)` dan seluruh re-export publik; `main.load()` memuat file `cogs/*.py` dan package `cogs/*/__init__.py`.

- [x] **Step 1:** Salin isi `cogs/music.py` ke `cogs/music/cog.py`; hapus `cogs/music.py`.
- [x] **Step 2:** Tulis `cogs/music/__init__.py`: import publik dari `cogs.music.cog`, re-export `discord` dan `YoutubeDL`, definisikan `async def setup(client): await client.add_cog(Music(client))` (hapus `setup` duplikat dari `cog.py` bila perlu).
- [x] **Step 3:** Perbarui `main.load()` agar memuat file `.py` dan direktori ber-`__init__.py`, tetap melewati nama berawalan `_`.
- [x] **Step 4:** Verifikasi: compileall, `poetry run pytest`, script load cog + cek `cogs.music` termuat.
- [x] **Step 5:** Update tabel Status Roadmap dan checkbox task ini, lalu commit `refactor(music): jadikan cogs/music package`.

### Task 2: Pisahkan model, track, dan konstanta

**Files:**
- Create: `cogs/music/models.py` (`Track`, `MusicPlayer`, `has_human_members`)
- Create: `cogs/music/tracks.py` (`YDL_BASE_OPTIONS`, `EMBED_COLOUR`, `first_entry`, `track_from_entry`, `_entry_thumbnail`, `track_from_flat_entry`, `track_from_spotify_metadata`)
- Modify: `cogs/music/cog.py`, `cogs/music/__init__.py`

**Interfaces:**
- Produces: `models.Track`, `models.MusicPlayer`, `models.has_human_members(channel) -> bool`, helper track di `tracks.py`.
- Consumes: Task 1 package.

- [x] **Step 1:** Buat `models.py`; pindahkan `Track`, `MusicPlayer`, dan jadikan pengecekan human di `_empty_disconnect_countdown` memakai `has_human_members(channel)`.
- [x] **Step 2:** Buat `tracks.py`; pindahkan konstanta dan helper track murni.
- [x] **Step 3:** Hapus definisi lama dari `cog.py`; import dari modul baru; pertahankan re-export di `cogs/music/__init__.py`.
- [x] **Step 4:** Verifikasi: compileall, `poetry run pytest`, cek import publik.
- [x] **Step 5:** Update roadmap, centang task, commit `refactor(music): pisahkan model dan helper track`.

### Task 3: Pisahkan ekstraksi

**Files:**
- Create: `cogs/music/extraction.py` (`ExtractionMixin`)
- Modify: `cogs/music/cog.py`, `cogs/music/__init__.py`

**Interfaces:**
- Produces: `ExtractionMixin` berisi `ydl_js_runtimes`, `_extract`, `extract_youtube`, `fetch_youtube_playlist`, `extract_soundcloud`, `extract_spotify_playlist`, `spotify_credentials`, `_get_spotify_token`, `_fetch_spotify_oembed`, `fetch_spotify_metadata`, `resolve_track`, `_resolve_stream_for`, `resolve_pending`, `schedule_prefetch`, `_prefetch_worker`.
- Consumes: `models.py`, `tracks.py`.

- [x] **Step 1:** Buat `extraction.py` dengan `ExtractionMixin`; pindahkan method ekstraksi dan import yang dibutuhkan (`YoutubeDL` di level modul).
- [x] **Step 2:** Tambahkan `ExtractionMixin` ke basis `Music`; hapus method lama dari `cog.py`.
- [x] **Step 3:** Verifikasi: compileall, `poetry run pytest` (termasuk monkeypatch `cogs.music.YoutubeDL.extract_info`).
- [x] **Step 4:** Update roadmap, centang task, commit `refactor(music): pisahkan ekstraksi ke mixin`.

### Task 4: Pisahkan autoplay

**Files:**
- Create: `cogs/music/autoplay.py` (`AutoplayMixin`, `autoplay_candidates`)
- Modify: `cogs/music/cog.py`, `cogs/music/__init__.py`

**Interfaces:**
- Produces: `AutoplayMixin` berisi `find_autoplay_seed`, `fetch_autoplay_mix`, `autoplay_refill`, command `autoplay`; `autoplay_candidates` tetap diimpor dari `cogs.music`.

- [x] **Step 1:** Buat `autoplay.py`; pindahkan `autoplay_candidates` dan method/command autoplay.
- [x] **Step 2:** Tambahkan `AutoplayMixin` ke basis `Music`; hapus definisi lama; re-export `autoplay_candidates`.
- [x] **Step 3:** Verifikasi: compileall, `poetry run pytest`.
- [x] **Step 4:** Update roadmap, centang task, commit `refactor(music): pisahkan autoplay`.

### Task 5: Pisahkan voice

**Files:**
- Create: `cogs/music/voice.py` (`VoiceMixin`)
- Modify: `cogs/music/cog.py`, `cogs/music/__init__.py`

**Interfaces:**
- Produces: `VoiceMixin` berisi `ffmpeg_before_options`, `_voice_state_name`, `_force_disconnect`, `_acquire_voice`, `_ensure_voice_client`, `ensure_voice`, `_has_human_members`, `_notify`, listener `on_voice_state_update`, `_handle_member_voice_update`, `_recover_voice`, command `join`, `leave`.
- Consumes: `models.has_human_members`.

- [x] **Step 1:** Buat `voice.py`; pindahkan method voice/listener dan command `join`/`leave`.
- [x] **Step 2:** Tambahkan `VoiceMixin` ke basis `Music`; hapus definisi lama; `_has_human_members` mendelegasikan ke `has_human_members`.
- [x] **Step 3:** Verifikasi: compileall, `poetry run pytest`.
- [x] **Step 4:** Update roadmap, centang task, commit `refactor(music): pisahkan voice`.

### Task 6: Pisahkan playback

**Files:**
- Create: `cogs/music/playback.py` (`PlaybackMixin`)
- Modify: `cogs/music/cog.py`, `cogs/music/__init__.py`

**Interfaces:**
- Produces: `PlaybackMixin` berisi `play_next`, `_play_next_locked`, `_on_track_finished`, command `play`, `_play_youtube_playlist`, `_play_spotify_playlist`, `pause`, `resume`, `stop`.

- [x] **Step 1:** Buat `playback.py`; pindahkan loop playback, handler playlist, dan command playback.
- [x] **Step 2:** Tambahkan `PlaybackMixin` ke basis `Music`; hapus definisi lama.
- [x] **Step 3:** Verifikasi: compileall, `poetry run pytest`.
- [x] **Step 4:** Update roadmap, centang task, commit `refactor(music): pisahkan playback`.

### Task 7: Pisahkan skip vote

**Files:**
- Create: `cogs/music/skip_vote.py` (`SkipVoteView`, `SkipVoteMixin`)
- Delete: `cogs/_skip_vote_view.py`
- Modify: `cogs/music/cog.py`, `cogs/music/__init__.py`, `tests/test_skip_vote.py`

**Interfaces:**
- Produces: `SkipVoteView` dan `SkipVoteMixin` (`_has_active_track`, `_requester_present`, `_close_skip_vote`, `_perform_skip`, `_submit_skip_vote`, `_handle_skip_vote_interaction`, `skip`, `forceskip`, `_is_admin_or_owner`).

- [x] **Step 1:** Pindahkan `SkipVoteView` ke `skip_vote.py`, tambahkan `SkipVoteMixin` dengan method terkait, dan hapus file lama.
- [x] **Step 2:** Tambahkan `SkipVoteMixin` ke basis `Music`; hapus definisi lama; update import `tests/test_skip_vote.py` ke `cogs.music.skip_vote` (dan re-export di `cogs.music`).
- [x] **Step 3:** Verifikasi: compileall, `poetry run pytest`.
- [x] **Step 4:** Update roadmap, centang task, commit `refactor(music): pisahkan skip vote`.

### Task 8: Pisahkan antrean dan finalisasi cog

**Files:**
- Create: `cogs/music/queue.py` (`MusicQueueView`, `QueueMixin`)
- Delete: `cogs/_music_queue_view.py`
- Modify: `cogs/music/cog.py`, `cogs/music/__init__.py`

**Interfaces:**
- Produces: `MusicQueueView` dan `QueueMixin` (`queue`, `nowplaying`, `shuffle`, `remove`, `volume`); `cog.py` tinggal `Music.__init__`, `cog_load`, `cog_unload`, `get_player`, `_require_same_voice`.

- [x] **Step 1:** Pindahkan `MusicQueueView` ke `queue.py`, tambahkan `QueueMixin`, hapus file view lama.
- [x] **Step 2:** Tambahkan `QueueMixin` ke basis `Music`; hapus definisi lama dari `cog.py`; pastikan `cog.py` bersih dan `__init__.py` lengkap.
- [x] **Step 3:** Verifikasi: compileall, `poetry run pytest`, cek daftar command + alias + cog load.
- [x] **Step 4:** Update roadmap, centang task, commit `refactor(music): pisahkan antrean dan rapikan cog`.

### Task 9: Dokumentasi dan verifikasi akhir

**Files:**
- Modify: `AGENTS.md`, `README.md`, roadmap ini.

- [x] **Step 1:** Perbarui struktur proyek di `AGENTS.md` dan `README.md` agar menyebut package `cogs/music/`.
- [x] **Step 2:** Verifikasi akhir: compileall, seluruh `poetry run pytest`, script load cog, `main.load()` memuat `cogs.music`, `git diff --stat`, cek tidak ada rahasia.
- [x] **Step 3:** Update roadmap (semua task selesai), commit `docs(music): perbarui dokumentasi struktur package`.
