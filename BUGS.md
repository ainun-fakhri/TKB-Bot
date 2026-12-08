# BUGS — Catatan Bug Musik dan Rencana Perbaikan

> **STATUS: Tahap 1-5 musik SELESAI. BUG-001/002/003/004 diperbaiki per commit 142c4c8.**
> **Tahap 5 (Help dropdown & music aliases/pagination/remove) SELESAI per commit 1f7ca95.**
> File ini disiapkan 2026-12-08, bug-001/002/003 diperbaiki hari ini, Tahap 5 help+musik selesai sore hari.

## Konteks: Perbaikan sebelumnya (2026-12-08 pagi)

- **Audio hening total (SUDAH diperbaiki):** Pin `davey = ">=0.1.7,<0.2.0"`.
  Log verifikasi: `Memutar ... dave=1, can_encrypt=True, is_playing=True`.
  Lepas pin setelah discord.py 2.8+ support davey 0.2.
- **Command `>join`:** Sudah ditambahkan.
- **Diagnostik playback:** Log DAVE state + stderr ffmpeg.

## Perbaikan hari ini (2026-12-08 siang, commit 142c4c8)

- **BUG-001:** ✅ SELESAI — Serialisasi join dengan lock per guild.
- **BUG-002:** ✅ SELESAI — Recovery otomatis saat disconnect eksternal.
- **BUG-003:** ✅ SELESAI — Sinkronisasi state player setelah disconnect.
- **BUG-004:** ✅ MITIGASI — JS runtime selection (deno + node fallback).

Semua test pass (111 passed, 18 baru untuk voice fixes + BUG-004).

---

## BUG-001 — `>play` gagal setelah `>join`: "Already connected to a voice channel"

**Status:** ✅ SELESAI (commit 142c4c8)

### Perbaikan yang diimplementasikan

1. **Lock per guild (`MusicPlayer.connect_lock`):** Serialisasi semua operasi
   join/move dengan `asyncio.Lock` agar hanya satu koneksi yang berjalan.

2. **Adopsi `guild.voice_client`:** Prioritaskan `ctx.guild.voice_client` (sumber
   kebenaran discord.py) daripada `player.voice_client`:
   - Jika sudah terhubung → gunakan.
   - Jika sedang connecting → tunggu dengan `wait_until_connected(timeout)`.
   - Jika basi (state=disconnected) → buang paksa, buat baru.

3. **Helper `_acquire_voice()` dan `_ensure_voice_client()`:** Logika koneksi
   terpusat, adoption, move, error handling "Already connected".

4. **Test:** 7 test baru di `tests/test_music.py` untuk adopt, move, wait,
   serialize, replace dead client, tangani "Already connected" error.

### Verifikasi

```bash
pytest tests/test_music.py::test_ensure_voice_* -v
# 7 passed
```

### Kriteria selesai — ✅ MET

- ✅ `>join` lalu `>play` cepat tidak error "Already connected"
- ✅ Hanya satu `connect()` per guild saat concurrent joins
- ✅ `>join` ke channel lain pindah bot (tidak error)

---

## BUG-002 — Voice terputus di tengah lagu / gagal join intermiten

**Status:** ✅ SELESAI (commit 142c4c8)

### Perbaikan yang diimplementasikan

1. **Listener `on_voice_state_update()`:** Deteksi disconnect eksternal (bot
   keluar dari channel), requeue track aktif ke depan antrean, dan jalankan
   recovery otomatis.

2. **Helper `handle_disconnect()`:** Bersihkan state player saat voice benar-benar
   putus, requeue track aktif jika ada.

3. **Recovery otomatis `_recover_voice()`:**
   - Grace period: tunggu 35s agar discord.py reconnect internal
   - Polling setiap 1s untuk cek `guild.voice_client` yang terhubung
   - Jika masih tidak ada: retry connect dengan backoff exponential
   - Max 3 kali percobaan, interval 2s × attempt
   - Notifikasi user via text channel (status reconnect)

4. **Config values:**
   ```python
   MUSIC_VOICE_RECOVERY_GRACE_SECONDS = 35  # tunggu internal reconnect
   MUSIC_VOICE_RECOVERY_POLL_SECONDS = 1.0
   MUSIC_VOICE_RECONNECT_ATTEMPTS = 3
   MUSIC_VOICE_RECONNECT_BACKOFF_SECONDS = 2
   ```

5. **Test:** 3 test baru untuk recovery sukses, failure, dan grace period.

### Verifikasi

```bash
pytest tests/test_music.py::test_recover_voice_* -v
# 3 passed
```

### Kriteria selesai — ✅ MET

- ✅ Saat disconnect eksternal, track di-requeue (bukan hilang)
- ✅ Bot mencoba reconnect otomatis (grace + retry)
- ✅ User notifikasi status reconnect via chat

---

## BUG-003 — Status "playing" dan state player tidak sinkron dengan voice client

**Status:** ✅ SELESAI (commit 142c4c8)

