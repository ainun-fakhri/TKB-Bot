# TKB Bot

Bot Discord untuk kelas TKB. Dibuat dengan [discord.py](https://github.com/Rapptz/discord.py) dan dikelola dengan [Poetry](https://python-poetry.org/).

## Command

Prefix default: `>`

| Command | Deskripsi |
|---|---|
| `>help` | Daftar command per kategori; pakai tombol halaman bila lebih dari satu |
| `>help <command>` | Detail penggunaan, alias, dan kategori satu command |
| `>ping` | Menampilkan latency bot |
| `>quote` (`>qo`) | Quote acak |
| `>cat` | Fakta menarik tentang kucing |
| `>sholat` | Jadwal sholat; pilih provinsi lalu kabupaten/kota lewat dropdown |
| `>nh` | Link nhentai acak (hanya channel NSFW) |
| `>nrp` | Daftar NRP dan nama mahasiswa |
| `>play <judul/link>` | Putar lagu dari judul, link YouTube, atau link Spotify |
| `>pause` | Jeda lagu |
| `>resume` | Lanjutkan lagu |
| `>skip` | Lewati ke lagu berikutnya |
| `>stop` | Hentikan musik dan hapus antrean |
| `>queue` | Lihat antrean lagu |
| `>np` | Lihat lagu yang sedang diputar |
| `>volume <0-100>` | Atur volume (0-100) |
| `>leave` | Bot keluar dari voice channel |

Hanya `>nrp` yang aktif di `cogs/productive.py`; command akademik lainnya masih dinonaktifkan (dikomentari).

**Musik (Tahap 2)**: `>play`, `pause`, `resume`, `skip`, `stop`, `queue`, `np`, `volume`, `leave` sudah aktif.
Putar lagu dari judul, link YouTube, atau link Spotify. Jika YouTube gagal, bot memakai
metadata Spotify untuk mencari di SoundCloud, lalu fallback langsung ke SoundCloud.

## Prasyarat

- Python **3.11+** (sudah diuji dengan Python 3.14)
- [Poetry](https://python-poetry.org/docs/#installation)
- **ffmpeg** (untuk musik): `sudo apt-get install ffmpeg` (Linux/WSL) atau `brew install ffmpeg` (macOS)
- Spotify API credential (opsional; musik bisa jalan tanpa ini)

## Setup

```bash
git clone <url-repo> TKB-Bot
cd TKB-Bot

# Gunakan interpreter Python yang tersedia
poetry env use python3

# Install dependency
poetry install
```

## Konfigurasi token dan credential

1. Salin `.env.example` menjadi `.env`, lalu isi token Discord:

   ```bash
   cp .env.example .env
   chmod 600 .env
   # edit .env dan isi TOKEN=...
   ```

2. Aktifkan **Message Content Intent** untuk bot di [Discord Developer Portal](https://discord.com/developers/applications) (tab Bot → Privileged Gateway Intents). Tanpa intent ini, command prefix `>` tidak akan terbaca.

3. (Opsional) Untuk metadata Spotify di jalur fallback, tambah credential di `.env`:

   ```bash
   SPOTIFY_CLIENT_ID=your_client_id
   SPOTIFY_CLIENT_SECRET=your_client_secret
   ```
   
   Dapatkan dari [Spotify Developer Dashboard](https://developer.spotify.com/dashboard). Tanpa credential, bot tetap memakai oEmbed Spotify untuk mendapatkan judul dan artis; musik tetap bisa jalan lewat YouTube/SoundCloud.

`main.py` memuat `.env` secara otomatis menggunakan `python-dotenv`. Environment variable `TOKEN` juga tetap bisa di-set langsung (misalnya lewat systemd atau Docker). Jika token pernah bocor, rotasi token di portal lalu perbarui `.env`.

## Menjalankan bot

```bash
poetry run python main.py
```

## Struktur

```
main.py            # entry point, load cogs, command ping
config.py          # konfigurasi terpusat (prefix, timezone, endpoint, cooldown)
utils.py           # helper murni tanpa I/O
cogs/
  fun.py           # command hiburan
  help.py          # daftar command per kategori + detail command
  music.py         # command musik (play, pause, skip, volume, dll)
  nsfw.py          # command NSFW (cek channel NSFW)
  productive.py    # command akademik (hanya nrp yang aktif)
  sholat.py        # jadwal sholat + dropdown provinsi/kota
data/
  sholat_locations.json # 38 provinsi dan 517 kab/kota
scripts/
  generate_sholat_locations.py # regenerasi data lokasi
tests/
  test_utils.py    # test pytest untuk helper murni
  test_help.py     # test helper command help
  test_music.py    # test klasifikasi input, metadata, fallback, antrean
pyproject.toml     # dependency Poetry
poetry.lock        # lockfile Poetry
```

## Data lokasi sholat

`>sholat` memakai API [myQuran v3](https://api.myquran.com/v3/doc) untuk jadwal
dan data statis `data/sholat_locations.json` untuk daftar provinsi serta
kabupaten/kota. Data statis diperlukan karena endpoint daftar kota v3 tidak
menyertakan provinsi.

Jika daftar kab/kota di API berubah, buat ulang datanya:

```bash
python3 scripts/generate_sholat_locations.py
```

Script tersebut mengambil daftar kota dari myQuran v3 dan memetakan provinsinya
dengan dataset wilayah Indonesia. Setelah regenerasi, jalankan test untuk
memastikan jumlah provinsi/kota dan ID tetap valid.

## Musik

`>play` memutar lagu dari judul, link YouTube, atau link Spotify. Bot harus berada di server
yang sama dan Anda harus di voice channel.

**Contoh**:
```
>play Semua tentang kita
>play https://www.youtube.com/watch?v=...
>play https://open.spotify.com/track/...
```

Fallback: YouTube → metadata Spotify (Web API/oEmbed) → SoundCloud → SoundCloud
langsung. Durasi lagu dibatasi max 10 menit; antrean max 50 track.

Credential Spotify opsional; tanpa credential bot memakai oEmbed untuk metadata.

Ekstraksi memakai `yt-dlp`. Jika YouTube/SoundCloud mengubah sistemnya dan lagu gagal
diekstrak, perbarui dependency dengan `poetry update yt-dlp`.

## Menjalankan test

```bash
poetry run pytest
```

## Catatan migrasi dari Replit

Konfigurasi khusus Replit (`.replit`, `replit.nix`, `.config/`, `keep_alive.py`) sudah dihapus. Bot sekarang dijalankan langsung sebagai proses Python biasa; tidak perlu Flask keep-alive atau port 8080.
