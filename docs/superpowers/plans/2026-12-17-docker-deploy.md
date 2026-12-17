# Docker Image Deployment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Menyiapkan Docker image TKB-Bot yang di-build lokal dan dijalankan dengan `docker compose up -d` memakai `.env` host.

**Architecture:** Dockerfile multi-stage: stage builder (`python:3.11-slim`) memasang dependency Poetry 2.5.2 dari `poetry.lock` ke `/opt/venv`; stage runtime (`python:3.11-slim`) menambahkan `ffmpeg`, `ca-certificates`, dan binary Deno 2.9.9, lalu menyalin venv dan file runtime saja, berjalan sebagai user non-root UID 10001. `docker-compose.yml` membangun image lokal dengan `env_file: .env`, restart otomatis, init, dan log rotasi. `.dockerignore` mencegah `.env`/test/docs masuk build context.

**Tech Stack:** Docker, Docker Compose v2, Python 3.11, Poetry 2.5.2, ffmpeg, Deno 2.9.9, yt-dlp, discord.py

**Spec:** `docs/superpowers/specs/2026-12-17-docker-deploy-design.md`

## Global Constraints

- Sumber dependency hanya `pyproject.toml` + `poetry.lock`; Poetry di builder dipin `2.5.2` (sesuai lockfile).
- Base image `python:3.11-slim`; Deno dari `denoland/deno:bin-2.9.9` (binary `/deno`).
- Runtime wajib punya `ffmpeg`, `ca-certificates`, dan `deno` di `PATH`.
- `.env`, token, credential, `.git`, test, dan docs tidak boleh masuk build context/image.
- Jangan pernah menampilkan isi `.env` atau output `docker compose config` tanpa `--quiet`/filter karena bisa membocorkan token.
- Image jalan sebagai user non-root UID `10001` (`app`), `WORKDIR /app`, `PATH=/opt/venv/bin:$PATH`, `PYTHONUNBUFFERED=1`.
- Compose: `build: .`, `image: tkb-bot:local`, `env_file: .env`, `restart: unless-stopped`, `init: true`, logging `json-file` `max-size: "10m"`, `max-file: "3"`, tanpa `ports`/`volumes`.
- Dokumentasi dalam bahasa Indonesia; commit Conventional Commits.

## Review Focus

- `.env` atau secret lain ikut masuk build context/image → verifikasi `.dockerignore` dan pastikan tidak ada file `.env*` di `/app`.
- `TOKEN` kosong/hilang → container keluar dengan kode 1 dan log jelas, bukan traceback import.
- User non-root tidak bisa membaca `/app` atau menjalankan `ffmpeg`/`deno` → verifikasi eksekusi langsung di container.
- Log bot tidak muncul real-time di `docker compose logs` → pin `PYTHONUNBUFFERED=1`.
- Perubahan kode atau lockfile tidak terbawa saat rebuild → verifikasi versi modul/command di image setelah build ulang.

---

### Task 1: Multi-stage image dan `.dockerignore`

**Files:**
- Create: `.dockerignore`
- Create: `Dockerfile`
- Reference: `docs/superpowers/specs/2026-12-17-docker-deploy-design.md`

**Interfaces:**
- Consumes: `pyproject.toml`, `poetry.lock`, `main.py`, `config.py`, `utils.py`, `cogs/`, `data/`
- Produces: image lokal `tkb-bot:local` dengan `CMD ["python", "main.py"]`, user UID `10001`, `python` 3.11, `ffmpeg`, `deno` 2.9.9, `yt-dlp` di `PATH`

- [ ] **Step 1: Buat `.dockerignore`**

```dockerignore
.git
.gitignore
.env
.env.*
__pycache__/
*.py[cod]
.venv/
venv/
.pytest_cache/
.mypy_cache/
.ruff_cache/
.superpowers/
docs/
tests/
scripts/
*.md
LICENSE
```

- [ ] **Step 2: Buat `Dockerfile`**

