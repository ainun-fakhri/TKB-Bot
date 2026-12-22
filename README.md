# TKB Bot

Bot Discord untuk kelas TKB. Dibuat dengan [discord.py](https://github.com/Rapptz/discord.py). Poetry dipakai untuk development; deployment Python non-Docker memakai `requirements.txt`.

## Command

Prefix default: `>`. Semua command di bawah juga tersedia sebagai slash command dengan nama utama yang sama, misalnya `/help`, `/play`, `/sholat`, dan `/skip`; alias seperti `>qo`, `>p`, `>q`, atau `>ap` hanya berlaku untuk prefix `>`. Parameter slash memakai nama yang sama dengan parameter command, misalnya `/play query:...`, `/volume level:50`, `/remove position:2`, `/autoplay action:on`, atau `/help name:play`.

| Command | Deskripsi |
|---|---|
| `>help` | Daftar command per kategori dengan dropdown; pilih kategori untuk lihat (5 max per halaman) |
| `>help <command>` | Detail penggunaan, alias, dan kategori satu command |
| `>ping` | Menampilkan latency bot |
| `>quote` (`>qo`) | Quote acak |
| `>cat` | Fakta menarik tentang kucing |
| `>sholat` | Jadwal sholat; pilih provinsi lalu kabupaten/kota lewat dropdown |
| `>nh` | Link nhentai acak (hanya channel NSFW) |
| `>nrp` | Daftar NRP dan nama mahasiswa |
| `>play <judul/link/playlist>` (`>p`) | Putar lagu dari judul, link YouTube, link Spotify, atau playlist YouTube/Spotify |
| `>join` | Bot bergabung ke voice channel Anda |
| `>pause` | Jeda lagu |
| `>resume` | Lanjutkan lagu |
| `>skip` | Lewati lagu; pemutar langsung skip, non-pemutar vote lewat tombol |
| `>forceskip` (`>fs`) | Lewati lagu segera tanpa vote (admin/owner server) |
| `>stop` | Hentikan musik dan hapus antrean |
| `>queue` (`>q`) | Lihat antrean lagu dengan pagination |
| `>np` | Lihat lagu yang sedang diputar |
| `>volume <0-100>` (`>vol`) | Atur volume (0-100) |
| `>leave` | Bot keluar dari voice channel |
| `>remove <nomor>` | Hapus lagu dari antrean berdasarkan nomor |
| `>shuffle` | Acak urutan antrean lagu |
| `>autoplay` (`>ap`) | Nyalakan/matikan rekomendasi YouTube otomatis saat antrean habis; `on`, `off`, atau `status` |

Hanya `>nrp` yang tersedia di `cogs/productive.py`; command akademik lain sudah dihapus.

**Fitur musik**: `>play`, `>join`, `>pause`, `>resume`, `>skip`, `>forceskip` (`>fs`), `>stop`, `>queue`, `>np`, `>volume`, `>leave`, `>remove`, `>shuffle`, dan `>autoplay` (`>ap`) sudah aktif.
Putar lagu dari judul, link YouTube, atau link Spotify. Jika YouTube gagal, bot memakai
metadata Spotify untuk mencari di SoundCloud, lalu fallback langsung ke SoundCloud.

## Encoding pesan Discord

Emoji/emoticon di source code ditulis sebagai escape Unicode ASCII, misalnya `\\u2705` atau `\\U0001f3b5`. Python menerjemahkannya saat runtime, sehingga output Discord tetap menampilkan emoji asli tanpa karakter emoji literal di source.

## Prasyarat

- Python **3.11+** (sudah diuji dengan Python 3.14)
- [Poetry](https://python-poetry.org/docs/#installation) untuk development lokal
- `requirements.txt` untuk deployment Python tanpa Docker
- **ffmpeg** (untuk musik): `sudo apt-get install ffmpeg` (Linux/WSL) atau `brew install ffmpeg` (macOS). Pastikan tersedia di `PATH`.
- Spotify API credential (opsional; tanpa credential metadata memakai oEmbed).

## Permission Discord

Undang bot dengan scope OAuth2 `bot` dan `applications.commands` agar slash
command tersedia di server. Permission minimal bot:

| Permission | Kegunaan |
|---|---|
| `View Channels` | Bot bisa melihat channel |
| `Send Messages` | Mengirim balasan command dan slash |
| `Embed Links` | Mengirim embed help, jadwal sholat, dan musik |
| `Read Message History` | Disarankan untuk membalas dan membaca konteks |
| `Send Messages in Threads` | Opsional jika command dipakai di thread |
| `Connect` | Masuk ke voice channel untuk fitur musik |
| `Speak` | Memutar audio di voice channel |

User yang menjalankan slash command juga membutuhkan `Send Messages` dan
`Use Application Commands` di channel tersebut. Bot tidak perlu diberi
`Administrator`.

Jika muncul `Missing Permissions` (403/50013), periksa role bot di **Server
Settings → Roles**, overwrite **Edit Channel → Permissions** (termasuk category
channel), dan **Server Settings → Integrations**. Invite ulang bot tidak perlu
kick; Discord memperbarui permission role terkelola bot sesuai URL invite, tetapi
tidak mengubah overwrite channel/category.

## Setup

```bash
git clone https://github.com/ainun-fakhri/TKB-Bot.git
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

2. Aktifkan **Message Content Intent** untuk bot di [Discord Developer Portal](https://discord.com/developers/applications) (tab Bot → Privileged Gateway Intents). Tanpa intent ini, command prefix `>` tidak akan terbaca. Pastikan bot diundang dengan scope `bot` dan `applications.commands` agar slash command tersedia di server (lihat [Permission Discord](#permission-discord)). Saat bot login, `setup_hook` memuat semua cog lalu menyinkronkan slash command global secara otomatis; perubahan slash command bisa membutuhkan waktu propagasi dari Discord.

3. (Opsional) Untuk metadata Spotify di jalur fallback, tambah credential di `.env`:

   ```bash
   SPOTIFY_CLIENT_ID=your_client_id
   SPOTIFY_CLIENT_SECRET=your_client_secret
   ```
   
   Dapatkan dari [Spotify Developer Dashboard](https://developer.spotify.com/dashboard). Tanpa credential, bot tetap memakai oEmbed Spotify untuk mendapatkan judul lagu; musik tetap bisa jalan lewat YouTube/SoundCloud.

`main.py` memuat `.env` secara otomatis menggunakan `python-dotenv`. Environment variable `TOKEN` juga tetap bisa di-set langsung (misalnya lewat systemd atau Docker). Jika token pernah bocor, rotasi token di portal lalu perbarui `.env`.

## Menjalankan bot

```bash
poetry run python main.py
```

Saat login, bot memuat cog dan menyinkronkan slash command (`Synced N slash command(s)` di log). Jika sinkronisasi gagal (misalnya jaringan bermasalah), bot tetap berjalan dan error dicatat di log.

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

## Runbook operator

### Restart dan update kode

Docker Compose:

```bash
git pull
docker compose up -d --build
docker compose logs -f bot
```

Server non-Docker/systemd (ganti `tkb-bot` dengan nama service):

```bash
poetry install --no-root
sudo systemctl restart tkb-bot
journalctl -u tkb-bot -f
```

Update dependency:

```bash
poetry update <paket>
# atau setelah mengubah pyproject.toml
poetry lock
poetry run pytest
```

Jika dependency berubah, sinkronkan `requirements.txt` dengan `pyproject.toml`
(test packaging akan gagal bila tidak sinkron), lalu restart atau build ulang bot.

### Rollback

Rollback kode ke commit stabil:

```bash
git revert <commit>
# atau checkout commit yang diketahui stabil
docker compose up -d --build
```

Untuk deployment non-Docker, jalankan `poetry install --no-root` lalu restart
service.

Rollback dependency:

```bash
poetry add "nama-paket==versi-lama"
poetry run pytest
```

Commit perubahan `pyproject.toml` dan `poetry.lock`, sinkronkan
`requirements.txt`, lalu build/restart. Untuk `yt-dlp`, ikuti runbook khusus di
bagian update `yt-dlp`.

### Verifikasi ffmpeg dan Deno

Docker:

```bash
docker compose exec bot ffmpeg -version
docker compose exec bot deno --version
```

Non-Docker:

```bash
ffmpeg -version
deno --version
```

Pastikan `PATH` service systemd mencakup lokasi `ffmpeg`. Jika `ffmpeg` tidak
tersedia, bot tetap bisa online tetapi join voice tanpa suara atau mencatat
`ffmpeg not found`.

## Struktur

```
main.py            # entry point, load cogs, sinkronisasi slash command, ping
config.py          # konfigurasi terpusat (prefix, timezone, endpoint, cooldown)
utils.py           # helper murni tanpa I/O
cogs/
  fun.py           # command hiburan
  help.py          # daftar command per kategori + detail command
  music/           # package cog musik
    __init__.py    # setup() dan re-export API publik
    cog.py         # class Music, lifecycle client, get_player
    models.py      # Track dan MusicPlayer per guild
    tracks.py      # helper murni parsing track
    extraction.py  # ekstraksi YouTube/Spotify/SoundCloud, resolve, prefetch
    autoplay.py    # autoplay rekomendasi YouTube
    voice.py       # koneksi/pemulihan voice, join/leave
    playback.py    # loop pemutaran, playlist, play/pause/resume/stop
    skip_vote.py   # vote skip, skip, forceskip
    queue.py       # antrean, nowplaying, shuffle, volume, remove
  nsfw.py          # command NSFW (cek channel NSFW)
  productive.py    # command akademik (hanya nrp yang aktif)
  sholat.py        # jadwal sholat + dropdown provinsi/kota
data/
  sholat_locations.json # 38 provinsi dan 517 kab/kota
scripts/
  generate_sholat_locations.py # regenerasi data lokasi
  check_music.py               # smoke test ekstraksi musik
tests/
  test_utils.py    # test pytest untuk helper murni
  test_help.py     # test helper command help
  test_music.py    # test klasifikasi input, metadata, antrean, track lazy, prefetch
  test_music_package.py # test loader package cog dan registrasi command musik
  test_skip_vote.py # test logika vote skip
  test_fun.py      # test offline command quote dan cat
  test_sholat.py   # test offline lokasi, embed, fallback jadwal sholat
  test_main.py     # test offline on_command_error
  test_hybrid.py   # test registrasi slash/hybrid command dan sinkronisasi tree
  test_packaging.py # test sinkronisasi requirements.txt
docs/
  rencana-selesai.md # arsip rencana yang sudah diimplementasikan
.github/workflows/ci.yml # CI: compile, lint, format check, pytest (Python 3.11 & 3.14)
.pre-commit-config.yaml  # hook Ruff dan pytest sebelum commit
Dockerfile         # multi-stage image runtime
.dockerignore      # file yang dikecualikan dari build context
docker-compose.yml # deploy lokal dengan Docker Compose
pyproject.toml     # metadata, dependency, konfigurasi pytest dan ruff
poetry.lock        # lockfile Poetry
requirements.txt   # dependency untuk deployment Python non-Docker
```

## Data lokasi sholat

`>sholat` (atau `/sholat`) memakai API [myQuran v3](https://api.myquran.com/v3/doc) untuk jadwal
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

### Penggunaan

`>play` memutar lagu dari judul, link YouTube, link Spotify, atau playlist YouTube/Spotify. Untuk pencarian judul, bot memakai hasil teratas pencarian YouTube (`ytsearch`) lalu jatuh ke SoundCloud bila tidak ada hasil. Link langsung tetap diputar sesuai URL pengguna. Pengguna dan bot
harus berada di voice channel yang sama. Bot memerlukan permission **Connect** dan
**Speak** di voice channel tersebut. Command kontrol seperti `>leave` hanya bisa
dipakai oleh pengguna yang berada di voice channel yang sama dengan bot. Daftar
command lengkap ada di tabel Command di atas.

### Skip dan vote

`>skip` oleh pemutar lagu (orang yang menjalankan `>play` untuk lagu itu)
langsung melewati lagu. Anggota lain memulai vote lewat tombol; vote lolos
bila mencapai mayoritas ketat anggota manusia di voice channel bot. Di channel
dua orang, non-pemutar tidak bisa melewati lagu sendirian. Bila pemutar tidak
berada di voice channel, `>skip` oleh anggota yang tersisa langsung berlaku.
Admin dan owner server dapat memakai `>forceskip` (`>fs`) untuk melewati vote.

```text
>play Semua tentang kita
>play https://www.youtube.com/watch?v=...
>play https://open.spotify.com/track/...
>play https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf
>play https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M
```

Embed "Sekarang diputar", "Ditambahkan ke antrean", dan `>np` menampilkan judul
sebagai tautan ke halaman lagu (YouTube/SoundCloud), bukan URL stream langsung
`googlevideo.com` yang dipakai bot untuk memutar audio.

### Playlist

`>play` mendukung YouTube playlist dan Spotify playlist. Bot mengambil daftar
ringan playlist, langsung menampilkan semua lagu di antrean, dan memutar lagu
pertama tanpa menunggu seluruh playlist diekstrak. Stream tiap lagu dicari saat
giliran diputar; tiga lagu berikutnya disiapkan di latar belakang (prefetch)
agar pergantian lagu tetap mulus. Track yang tidak tersedia atau terlalu panjang
dilewati saat giliran dengan pesan yang jelas.

**Perilaku playlist YouTube:**
- Satu request daftar flat (timeout 20 detik), tanpa ekstraksi per video
- Ekstraksi flat dibatasi `playlistend` sebesar kapasitas antrean tersisa
- Judul, durasi, uploader, dan thumbnail langsung masuk antrean
- Track >15 menit yang durasinya diketahui dibuang saat memuat daftar
- Track unavailable atau >15 menit yang baru diketahui saat resolve dilewati
- Bila antrean penuh, pemuatan playlist ditolak lebih dulu
- Bila banyak entri awal difilter, antrean bisa terisi sedikit di bawah
  kapasitas meski ada lagu valid setelah batas `playlistend`

**Perilaku playlist Spotify:**
- Metadata diambil via Web API sampai kapasitas antrean tersisa
- Pagination memakai jumlah item yang benar-benar dikembalikan, bukan ukuran
  halaman, sehingga entri tidak terlewat saat antrean sebagian terisi
- Setiap metadata langsung menjadi entri antrean (belum resolved)
- Stream di-resolve ke YouTube/SoundCloud saat giliran
- Track unavailable atau >15 menit dilewati saat giliran
- Bila antrean penuh, pemuatan playlist ditolak lebih dulu

**Ringkasan dan pemulihan:**
- Embed ringkasan menampilkan jumlah track ditambahkan, isi antrean, dan
  jumlah track dilewati
- Bila voice terputus saat sebuah lagu sedang disiapkan, bot mencoba
  menyambung ulang lalu melanjutkan lagu itu (tidak pernah diputar dua kali)

### Autoplay

`>autoplay on` (`>ap on`) menyalakan rekomendasi otomatis; `>autoplay off`
mematikannya dan `>autoplay status` menampilkan keadaannya. Tanpa argumen,
command ini menjadi toggle. Autoplay hanya bisa dinyalakan saat bot sudah berada
di voice channel dan pengguna berada di channel yang sama.

Saat antrean kosong dan autoplay aktif, bot mengambil YouTube Mix dari **lagu
terbaru yang diputar** (termasuk setelah `>stop` lalu `>play` lagu baru) dan
menambahkan **2 lagu rekomendasi**. Stream tiap lagu baru dicari saat giliran,
sama seperti playlist. Lagu yang tersedia, tidak live, tidak duplikat, dan tidak
melebihi batas durasi diprioritaskan; bila mix tidak menghasilkan kandidat, bot
mencoba pencarian judul sebagai fallback. Bila tetap tidak ada, musik berhenti
dengan pesan.

- `>stop` hanya menghentikan lagu; autoplay tetap aktif dan akan mengisi ulang
  antrean saat lagu baru diputar.
- Lagu rekomendasi autoplay tidak ditampilkan di `>queue` dan tidak dihitung
  sebagai posisi `>remove`; antrean yang terlihat hanya berisi permintaan pengguna.
- Permintaan pengguna lewat `>play` atau playlist membuang rekomendasi autoplay
  lama dari antrean, lalu urutan antar pengguna tetap FIFO. Rekomendasi
  berikutnya diambil dari lagu baru yang diputar pengguna sebagai seed.
- Keluar dari voice channel (termasuk disconnect otomatis karena channel kosong
  atau gagal memulihkan koneksi) mematikan autoplay dan membersihkan riwayatnya;
  nyalakan ulang setelah `>join`.
- Riwayat lagu yang sudah diputar dibatasi agar rekomendasi tidak berulang, dan
  state autoplay disimpan di memori sehingga hilang saat bot restart.

### Urutan sumber dan batasan

1. **Playlist YouTube**: daftar flat → stream per lagu saat giliran
2. **Playlist Spotify**: metadata → stream per lagu saat giliran
3. **Single track YouTube**: stream via yt-dlp
4. **Single track Spotify**: metadata Spotify → YouTube (`ytsearch`) → SoundCloud
5. **Judul/search**: YouTube (`ytsearch`) → SoundCloud (`scsearch`)

| Item | Nilai |
|---|---|
| Antrean per guild | 100 track |
| Autoplay per refill | 2 track |
| Autoplay mix | hingga 25 entri |
| Riwayat autoplay | 200 ID |
| Prefetch playlist | 3 track ke depan |
| Timeout daftar playlist | 20 detik |
| Durasi maksimum | 15 menit (durasi tidak diketahui tetap dicoba) |
| Volume default | 100 |
| Idle disconnect | 5 menit setelah antrean habis; bot mengirim notifikasi ke channel teks terakhir sebelum keluar |
| Empty channel disconnect | 3 menit setelah tidak ada pengguna selain bot |
| Pemutar | satu `MusicPlayer` per guild |

Credential Spotify opsional. Dengan credential, metadata memakai Web API (judul,
artis, durasi, cover). Tanpa credential, bot memakai oEmbed yang hanya menyertakan
judul dan cover.

### Verifikasi ekstraksi

Script smoke test tidak memerlukan token Discord:

```bash
# Cek YouTube + SoundCloud dengan lagu default
poetry run python scripts/check_music.py

# Cek satu sumber dan judul tertentu
poetry run python scripts/check_music.py --source youtube "Semua Tentang Kita"

# Cek metadata Spotify (Web API bila credential tersedia, jika tidak oEmbed)
poetry run python scripts/check_music.py --spotify https://open.spotify.com/track/...
```

Script mengembalikan exit code 1 bila ada sumber yang gagal. Jalankan sebelum dan
sesudah update `yt-dlp`.

### Runbook: update yt-dlp

`yt-dlp` perlu diperbarui ketika YouTube/SoundCloud berubah. Gejala versi usang
biasanya `Requested format is not available` atau `No suitable extractor`.

1. Catat versi saat ini dan pastikan baseline sehat:

   ```bash
   poetry run yt-dlp --version
   poetry run python scripts/check_music.py
   ```

2. Perbarui dependency:

   ```bash
   poetry update yt-dlp
   ```

   `pyproject.toml` memakai batas bawah `yt-dlp >= 2026.12.6` agar rilis CalVer
   berikutnya bisa diambil tanpa mengubah constraint.

3. Verifikasi ulang sebelum restart:

   ```bash
   poetry run python scripts/check_music.py
   poetry run pytest
   ```

4. Commit `pyproject.toml` dan `poetry.lock` dengan pesan
   `build(deps): update yt-dlp`, lalu restart proses bot (misalnya `Ctrl+C` lalu
   `poetry run python main.py`, atau service manager yang dipakai).

5. Rollback bila update justru merusak ekstraksi:

   ```bash
   poetry add "yt-dlp==<versi-lama>"
   poetry run python scripts/check_music.py
   ```

   Setelah verifikasi, commit perubahan `pyproject.toml` dan `poetry.lock`.

### Troubleshooting musik

| Gejala | Penyebab umum | Solusi |
|---|---|---|
| `Requested format is not available`, `No suitable extractor`, atau lagu tidak ditemukan | `yt-dlp` usang atau situs sumber berubah | Jalankan runbook update `yt-dlp` di atas |
| `Sign in to confirm you're not a bot` | YouTube memblokir IP datacenter/VPN | Perbarui `yt-dlp` dulu; jika tetap, jalankan dari IP rumahan atau tunggu. Cookie browser belum didukung |
| Bot join voice tetapi tidak ada suara | `ffmpeg` tidak terpasang atau tidak ada di `PATH` | Jalankan `ffmpeg -version`, install bila perlu, lalu restart bot |
| Bot join, embed lagu muncul, tetapi semua orang tidak mendengar apa pun | Kombinasi `discord.py 2.7.1` + `davey 0.2.x`: DAVE (E2EE) tidak pernah siap sehingga audio dibuang client Discord. Cek log `Memutar ... dave=1` lalu status `can_encrypt`; bila `False` terus | Pin `davey>=0.1.7,<0.2.0` di `pyproject.toml` (sudah dipin di repo). Jalankan `poetry lock` + `poetry install` lalu restart bot. Lepas pin setelah discord.py mendukung davey 0.2 (Rapptz/discord.py#10548) |
| `Error: ffmpeg not found` di log | Sama seperti di atas | Install `ffmpeg` dan pastikan service memakai `PATH` yang benar |
| Bot keluar sendiri setelah lagu selesai | Idle disconnect 5 menit | Normal; tambah lagu sebelum waktu habis |
| Bot keluar sendiri padahal belum 5 menit | Tidak ada pengguna lain di voice channel selama 3 menit | Normal; bot disconnect otomatis dari channel kosong. `>join` lagi untuk kembali |
| `Antrean penuh (100 track)` | Batas antrean | Tunggu, `>skip`, atau `>stop` |
| Spotify `401`/`403`/`429` | Credential salah, kedaluwarsa, atau rate limit | Perbaiki credential di `.env`; tanpa credential bot tetap memakai oEmbed |
| Metadata Spotify tanpa artis | oEmbed hanya menyertakan judul | Isi `SPOTIFY_CLIENT_ID`/`SPOTIFY_CLIENT_SECRET` untuk metadata lengkap |
| Log `ffmpeg process ... return code of 8` dan lagu langsung loncat | URL stream sementara (`googlevideo`) ditolak (HTTP 403) atau kedaluwarsa | Bot otomatis resolve ulang URL dan mencoba sekali lagi; jika masih gagal lagu dilewati dengan pesan. Untuk mengurangi frekuensi, perbarui `yt-dlp` dan jangan menahan antrean terlalu lama dalam keadaan `>pause` |

Log musik memakai logger `tkb-bot.music`, sehingga error ekstraksi dan playback
bisa difilter dari log utama.

## Kualitas kode dan test

Jalankan pemeriksaan yang sama dengan CI secara lokal:

```bash
poetry check --lock
poetry run ruff check .
poetry run ruff format --check .
poetry run pytest
```

Pasang hook pre-commit agar Ruff dan pytest berjalan sebelum setiap commit:

```bash
poetry run pre-commit install
poetry run pre-commit run --all-files
```

GitHub Actions menjalankan `poetry check --lock`, `compileall`, `ruff check`,
`ruff format --check`, dan `pytest` pada Python 3.11 dan 3.14 untuk push ke `main`
serta pull request. Test juga memeriksa agar `requirements.txt` tetap sinkron
dengan dependency di `pyproject.toml`.

Dependabot berjalan mingguan untuk dependency Python
(`pyproject.toml`/`poetry.lock`/`requirements.txt`), GitHub Actions, dan hook
pre-commit. PR Dependabot wajib lolos CI; jika `poetry.lock` berubah, pastikan
`requirements.txt` tetap sinkron dengan `pyproject.toml`.
CI tidak membutuhkan token Discord, jaringan, atau `ffmpeg`. Test musik memakai
`AudioSource` palsu, sedangkan smoke test `scripts/check_music.py` tetap
dijalankan manual. `ffmpeg` hanya diperlukan saat bot benar-benar memutar audio.
