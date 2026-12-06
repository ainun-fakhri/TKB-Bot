# TKB Bot

Bot Discord untuk kelas TKB. Dibuat dengan [discord.py](https://github.com/Rapptz/discord.py) dan dikelola dengan [Poetry](https://python-poetry.org/).

## Command

Prefix default: `>`

| Command | Deskripsi |
|---|---|
| `>help` | Menampilkan daftar command |
| `>ping` | Menampilkan latency bot |
| `>quote` | Quote acak |
| `>cat` | Fakta menarik tentang kucing |
| `>sholat` | Jadwal sholat Kota Surabaya |
| `>nh` | Link nhentai acak (hanya channel NSFW) |
| `>nrp` | Daftar NRP dan nama mahasiswa |

Hanya `>nrp` yang aktif di `cogs/productive.py`; command akademik lainnya masih dinonaktifkan (dikomentari).

## Prasyarat

- Python **3.11+** (sudah diuji dengan Python 3.14)
- [Poetry](https://python-poetry.org/docs/#installation)

## Setup

```bash
git clone <url-repo> TKB-Bot
cd TKB-Bot

# Gunakan interpreter Python yang tersedia
poetry env use python3

# Install dependency
poetry install
```

## Konfigurasi token

1. Salin `.env.example` menjadi `.env`, lalu isi token Discord:

   ```bash
   cp .env.example .env
   chmod 600 .env
   # edit .env dan isi TOKEN=...
   ```

2. Aktifkan **Message Content Intent** untuk bot di [Discord Developer Portal](https://discord.com/developers/applications) (tab Bot → Privileged Gateway Intents). Tanpa intent ini, command prefix `>` tidak akan terbaca.

`main.py` memuat `.env` secara otomatis menggunakan `python-dotenv`. Environment variable `TOKEN` juga tetap bisa di-set langsung (misalnya lewat systemd atau Docker). Jika token pernah bocor, rotasi token di portal lalu perbarui `.env`.

## Menjalankan bot

```bash
poetry run python main.py
```

## Struktur

```
main.py            # entry point, load cogs, command help & ping
config.py          # konfigurasi terpusat (prefix, timezone, endpoint, cooldown)
utils.py           # helper murni tanpa I/O
cogs/
  fun.py           # command hiburan
  nsfw.py          # command NSFW (cek channel NSFW)
  productive.py    # command akademik (hanya nrp yang aktif)
tests/
  test_utils.py    # test pytest untuk helper murni
pyproject.toml     # dependency Poetry
poetry.lock        # lockfile Poetry
```

## Menjalankan test

```bash
poetry run pytest
```

## Catatan migrasi dari Replit

Konfigurasi khusus Replit (`.replit`, `replit.nix`, `.config/`, `keep_alive.py`) sudah dihapus. Bot sekarang dijalankan langsung sebagai proses Python biasa; tidak perlu Flask keep-alive atau port 8080.
