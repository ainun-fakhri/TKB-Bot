# Design: Docker image siap deploy untuk TKB-Bot

Tanggal: 2026-12-17
Status: menunggu persetujuan

## Intent dan alasan

TKB-Bot harus bisa dijalankan di homeserver dengan `docker compose up -d`
tanpa setup Python, Poetry, ffmpeg, atau Deno manual. Image di-build lokal
dari repo dan konfigurasi rahasia tetap berada di `.env` host.

## Goals

- `Dockerfile` multi-stage yang menghasilkan image runtime ramping dan tidak
  dapat dijalankan sebagai root.
- `docker-compose.yml` untuk build lokal (`build: .`), memuat `.env` host,
  restart otomatis, dan log dengan rotasi.
- `.dockerignore` memastikan `.env`, `.git`, cache, dan test tidak masuk
  build context/image.
- Dokumentasi deploy Docker di `README.md` dan pembaruan `AGENTS.md`.

## Non-goals

- Build/publish image ke registry atau GitHub Actions.
- Volume persisten, database, atau healthcheck HTTP (bot tidak membuka port).
- Dukungan orchestration selain Docker Compose.

## Anti-goals

- `.env`, token, atau credential masuk ke image/layer Git.
- Image membawa Poetry atau compiler yang tidak dibutuhkan saat runtime.
- Bot berjalan sebagai root atau kehilangan ffmpeg/Deno untuk musik.

## Constraints

- Sumber dependency tetap `pyproject.toml` dan `poetry.lock` (Python `^3.11`).
- Runtime musik membutuhkan `ffmpeg` di `PATH`; `yt-dlp` memakai runtime JS
  Deno agar ekstraksi YouTube tidak kehilangan format.
- Konfigurasi lewat environment variable (`TOKEN` wajib,
  `SPOTIFY_CLIENT_ID`/`SPOTIFY_CLIENT_SECRET` opsional).
- Tidak ada state runtime yang perlu dipersistenkan; `data/sholat_locations.json`
  statis di dalam image.

## Approaches

1. **Multi-stage Poetry build (dipilih)** — stage builder menginstal dependency
   dari lockfile ke virtualenv; stage runtime hanya membawa Python slim,
   `ffmpeg`, Deno, virtualenv, dan kode bot. Image kecil, versi dependency
   pasti sesuai lockfile.
2. **Single-stage dengan Poetry ikut terpasang** — lebih sederhana, tetapi
   image lebih besar dan membawa tooling yang tidak perlu saat runtime.
3. **Export ke `requirements.txt` lalu `pip install`** — butuh file duplikat
   dan langkah export tambahan yang rawan basi dibanding `poetry.lock`.

## Desain

### `Dockerfile` (multi-stage)

- **Stage builder**: `python:3.11-slim` + Poetry; menyalin `pyproject.toml`
  dan `poetry.lock`, lalu `poetry install --only main --no-root` ke virtualenv
  `/opt/venv` (layer dependency ter-cache selama lockfile tidak berubah).
- **Stage runtime**: `python:3.11-slim` + paket `ffmpeg` dan `ca-certificates`;
  menyalin binary Deno dari image resmi `denoland/deno:bin`; menyalin
  `/opt/venv` dan hanya file runtime (`main.py`, `config.py`, `utils.py`,
  `cogs/`, `data/`). Membuat user non-root, `WORKDIR /app`,
  `PATH=/opt/venv/bin:$PATH`, `PYTHONUNBUFFERED=1`, dan
  `CMD ["python", "main.py"]`.
- Tag image Deno yang dipakai diverifikasi saat implementasi; bila tidak
  tersedia, Deno dipasang dari rilis resmi di stage builder/runtime.

### `docker-compose.yml`

- Service `bot`: `build: .`, `image: tkb-bot:local`, `env_file: .env`,
  `restart: unless-stopped`, `init: true`.
- Logging `json-file` dengan rotasi (`max-size: 10m`, `max-file: 3`).
- Tanpa `ports` dan tanpa `volumes`.

### `.dockerignore`

- Mengecualikan `.env`, `.git`, `.venv`/`venv`, `__pycache__`, cache tool,
  `.pytest_cache`, `.superpowers`, `tests/`, `docs/`, dan file markdown.

### Operasional

```bash
cp .env.example .env   # isi TOKEN (dan credential Spotify bila ada)
docker compose up -d --build
docker compose logs -f bot
docker compose down
```

- `main.py` sudah memvalidasi `TOKEN`; container keluar dengan kode 1 bila
  kosong dan `restart: unless-stopped` akan mencoba ulang.
- Log aplikasi ke stderr/stdout dan ditangkap log driver Docker.

### Dokumentasi dan verifikasi

- Tambah bagian Docker di `README.md` dan perbarui struktur/perintah di
  `AGENTS.md`.
- Verifikasi: `docker compose config`, `docker compose build`, cek versi
  `python`, `ffmpeg`, `deno`, `yt-dlp` di image, guard `TOKEN=` keluar kode 1,
  jalankan `poetry run pytest` dan compileall di host.

## Yang tersisa untuk builder

- Memastikan nama/tag image Deno dan perilaku `poetry install` di dalam
  container.
- Menentukan UID/user non-root dan permission file yang disalin.
- Menyesuaikan isi `.dockerignore` dan dokumentasi.