```dockerfile
# syntax=docker/dockerfile:1

FROM python:3.11-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    POETRY_VIRTUALENVS_CREATE=false

RUN pip install --no-cache-dir poetry==2.5.2

WORKDIR /app

COPY pyproject.toml poetry.lock ./

RUN python -m venv /opt/venv \
    && VIRTUAL_ENV=/opt/venv poetry install --only main --no-root --no-interaction --no-ansi

FROM denoland/deno:bin-2.9.9 AS deno

FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}"

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY --from=deno /deno /usr/local/bin/deno
COPY --from=builder /opt/venv /opt/venv

RUN useradd --create-home --shell /usr/sbin/nologin --uid 10001 app

WORKDIR /app

COPY --chown=app:app main.py config.py utils.py ./
COPY --chown=app:app cogs ./cogs
COPY --chown=app:app data ./data

USER app

CMD ["python", "main.py"]
```

- [ ] **Step 3: Build image**

Run: `docker build -t tkb-bot:local .`
Expected: build selesai sukses tanpa error.

- [ ] **Step 4: Verifikasi tool, dependency, user non-root, dan tidak ada secret di image**

Run:
```bash
docker run --rm --entrypoint sh tkb-bot:local -c 'python --version && ffmpeg -version | head -n 1 && deno --version | head -n 1 && yt-dlp --version'
docker run --rm --entrypoint python tkb-bot:local -c "import discord, davey, nacl, yt_dlp, aiohttp, dotenv; print(discord.__version__)"
docker run --rm --entrypoint sh tkb-bot:local -c 'test "$PYTHONUNBUFFERED" = "1" && test "$(id -u)" = "10001" && test ! -e /app/.env && test -z "$(find /app -name ".env*" -print -quit)" && test ! -e /app/tests && test ! -e /app/.git && echo OK'
```
Expected: Python 3.11.x; `ffmpeg version ...`; `deno 2.9.9 ...`; versi yt-dlp; versi discord.py dan exit 0; terakhir `OK`.

- [ ] **Step 5: Verifikasi guard `TOKEN` kosong**

Run:
```bash
docker run --rm -e TOKEN= tkb-bot:local
echo "exit=$?"
```
Expected: log berisi `TOKEN belum diset. Isi file .env atau set environment variable TOKEN.` dan `exit=1`.

Jika `useradd` tidak tersedia di base image, ganti langkah pembuatan user dengan paket `passwd` atau cara lain yang tetap menghasilkan UID `10001`, lalu ulangi Step 3–5.

- [ ] **Step 6: Commit**

```bash
git add Dockerfile .dockerignore
git commit -m "feat(docker): add multi-stage bot image"
```

---

### Task 2: `docker-compose.yml` untuk deploy lokal

**Files:**
- Create: `docker-compose.yml`

**Interfaces:**
- Consumes: `Dockerfile` (build context `.`), `.env` host (`TOKEN` wajib; `SPOTIFY_CLIENT_ID`/`SPOTIFY_CLIENT_SECRET` opsional)
- Produces: service Compose `bot`, image `tkb-bot:local`, `restart: unless-stopped`, `init: true`, log rotasi

- [ ] **Step 1: Pastikan `.env` ada tanpa menimpa atau menampilkan isinya**

Run:
```bash
test -f .env || cp .env.example .env
chmod 600 .env
```
Expected: `.env` tetap ada; bila sebelumnya sudah ada, isinya tidak berubah.

- [ ] **Step 2: Buat `docker-compose.yml`**

```yaml
services:
  bot:
    build: .
    image: tkb-bot:local
    env_file:
      - .env
    restart: unless-stopped
    init: true
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"
```

- [ ] **Step 3: Validasi compose dan build lewat compose**

Run:
```bash
docker compose config --quiet
docker compose config --services
docker compose build
```
Expected: perintah pertama exit 0 tanpa output; kedua mencetak `bot`; ketiga sukses.

- [ ] **Step 4: Verifikasi guard lewat compose**

Run:
```bash
docker compose run --rm -e TOKEN= bot
echo "exit=$?"
```
Expected: log `TOKEN belum diset...` dan `exit=1` (tidak memakai token asli dan tidak menampilkan `.env`).

