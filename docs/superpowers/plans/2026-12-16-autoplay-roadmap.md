# Roadmap: Autoplay Rekomendasi YouTube

Plan: `docs/superpowers/plans/2026-12-16-autoplay.md`
Spec: `docs/superpowers/specs/2026-12-16-autoplay-design.md`
Branch: `main`

Status: `⏳ belum` · `🔄 dikerjakan` · `✅ selesai`

| # | Task | Status | Commit | Test |
|---|------|--------|--------|------|
| 1 | Helper `youtube_video_id` | ✅ | `737b28e` | `pytest tests/test_utils.py` — 56 passed |
| 2 | Permintaan pengguna sebelum track autoplay | ✅ | `3787b08` | `poetry run pytest` — 221 passed |
| 3 | State autoplay, config, reset saat keluar voice | ✅ | `5d6da03` | `poetry run pytest` — 226 passed |
| 4 | Helper murni `autoplay_candidates` | ✅ | `64d4604` | `poetry run pytest` — 229 passed |
| 5 | Seed dan pengambilan YouTube Mix | ✅ | `5f94108` | `poetry run pytest` — 233 passed |
| 6 | Refill otomatis + integrasi `_play_next_locked` | ✅ | `a207fd0` | `poetry run pytest` — 243 passed |
| 7 | Command `>autoplay` / `>ap` | ✅ | `5ecf53b` | `poetry run pytest` — 248 passed |
| 8 | Tampilan status, README, AGENTS.md | ✅ | `53aa454` | `poetry run pytest` — 250 passed |

## Catatan

- Semua task selesai. Verifikasi penuh: `compileall` OK, `pytest` 250 passed,
  semua cog termuat, `autoplay` muncul di daftar command.
- Pemeriksaan live `fetch_autoplay_mix("hhn-nGSuenM")` mengembalikan 25 entri;
  entri pertama adalah seed (dibuang oleh `autoplay_candidates`).
- Review akhir menemukan dua hal kecil yang diperbaiki di `9505a5c`: pembersihan
  track hasil refill saat token berubah kini memakai identitas objek (bukan
  `__eq__` dataclass), dan query seed dinormalisasi agar tidak ada spasi ganda.
- `AGENTS.md` juga memuat koreksi nilai config yang sudah usang sejak `b85a34e`
  (`MUSIC_MAX_QUEUE=100`, `MUSIC_MAX_TRACK_SECONDS=900`,
  `MUSIC_EXTRACT_TIMEOUT_SECONDS=60`).
- Uji manual di server test belum dijalankan; langkahnya ada di bagian
  "Verifikasi Manual di Server Test" pada plan.
