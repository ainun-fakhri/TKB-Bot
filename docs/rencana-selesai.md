# Rencana Selesai

Dokumen ini menyimpan daftar rencana dan pekerjaan TKB-Bot yang sudah
diimplementasikan. Roadmap aktif tetap ada di
[`AGENTS.md`](../AGENTS.md#12-roadmap-perbaikan-dan-fitur).

## Daftar selesai

- Migrasi Replit ke homeserver, `.env` permission 600, `.gitignore`, README, dan remote Git.
- Intent minimal + Message Content Intent, guard `TOKEN`, `on_command_error`, dan logging terstruktur.
- HTTP async `aiohttp` dengan timeout, error handling, cooldown, cache quote 60 detik, serta validasi response `quote`/`cat`/`sholat`.
- `zoneinfo` menggantikan `pytz`, konfigurasi terpusat di `config.py`, type hint/docstring, rename class `Fun`/`Productive`, dan penyederhanaan `nh`.
- `>sholat` memakai myQuran v3 dengan dropdown provinsi/kota dari `data/sholat_locations.json`.
- `>nrp` aktif; command akademik lain di `cogs/productive.py` sudah dihapus.
- Musik: package `cogs/music/` dengan `>play`, `>join`, `>pause`, `>resume`, `>skip`, `>forceskip`, `>stop`, `>queue`, `>np`, `>volume`, `>leave`, `>remove`, `>shuffle`, dan `>autoplay`.
- Slash/hybrid commands: semua command prefix `>` dimigrasikan ke `@commands.hybrid_command` sehingga tersedia juga sebagai `/help`, `/play`, `/skip`, dan seterusnya; parameter memakai `@app_commands.describe`/`@app_commands.choices`, command lambat memakai `ctx.defer()` dan merespons lewat `ctx`, serta `setup_hook()` memuat cog lalu menyinkronkan `client.tree` global.
- Sumber musik: YouTube -> metadata Spotify (Web API atau oEmbed) -> SoundCloud; playlist YouTube/Spotify dimuat lazy, prefetch 3 track, batas durasi 15 menit, antrean 100 track.
- Kontrol voice: skip vote, forceskip, idle disconnect 5 menit, empty-channel disconnect 3 menit, pemulihan voice, dan retry stream setelah kegagalan ffmpeg.
- Autoplay rekomendasi YouTube Mix, 2 track per refill, riwayat 200 ID, reset saat keluar voice; lagu autoplay disembunyikan dari `>queue` dan dibuang saat pengguna memutar lagu baru agar rekomendasi mengikuti seed terbaru.
- Test offline untuk musik, help, utils, skip vote, loader package, slash/hybrid command, command API `fun`/`sholat`, `on_command_error`, dan sinkronisasi packaging (`pytest`, tanpa jaringan/`ffmpeg`).
- Quality gate: Ruff lint/format, pre-commit (Ruff + pytest), dan GitHub Actions CI pada Python 3.11 dan 3.14 untuk push ke `main` dan pull request.
- Metadata project memakai PEP 621 (`[project]`); Poetry dipin ke 2.5.2 di CI dan Docker, dan `requirements.txt` disinkronkan dengan `[project].dependencies` lewat test packaging.
- Deployment Docker Compose multi-stage (ffmpeg, Deno, non-root, log rotation, `restart: unless-stopped`) dan dukungan deployment Python non-Docker via `requirements.txt`.
- Smoke test `scripts/check_music.py` dan runbook update `yt-dlp` di README.
- Runbook operator di README: restart/update kode, rollback kode dan dependency, serta verifikasi `ffmpeg` dan Deno untuk Docker Compose dan non-Docker.