- [ ] **Step 5: Commit**

```bash
git add docker-compose.yml
git commit -m "feat(docker): add compose service for local deployment"
```

---

### Task 3: Dokumentasi dan verifikasi akhir

**Files:**
- Modify: `README.md` (tambah bagian `## Docker` setelah `## Menjalankan bot`, perbarui struktur)
- Modify: `AGENTS.md` (struktur proyek, perintah verifikasi Docker, roadmap deployment)
- Add (commit): `docs/superpowers/specs/2026-12-17-docker-deploy-design.md`, `docs/superpowers/plans/2026-12-17-docker-deploy.md`

**Interfaces:**
- Consumes: image dan compose dari Task 1–2
- Produces: dokumentasi deploy dan verifikasi

- [ ] **Step 1: Tambah bagian Docker di `README.md`**

Sisipkan setelah bagian "Menjalankan bot" (sebelum "## Struktur"):

````markdown
## Docker

Deploy di server dengan Docker Compose. Image di-build lokal dan konfigurasi tetap di `.env` host.

```bash
cp .env.example .env
chmod 600 .env
# isi TOKEN (dan credential Spotify bila ada)
docker compose up -d --build
docker compose logs -f bot
```

Menghentikan bot:

```bash
docker compose down
```

Catatan:
- Image multi-stage berbasis `python:3.11-slim` sudah berisi `ffmpeg` dan Deno untuk `yt-dlp`; dependency dipasang dari `pyproject.toml` + `poetry.lock` dan bot berjalan sebagai user non-root.
- `.env` dibaca lewat `env_file` Compose dan tidak ikut masuk image (`.dockerignore`); `.env` harus ada sebelum `docker compose up`.
- Tanpa volume/port; data lokasi sholat statis ada di dalam image.
- Log ke stdout/stderr dengan rotasi `json-file` (10 MB x 3).
- `TOKEN` kosong membuat container keluar dengan kode 1; dengan `restart: unless-stopped` Compose akan mencoba ulang.
- Setelah update kode: jalankan `docker compose up -d --build`.
````

Perbarui blok Struktur agar mencantumkan `Dockerfile`, `docker-compose.yml`, `.dockerignore`, dan `docs/superpowers/`.

- [ ] **Step 2: Perbarui `AGENTS.md`**

- Tambahkan `Dockerfile`, `docker-compose.yml`, `.dockerignore`, dan `docs/superpowers/` di bagian 3 Struktur Proyek.
- Di bagian 6 Verifikasi, tambahkan setelah cek cog:
  ```bash
  docker compose build
  docker compose config --quiet
  docker run --rm --entrypoint sh tkb-bot:local -c 'python --version && ffmpeg -version | head -n 1 && deno --version | head -n 1 && yt-dlp --version'
  docker run --rm -e TOKEN= tkb-bot:local; test $? -eq 1 && echo "guard OK"
  ```
- Di bagian 12, tambahkan ke "Sudah selesai": deployment Docker Compose lokal (`docker compose up -d --build`, `.env` host, image berisi ffmpeg + Deno, restart `unless-stopped`), dan sesuaikan baris roadmap Deployment.

- [ ] **Step 3: Verifikasi dokumentasi dan regresi**

Run:
```bash
grep -n '^## Docker' README.md
grep -n 'docker-compose.yml' AGENTS.md
poetry run pytest
poetry run python -m compileall -q main.py config.py utils.py cogs tests scripts
! git ls-files --error-unmatch .env >/dev/null 2>&1 && echo "not tracked"
```
Expected: grep menemukan heading/entri; seluruh pytest lulus; compileall exit 0; `.env` tidak ter-track (`not tracked`).

- [ ] **Step 4: Commit**

```bash
git add README.md AGENTS.md docs/superpowers/specs/2026-12-17-docker-deploy-design.md docs/superpowers/plans/2026-12-17-docker-deploy.md
git commit -m "docs(docker): document local compose deployment"
```