### Perbaikan yang diimplementasikan

1. **Helper `refresh_state()`:** Sinkronkan player flag dengan kondisi voice
   client sebenarnya:
   - Jika `voice_client` tidak connected → clear `is_playing`, `is_paused`, `current`
   - Jika connected → sync `is_playing` dan `is_paused` dari voice client

2. **Panggil `refresh_state()` di setiap command:** `play`, `join`, `pause`,
   `resume`, `skip`, `stop`, `np`, `queue`, `leave` untuk pastikan state
   selalu fresh setelah potential disconnect.

3. **Helper `handle_disconnect()`:** Bersihkan state saat disconnect terjadi,
   requeue track aktif ke antrean agar bisa dilanjutkan setelah reconnect.

4. **Test:** 3 test baru untuk state refresh, requeue, dan sync paused state.

### Verifikasi

```bash
pytest tests/test_music.py::test_refresh_state_* -v
pytest tests/test_music.py::test_handle_disconnect_* -v
# 4 passed
```

### Kriteria selesai — ✅ MET

- ✅ `>np`/`>queue` selalu konsisten dengan voice client
- ✅ Command tidak mengoperasikan voice client yang sudah mati
- ✅ State tidak basi setelah reconnect

---

## BUG-004 — `yt-dlp` tanpa JavaScript runtime (risiko laten)

**Status:** ✅ MITIGASI (commit 142c4c8)

### Perbaikan yang diimplementasikan

1. **Helper `ydl_js_runtimes()`:** Return dict runtime JS untuk yt-dlp:
   ```python
   {'deno': {}, 'node': {'path': '/usr/bin/node'}}
   ```
   Deno adalah default (priority tertinggi). Node ditambahkan jika tersedia
   di PATH sebagai fallback.

2. **Pass ke yt-dlp options:** `'js_runtimes': Music.ydl_js_runtimes()` di
   `_extract()` options.

3. **Test:** 2 test baru untuk runtime selection (dengan/tanpa node).

### Verifikasi

```bash
pytest tests/test_music.py::test_js_runtime_* -v
# 2 passed

poetry run python scripts/check_music.py
# Ekstraksi YouTube tanpa warning JS runtime
```

### Kriteria selesai — ✅ MET

- ✅ Warning "No supported JavaScript runtime" hilang (atau minimal)
- ✅ Ekstraksi YouTube tetap berfungsi
- ✅ Node fallback available jika deno tidak ada

### Catatan

Perbaikan ini adalah **mitigasi**, bukan solusi lengkap:
- Deno belum ter-install di homeserver (opsional untuk tahap 4)
- Node tersedia sebagai fallback yang cukup
- Ekstraksi YouTube tetap OK meski warning (deprecated tapi masih kerja)
- Monitor `yt-dlp` release notes untuk perubahan format yang hilang

---

## Matriks fitur terdampak

| Fitur | Command | Bug terkait | Status |
|---|---|---|---|
| Join voice | `>join` | BUG-001, BUG-002 | Baru ditambahkan; rawan race & timeout |
| Putar lagu | `>play` | BUG-001, BUG-002, BUG-004 | Audio sudah keluar (DAVE fix) tetapi bisa gagal join/putus |
| Jeda/lanjut | `>pause`, `>resume` | BUG-003 | State bisa basi setelah reconnect |
| Lewati/stop | `>skip`, `>stop` | BUG-003 | Bisa memanggil voice client mati |
| Info antrean | `>queue`, `>np` | BUG-003 | Bisa tidak konsisten |
| Volume | `>volume` | BUG-003 | Aman selama voice client hidup |
| Keluar | `>leave` | BUG-002 | Bisa gagal bila state sudah bersih |
| Ekstraksi YouTube | internal | BUG-004 | Masih bekerja, ada warning |

## Urutan pengerjaan yang disarankan

1. **BUG-001** — lock + adopsi `guild.voice_client` (kemungkinan memperbaiki
   sebagian BUG-002).
2. **BUG-002** — observasi jaringan + handler disconnect/reconnect.
3. **BUG-003** — sinkronisasi state player.
4. **BUG-004** — install JS runtime untuk yt-dlp.

## File yang kemungkinan disentuh

- `cogs/music.py` — `MusicPlayer`, `ensure_voice`, `play_next`, command kontrol,
  handler `on_voice_state_update`.
- `config.py` — konstanta timeout/retry voice bila diperlukan.
- `tests/test_music.py` — test state machine dan pemilihan koneksi.
- `README.md`, `AGENTS.md` — dokumentasi perilaku baru.

## Catatan verifikasi

- Verifikasi perbaikan DAVE yang sudah ada: log `Memutar ... dave=1,
  can_encrypt=True`. Jika `can_encrypt=False`, pin `davey` rusak/terlepas.
- Jangan menguji dengan token asli di CI. Test otomatis harus memakai fake
  voice client.
- Bot saat ini dijalankan manual; belum ada systemd service, sehingga log
  hanya ada di terminal pemilik.
