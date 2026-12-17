# AGENTS.md

Dokumen ini adalah panduan kerja untuk agent AI yang berkontribusi pada **TKB-Bot**.
Baca dokumen ini sebelum mengubah kode, dependency, atau konfigurasi.

## 1. Ringkasan Proyek

TKB-Bot adalah bot Discord untuk kelas TKB. Bot berjalan sebagai proses Python biasa
di homeserver, tanpa konfigurasi Replit lagi.

- Prefix command: `>`
- Entry point: `main.py`
- Arsitektur: Discord bot berbasis cog (`discord.ext.commands.Cog`)
- Runtime: Python 3.11+ (sudah diuji dengan Python 3.14)
- Dependency manager: Poetry lokal; `requirements.txt` untuk deployment Python non-Docker
- HTTP client: `aiohttp` (async), bukan `requests`
- Environment: `.env` dimuat otomatis dengan `python-dotenv`

## 2. Stack dan Dependency

Dependency utama ada di `pyproject.toml`:

- `discord.py` (`^2.3.2`, lockfile saat ini 2.7.1)
- `aiohttp` (`^3.14`)
- `python-dotenv` (`^1.0`)
- `pytest` (`^9.2`, grup dev) — untuk test fungsi murni

Zona waktu memakai `zoneinfo` dari stdlib; dependency `pytz` sudah dihapus.
Lint (`ruff`), pre-commit, dan CI belum ditambahkan.

## 3. Struktur Proyek

```text
Dockerfile              # multi-stage image runtime
.dockerignore           # file yang dikecualikan dari build context
docker-compose.yml      # deploy lokal dengan Docker Compose
main.py                 # entry point, intents, loader cog, ping, error handler
config.py               # konfigurasi terpusat (prefix, timezone, endpoint, cooldown)
utils.py                # helper murni tanpa I/O (ID galeri, formatter, helper help)
cogs/
  fun.py                # command hiburan dan API eksternal
  help.py               # daftar command per kategori + detail command
  music/                # package cog musik (satu file per fitur)
    __init__.py         # setup() dan re-export API publik
    cog.py              # class Music, lifecycle client, get_player
    models.py           # Track dan MusicPlayer per guild
    tracks.py           # helper murni parsing track
    extraction.py       # ekstraksi YouTube/Spotify/SoundCloud, resolve, prefetch
    autoplay.py         # autoplay rekomendasi YouTube
    voice.py            # koneksi/pemulihan voice, listener, join/leave
    playback.py         # loop pemutaran, playlist, play/pause/resume/stop
    skip_vote.py        # SkipVoteView, vote skip, skip, forceskip
    queue.py            # MusicQueueView, antrean, nowplaying, shuffle, volume, remove
  nsfw.py               # command NSFW, hanya untuk channel bertanda NSFW
  productive.py         # command akademik (hanya nrp yang aktif)
  sholat.py             # jadwal sholat + dropdown provinsi/kota
data/
  sholat_locations.json # 38 provinsi dan 517 kab/kota untuk dropdown
scripts/
  generate_sholat_locations.py # alat dev untuk regenerasi data lokasi
  check_music.py        # smoke test ekstraksi YouTube/SoundCloud/Spotify
tests/
  test_utils.py         # test pytest untuk helper murni dan konfigurasi
  test_help.py          # test helper command help dan pemetaan kategori
  test_music.py         # test klasifikasi input, metadata Spotify, antrean, track lazy
  test_music_package.py # test loader package cog dan registrasi command musik
.env.example            # template environment
.gitignore              # .env dan file lokal tidak boleh masuk Git
README.md               # dokumentasi untuk manusia
poetry.lock             # lockfile dependency Poetry
pyproject.toml          # metadata dan dependency Poetry
requirements.txt        # dependency deployment Python non-Docker
docs/superpowers/       # design dan plan perubahan berbasis skill
```

## 4. Setup Lokal

```bash
poetry env use python3
poetry install --no-root
cp .env.example .env
chmod 600 .env
```

Deployment Python non-Docker memakai `requirements.txt` dari root project. Bot-Hosting memakai runtime Python, entry file `main.py`, dan environment variable `TOKEN` sebagai secret; `.env` tidak perlu di-upload.

Pastikan `poetry` tersedia di `PATH`. Jika belum, install sesuai dokumentasi resmi
Poetry terlebih dahulu.

## 5. Konfigurasi dan Rahasia

- `TOKEN` wajib diisi di `.env`.
- `TOKEN` harus berupa **Bot Token Discord** dari Developer Portal → Applications →
  Bot → Reset Token.
- **Bukan** Client Secret, Application ID, Public Key, atau API key layanan lain.
- Bot Token Discord biasanya terdiri dari 3 bagian yang dipisahkan titik.
- Aktifkan **Message Content Intent** di Developer Portal (tab Bot → Privileged
  Gateway Intents). Tanpa intent ini, command prefix `>` tidak akan terbaca.
- Jangan pernah commit `.env`, token, atau data pribadi.
- `.env` harus memiliki permission `600`.
- Jika token pernah bocor, rotasi token di Developer Portal.

## 6. Menjalankan dan Verifikasi

Menjalankan bot:

```bash
poetry run python main.py
```

Cek sintaks:

```bash
poetry run python -m compileall -q main.py config.py utils.py cogs tests scripts
```

Jalankan test:

```bash
poetry run pytest
```

Verifikasi Docker:

```bash
docker compose config --quiet
docker compose build
docker run --rm --entrypoint sh tkb-bot:local -c 'python --version && ffmpeg -version | head -n 1 && deno --version | head -n 1 && yt-dlp --version'
docker run --rm -e TOKEN= tkb-bot:local; test $? -eq 1 && echo "guard OK"
```

Deploy lokal:

```bash
docker compose up -d --build
docker compose logs -f bot
docker compose down
```

Cek ekstraksi musik tanpa token Discord (butuh jaringan dan `ffmpeg` hanya untuk playback):

```bash
poetry run python scripts/check_music.py
poetry run python scripts/check_music.py --source youtube "Semua Tentang Kita"
poetry run python scripts/check_music.py --spotify https://open.spotify.com/track/...
```

Cek semua cog bisa dimuat tanpa connect ke Discord:

```bash
poetry run python - <<'PY'
import asyncio
import main

async def check():
    await main.load()
    print("commands:", sorted(c.name for c in main.client.commands))
    print("cogs:", sorted(main.client.cogs))
    cog = main.client.get_cog("Fun")
    await cog.cog_unload()
    await main.client.close()

asyncio.run(check())
PY
```

Cek guard token (harus exit code 1 dan tidak connect):

```bash
TOKEN= poetry run python main.py
```

Jangan menjalankan bot dengan token asli di CI atau automated test.

## 7. Alur Arsitektur

```text
python main.py
  -> load .env
  -> setup logging
  -> buat Bot dengan Intents.default() + message_content
  -> main()
       -> validasi TOKEN
       -> load semua cogs/*.py
       -> client.start(TOKEN)
  -> on_ready: log bot online
  -> pesan ">command" -> dispatch ke command/cog
```

Setiap file cog harus menyediakan:

```python
async def setup(client):
    await client.add_cog(NamaCog(client))
```

Command `help` ada di `cogs/help.py` dan dibangun dari registry `client.commands`.
Agar muncul dengan deskripsi yang benar, setiap command wajib memiliki `help=` atau
docstring. Setiap command dikelompokkan berdasarkan nama cog melalui
`HELP_CATEGORY_NAMES` di `config.py`; command baru otomatis muncul di `>help`.
Kategori yang lebih dari 5 command dipecah menjadi beberapa halaman. Command `>help`
menampilkan dropdown kategori untuk memilih kategori terlebih dahulu (5 command per halaman).
`>help <command>` menampilkan detail penggunaan, alias, dan kategori command tersebut.

## 8. Konvensi Kode

- Gunakan `async`/`await` untuk semua I/O.
- Jangan memakai `requests` di dalam command async; gunakan `aiohttp`.
- Gunakan shared `aiohttp.ClientSession` di cog dan tutup di `cog_unload()`.
- Selalu set timeout untuk request eksternal (saat ini 10 detik).
- Bungkus request API dengan `try/except`, log exception, dan kirim pesan fallback
  yang ramah ke user.
- Gunakan `logging`, bukan `print`.
- Gunakan `pathlib.Path` untuk path, jangan bergantung pada current working directory.
- Gunakan intent minimal; jangan memakai `discord.Intents.all()` tanpa alasan kuat.
- Tambahkan `help=` pada setiap command.
- Gunakan cooldown untuk command yang memanggil API eksternal.
- Pertahankan pengecekan NSFW untuk command `nh`.
- Utamakan perubahan kecil dan terfokus.

## 9. Menambah Command atau Cog

1. Buat file baru di `cogs/`.
2. Buat class turunan `commands.Cog`.
3. Tambahkan `help=` pada setiap command.
4. Sediakan fungsi `async def setup(client)`.
5. Jika memanggil API eksternal, gunakan pola async + timeout + error handling +
   cooldown yang sudah ada di `cogs/fun.py`.
6. Tambahkan nama cog ke `HELP_CATEGORY_NAMES` di `config.py` agar command muncul
   di kategori `>help` yang sesuai (tanpa itu, nama cog dipakai sebagai kategori).
7. Uji dengan script load cog di bagian verifikasi.
8. Perbarui `README.md` dan daftar command jika perlu.

## 10. Git dan Commit

Gunakan **Conventional Commits**:

```text
feat(scope): menambah fitur
fix(scope): memperbaiki bug
chore(scope): pekerjaan maintenance
docs: dokumentasi
build(deps): dependency atau build system
refactor(scope): refactor tanpa mengubah perilaku
test(scope): menambah atau memperbaiki test
```

Contoh:

```text
fix(fun): handle timeout on external API
feat(sholat): allow configurable city
docs: add agent guidelines
```

Aturan:

- Satu commit untuk satu perubahan logis.
- Jangan commit `.env` atau file berisi rahasia.
- Jalankan verifikasi sebelum commit.
- Jangan menulis ulang history yang sudah di-push tanpa persetujuan.

## 11. Known Issues dan Batasan

- `cogs/productive.py`: hanya command `nrp` yang aktif; command lain masih dikomentari.
  File ini memuat kontak dosen dan NRP mahasiswa sehingga perlu evaluasi sebelum
  command lain diaktifkan.
- Response API `quote`, `cat`, dan `sholat` sudah divalidasi strukturnya.
- `sholat` memakai API myquran v3 dan dropdown provinsi → kab/kota. Data lokasi
  disimpan statis di `data/sholat_locations.json` karena endpoint daftar kota v3
  tidak menyertakan provinsi.
- Discord hanya mengizinkan 25 opsi per `Select`, sehingga daftar provinsi dan
  kota dipaginasi dengan tombol Sebelumnya/Berikutnya.
- `quote` bergantung pada ZenQuotes yang memiliki rate limit; sudah dimitigasi cache
  60 detik dan fallback ke quote lama saat API gagal.
- Fitur musik bergantung pada `yt-dlp`; YouTube/SoundCloud bisa berubah kapan saja.
  Pencarian judul memakai hasil teratas `ytsearch` YouTube lalu jatuh ke SoundCloud;
  belum ada pemeringkatan metadata. Jalankan `scripts/check_music.py` sebelum/sesudah
  update dan ikuti runbook di README.
- Spotify Web API hanya dipakai bila `SPOTIFY_CLIENT_ID` dan `SPOTIFY_CLIENT_SECRET`
  diisi. Tanpa credential, metadata memakai oEmbed yang tidak menyertakan nama artis.
- Bot memakai satu `MusicPlayer` per guild; idle disconnect berjalan 5 menit setelah
  antrean habis, dan bot keluar setelah 3 menit bila voice channel hanya berisi bot.
  Pemutaran butuh `ffmpeg` di `PATH`. `pytest` tidak membutuhkannya karena test
  memakai `AudioSource` palsu.
- Playlist dimuat sebagai daftar lazy: daftar YouTube dibatasi `playlistend` sebesar
  kapasitas tersisa, jadi jika banyak entri awal difilter (unavailable/>15 menit)
  antrean bisa terisi sedikit di bawah kapasitas meski ada lagu valid setelahnya.
  Stream tiap lagu baru diketahui valid atau tidak saat di-resolve.
- `discord.py[voice]` sudah menarik PyNaCl dan davey; warning keduanya muncul bila
  dependency voice belum ter-install dengan benar (jalankan `poetry install`).
- `davey` DIPIN ke `>=0.1.7,<0.2.0`. discord.py 2.7.1 belum memanggil
  `prepare_transition`/`execute_transition` milik davey 0.2, sehingga sesi DAVE
  tidak pernah siap (`can_encrypt=False`) dan listener tidak mendengar audio.
  Lepas pin setelah discord.py mendukung davey 0.2 (Rapptz/discord.py#10548).
- `yt-dlp` memberi warning "No supported JavaScript runtime" karena Deno tidak
  terpasang; ekstraksi YouTube masih berjalan, tapi install Deno bila format
  mulai hilang.
- Bug musik lama (race `>join`/`>play`, disconnect di tengah lagu, state player
  basi, JS runtime) sudah diperbaiki dan tercakup test; tidak ada dokumen bug
  terpisah di repo. Jaga regresi lewat `tests/test_music.py` sebelum mengubah
  logika voice.
- `poetry check` masih menghasilkan warning deprecation format `[tool.poetry]`.
- Belum ada lint, pre-commit, atau CI; remote Git sudah terpasang.
- Jika login gagal dengan `LoginFailure: Improper token has been passed.` atau
  `401 Unauthorized`, penyebabnya hampir pasti token yang dimasukkan bukan Bot Token
  Discord yang valid.

## 12. Roadmap Perbaikan dan Fitur

### Sudah selesai

- Migrasi dari Replit ke homeserver.
- Menghapus `keep_alive`, konfigurasi Replit, dan backup lama.
- Menambahkan `.env`, `.gitignore`, dan README.
- Memperketat permission `.env`.
- Intent minimal + Message Content Intent.
- Validasi token dan guard startup.
- HTTP async dengan `aiohttp`, timeout, error handling, dan cooldown.
- Help per kategori, paginasi, dan detail command dengan alias.
- Global `on_command_error`.
- Logging terstruktur.
- Deployment Docker Compose lokal dengan image multi-stage, ffmpeg, Deno, dan restart `unless-stopped`.

### P1 — Kualitas kode, fitur musik, dan perilaku bot

| Item | Detail |
|---|---|
| Fitur musik | package `cogs/music/` dengan `>play <judul/link YouTube/link Spotify>`, antrean, kontrol (pause/skip/volume). Urutan sumber: YouTube → Spotify (metadata) → SoundCloud. Voice extra + `yt-dlp`. |
| Putuskan `productive.py` | Aktifkan kembali dengan data valid atau hapus dari repo. |
| Ganti `pytz` | Gunakan `zoneinfo.ZoneInfo("Asia/Jakarta")`, lalu hapus dependency `pytz`. |
| Modul konfigurasi | Pusatkan prefix, timezone, path data lokasi sholat, URL API, dan cooldown. |
| Validasi response API | Cek struktur response dan beri fallback jika format berubah. |
| Sederhanakan `nh` | Gunakan `random.randint(100000, 599999)`. |
| Type hint dan docstring | Tambahkan pada fungsi dan command yang disentuh. |
| Rename class | `fun` → `Fun`, `productive` → `Productive` sesuai PEP 8. |
| Cache/rate limit quote | Kurangi risiko rate limit ZenQuotes. |
| Test fungsi murni | Test generator ID `nh` dan formatter jadwal sholat. |

Status per 2026-12-06: `pytz` → `zoneinfo`, `config.py`, rename class `Fun`/`Productive`,
type hint + docstring, penyederhanaan `nh`, test pytest, pemisahan cog `nsfw`,
aktivasi command `nrp`, validasi response API `quote`/`cat`, cache quote, help per kategori,
serta migrasi `sholat` ke myQuran v3 dan dropdown provinsi/kota sudah selesai. 

Prioritas berikutnya: Tahap 4 musik (deploy/CI) atau mulai tooling P2 (`ruff`, pre-commit, CI),
lalu keputusan command lain di `cogs/productive.py`.

**Update 2026-12-07**: Tahap 1 musik selesai pada branch `feature/music` (commit `0f4a452`).
Command `>play`, `>join`, `pause`, `resume`, `skip`, `stop`, `queue`, `np`, `volume`, `leave` aktif.
YouTube ekstraksi via `yt-dlp`, antrean max 100 track, durasi max 15 menit, idle disconnect 5 menit.

**Update 2026-12-08**: Tahap 2 musik selesai di branch `feature/music`: fallback
YouTube → metadata Spotify → SoundCloud → SoundCloud langsung, token Spotify
client-credentials dengan cache, fallback oEmbed tanpa credential, perbaikan state
playback (`stop` tidak lagi melanjutkan antrean, `skip`/`pause` menangani lagu dijeda),
test `tests/test_music.py` (klasifikasi, parsing metadata, urutan fallback, antrean,
durasi), dan helper murni musik di `utils.py`.

**Update 2026-12-08 (Tahap 5 — Help dropdown & music aliases/pagination)**: Help dropdown
dengan kategori filter (5 max per halaman) di branch `feature/music` commit `1f7ca95`.
Music command aliases: >p (play), >q (queue), >np (nowplaying), >vol (volume).
Queue pagination dengan 4 tombol (⏪◀️▶️⏩), format plain text tanpa bold.
Command >remove untuk hapus lagu dari antrean berdasarkan nomor (1-indexed).
Test semua fitur dan validation edge case queue position.

**Update 2026-12-09 (Tahap 6 — Playlist YouTube & Spotify, perbaikan timeout)**: Support playlist di branch main.
Input `>play` sekarang deteksi playlist URL (YouTube dan Spotify) secara terpisah dari single track.

**YouTube playlist**:
- Extract daftar video ID dari playlist (timeout 20 detik)
- Extract setiap video **individual** dengan timeout 60 detik per video (lebih granular dari per-playlist)
- Track unavailable otomatis di-skip, ekstraksi terus lanjut
- Track >15 menit di-skip
- Ini mengatasi masalah timeout saat banyak unavailable video di playlist besar

**Spotify playlist**:
- Ekstrak metadata via Web API, resolve setiap track ke YouTube/SoundCloud individual
- Track unavailable di-skip otomatis
- Track >15 menit di-skip
- Jika antrean penuh, ekstraksi berhenti

Semua track skip jika >15 menit atau unavailable. Queue auto-stop saat penuh 100 track.
Test coverage di test_music.py untuk klasifikasi playlist URL, ekstraksi, dan edge case.

**Update 2026-12-10 (perbaikan kontrol voice)**:
- `>leave` hanya bisa dipakai pengguna yang berada di voice channel yang sama dengan bot.
- Bot disconnect otomatis 3 menit setelah voice channel hanya berisi bot.
- Idle disconnect 5 menit kini dijadwalkan juga setelah `>join` atau `>play` yang
  gagal memutar lagu, mengirim notifikasi ke channel teks terakhir, sehingga bot tidak tertinggal selamanya di voice channel.
- Test regresi baru di `tests/test_music.py` untuk leave, channel kosong, dan idle disconnect.

**Update 2026-12-14 (tautan lagu di embed)**:
- Sebelumnya `Track.url` diisi URL stream langsung `yt-dlp` (`googlevideo.com/videoplayback...`),
  sehingga judul di embed "Sekarang diputar", "Ditambahkan ke antrean", dan `>np` menaut ke
  URL stream yang tidak bisa dibuka pengguna.
- `Track` sekarang memisahkan `url` (stream untuk `FFmpegPCMAudio`) dan `webpage_url`
  (halaman lagu dari `webpage_url`/`original_url` yt-dlp). Properti `display_url` memakai
  `webpage_url` dengan fallback ke `url`.
- Parsing entri yt-dlp dipindah ke helper murni `track_from_entry` di `cogs/music.py`;
  embed memakai `display_url`, playback tetap memakai `url`.
- Test baru di `tests/test_music.py` untuk `display_url`, parsing `track_from_entry`, dan
  fallback saat `webpage_url` kosong.

**Update 2026-12-15 (vote skip)**:
- `Track.requester_id` mencatat pemilik lagu; track playlist mewarisi pemilik playlist.
- `SkipVoteView` menyimpan vote per lagu, menampilkan tombol, dan menutup vote saat lagu berganti, stop, disconnect, bot pindah voice, atau timeout 120 detik.
- `>skip` langsung untuk pemutar atau saat pemutar tidak hadir; selain itu vote mayoritas ketat anggota manusia. `>forceskip` (`>fs`) untuk admin/owner.

**Update 2026-12-14 (antrean playlist instan + prefetch)**:
- Playlist YouTube kini diambil sebagai daftar flat (satu request) dan playlist Spotify
  sebagai metadata; keduanya langsung masuk antrean sebagai `Track` yang belum punya
  stream URL. Pemutaran dimulai setelah lagu pertama di-resolve, bukan setelah seluruh
  playlist.
- `Track` menjadi mutable dengan `url=""`, `query`, `resolve_failed`, dan properti
  `is_resolved`. Helper murni `track_from_flat_entry` dan `track_from_spotify_metadata`
  membangun entri lazy.
- `Music.resolve_pending` me-resolve stream sekali per track (dedupe per `id(track)`),
  sedangkan `_prefetch_worker` menyiapkan maksimal `MUSIC_PREFETCH_COUNT` (3) track
  terdepan secara sekuensial.
- `play_next` menjadi loop di bawah `playback_lock`, dengan state `preparing`.
  `>skip` saat lagu sedang disiapkan membuang lagu itu, `>stop` membatalkan prefetch
  dan tidak memutar apa pun setelah resolve selesai. Resolve yang telanjur berjalan
  tidak dibatalkan, hanya dibatasi timeout ekstraksi.
- Lagu unavailable atau >15 menit yang baru diketahui saat resolve dilewati dengan
  pesan; batas 100 track dan urutan playlist tetap berlaku.
- Embed ringkasan playlist melaporkan jumlah track ditambahkan, isi antrean, dan
  jumlah dilewati. `fetch_youtube_playlist` dan `extract_spotify_playlist`
  mengembalikan `(item, jumlah_dilewati)`; pagination Spotify maju sesuai jumlah
  item yang benar-benar dikembalikan.
- Pemulihan voice memperhitungkan state `preparing`: bila discord.py menyambung
  ulang sendiri saat lagu sedang disiapkan, `_recover_voice` memanggil `play_next`
  agar lagu tetap diputar. `disconnect()` hanya menyetel `drop_prepared_track`
  bila memang ada track yang sedang disiapkan.
- Test regresi baru mencakup resolve dedupe/gagal, prefetch, lock playback, kontrol
  saat menyiapkan, stop/disconnect end-to-end saat resolve, pagination Spotify,
  pemulihan voice, dan handler playlist lazy di `tests/test_music.py`. Test musik
  memakai `AudioSource` palsu sehingga tidak butuh `ffmpeg` dan tidak membuka
  jaringan.

**Update 2026-12-17 (refactor package `cogs/music/`)**: `cogs/music.py` dipecah
menjadi package `cogs/music/` dengan satu file per fitur (`models.py`, `tracks.py`,
`extraction.py`, `autoplay.py`, `voice.py`, `playback.py`, `skip_vote.py`, `queue.py`,
`cog.py`, `__init__.py`). Class `Music` dirakit dari mixin per fitur; view antrean
dan vote skip dipindah ke `queue.py` dan `skip_vote.py`. Loader `main.py` kini
memuat package cog ber-`__init__.py` selain file `.py`. Perilaku, alias, dan
kategori `>help` tidak berubah; `from cogs.music import ...` tetap kompatibel.
Test regresi loader package dan registrasi command ada di `tests/test_music_package.py`.

**Update 2026-12-17 (retry streaming setelah ffmpeg gagal)**: `discord.player` mencatat
`ffmpeg process ... return code of 8` saat ffmpeg gagal membuka input (terverifikasi
= HTTP 403/access denied dari URL `googlevideo` yang kedaluwarsa/ditolak). Perilaku
baru: `after_play` membaca `stderr_buffer` dan menganggap error sebagai kegagalan
playback (via `isinstance(error, discord.FFmpegProcessError)` atau penanda stderr
`Error opening input`/`HTTP error`/`Server returned`/`Invalid data`, menutup celah
race `poll()` yang membuat `error` kadang `None`). Saat gagal pertama, `Track.url`
dan `http_headers` dikosongkan, `Track.stream_retried=True`, lalu
`_retry_failed_track` me-resolve ulang URL dan memutar track yang sama sekali lagi
di bawah `playback_lock` (hanya bila `playback_token` belum berubah) tanpa mengirim
ulang embed "Sekarang diputar". Bila tetap gagal, track dilewati dengan pesan
`⚠️ Lewati **<judul>**: gagal memutar stream.`
Test regresi ada di `tests/test_music.py` (`test_playback_failure_*`,
`test_playback_stderr_detects_failure_when_error_is_none`,
`test_playback_normal_finish_moves_to_next_without_retry`,
`test_playback_retry_does_not_resend_now_playing_embed`).

**Update 2026-12-16 (autoplay rekomendasi YouTube)**:
- Command baru `>autoplay` (`>ap`): toggle tanpa argumen, atau `on`/`off`/`status`.
  Hanya bisa dinyalakan saat bot di voice dan pengguna di channel yang sama; `off`
  dan `status` boleh tanpa voice.
- Saat antrean kosong dan autoplay aktif, `_play_next_locked` memanggil
  `autoplay_refill`: seed dari **lagu terbaru yang diputar** (`last_played`), ambil
  YouTube Mix (`watch?v=<id>&list=RD<id>`), lalu tambahkan 2 track via
  `autoplay_candidates` (buang seed, riwayat `played_ids`, duplikat, live/upcoming,
  dan durasi >15 menit). Fallback pencarian judul bila mix kosong.
- Permintaan pengguna disisipkan sebelum track autoplay lewat
  `MusicPlayer.insert_request`; `add_to_queue` tetap append untuk refill. `Track.source`
  bernilai `"user"`/`"autoplay"`.
- `>stop` tidak mematikan autoplay. `disconnect()`, kegagalan `_recover_voice`, dan
  putus voice tanpa lagu memanggil `reset_autoplay()` sehingga autoplay harus
  dinyalakan ulang setelah `>join`.
- Track yang gagal resolve atau terlalu panjang saat giliran dicatat ke riwayat agar
  tidak ditawarkan ulang oleh autoplay (mencegah refill berulang tanpa akhir).
- `>np` menampilkan field Autoplay; `>queue` menyebut autoplay aktif saat antrean kosong.
- Test baru di `tests/test_music.py` untuk helper ID YouTube, insert request, state
  autoplay, filter kandidat, seed/mix, refill end-to-end, reset saat disconnect, dan
  command autoplay.

#### Rincian fitur musik

Input: `>play <judul lagu | link YouTube | link Spotify | playlist YouTube | playlist Spotify>`

Deteksi input:
- **YouTube playlist**: URL dengan `youtube.com/playlist?list=...`
- **Spotify playlist**: URL dengan `open.spotify.com/playlist/...`
- **YouTube single**: URL dengan `youtube.com/watch?v=...` atau `youtu.be/...`
- **Spotify track**: URL dengan `open.spotify.com/track/...`
- **Search**: teks biasa

Urutan sumber (single track):
1. YouTube (`ytsearch`) → stream `yt-dlp`
2. Jika YouTube gagal dan input link Spotify: metadata Spotify Web API (atau oEmbed
   bila credential kosong) → SoundCloud (`scsearch`) dengan judul (dan artis bila
   tersedia)
3. Jika masih gagal: SoundCloud langsung (`scsearch`) dengan query asli
4. Jika semua gagal: error fallback

Playlist handling:
- **YouTube playlist**: satu request flat `yt-dlp` (`ignoreerrors: True`, `playlistend`),
  durasi >15 menit dibuang, daftar langsung masuk antrean sebagai track lazy
- **Spotify playlist**: Web API mengambil metadata sampai kapasitas tersisa; stream
  di-resolve ke YouTube/SC saat giliran
- Stream lagu di-resolve saat giliran (`resolve_pending`, dedupe per track), tiga lagu
  berikutnya disiapkan prefetch sekuensial (`MUSIC_PREFETCH_COUNT`)
- Queue penuh (100 track): playlist ditolak lebih dulu; sisa track tidak ditambah
- Pesan summary: jumlah track ditambah dan jumlah dilewati

| Item | Detail |
|---|---|
| Command | `>play` (`>p`), `>join`, `>pause`, `>resume`, `>skip`, `>forceskip` (`>fs`), `>stop`, `>queue` (`>q`), `>np`, `>volume` (`>vol`), `>leave`, `>remove`, `>shuffle`, `>autoplay` (`>ap`) |
| Env | `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` (opsional; metadata jatuh ke oEmbed jika kosong) |
| Config | `MUSIC_MAX_QUEUE=100`, `MUSIC_MAX_TRACK_SECONDS=900`, `MUSIC_IDLE_DISCONNECT_SECONDS=300`, `MUSIC_EMPTY_CHANNEL_DISCONNECT_SECONDS=180`, `MUSIC_EXTRACT_TIMEOUT_SECONDS=60`, `MUSIC_DEFAULT_VOLUME=100`, `MUSIC_PREFETCH_COUNT=3`, `MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS=20`, `MUSIC_AUTOPLAY_BATCH=2`, `MUSIC_AUTOPLAY_MIX_LIMIT=25`, `MUSIC_AUTOPLAY_HISTORY_LIMIT=200`, endpoint Spotify |
| Dependensi | `discord.py[voice]` (PyNaCl, davey), `yt-dlp >= 2026.12.6` |
| Prasyarat host | `ffmpeg` |
| Cog | package `cogs/music/` dengan class `Music` di `cog.py` dan `MusicPlayer` per guild di `models.py` |
| Akses | semua member yang di voice channel yang sama |
| Perilaku skip | `>skip`: pemutar lagu langsung skip; non-pemutar vote lewat tombol (mayoritas ketat anggota manusia di voice). Bila pemutar tidak berada di voice channel atau `requester_id` tidak diketahui, skip langsung berlaku. `>forceskip` (`>fs`) untuk admin/owner, tanpa vote dan tanpa harus di voice. |
| Test | klasifikasi input, urutan fallback, parsing oEmbed/Web API, antrean, durasi, tautan lagu (`display_url`/`track_from_entry`), track lazy (`track_from_flat_entry`/`track_from_spotify_metadata`), resolve/prefetch, stop/disconnect saat menyiapkan, pagination Spotify, leave, idle/empty disconnect, skip vote, forceskip, lifecycle vote, autoplay (helper ID YouTube, insert request, state/reset, kandidat, seed/mix, refill, command) |
| Docs | README (musik, permission voice, runbook update `yt-dlp`, troubleshooting), AGENTS, `scripts/check_music.py` |
| Tahap 1 | ✅ fondasi voice + YouTube + antrean (commit 0f4a452) |
| Tahap 2 | ✅ fallback Spotify → SoundCloud, hardening, test |
| Tahap 3 | ✅ dokumentasi lengkap, runbook + smoke test `yt-dlp` |
| Tahap 4 | deploy, runbook produksi, CI/CD untuk musik |

### P2 — Tooling, testing, dan deployment

| Item | Detail |
|---|---|
| PEP 621 | Migrasi metadata `[tool.poetry]` ke `[project]`. |
| Lint dan format | Tambahkan `ruff` dan konfigurasinya. |
| Test | Tambahkan `pytest` dan test untuk logika murni. |
| Pre-commit | Jalankan lint dan test sebelum commit. |
| CI | GitHub Actions: install, lint, test, compile. |
| Deployment | systemd service atau Docker Compose dengan `restart: unless-stopped`. |
| Logging produksi | Arahkan log ke journald atau file dengan rotasi. |
| Remote Git | Tambahkan remote dan push repo. |
| Runbook | Dokumentasikan deploy, restart, dan rotasi token di README. |

### P3 — Fitur jangka panjang

| Item | Detail |
|---|---|
| Slash/hybrid commands | Migrasi bertahap tanpa menghilangkan prefix `>`. |
| Pemeliharaan data sholat | Jalankan `scripts/generate_sholat_locations.py` bila daftar kab/kota API berubah. |
| Database | SQLite untuk fitur tugas, reminder, atau data kelas jika dibutuhkan. |
| Monitoring | Health check proses dan notifikasi jika bot mati. |
| Admin commands | Command khusus owner untuk reload cog dan melihat status. |

## 13. Definition of Done

Sebuah perubahan dianggap selesai jika:

- Kode berhasil dikompilasi.
- Semua cog berhasil dimuat.
- Command terkait diuji minimal secara manual di server test.
- Error API memiliki fallback yang jelas.
- Tidak ada rahasia yang masuk Git.
- `pyproject.toml` dan `poetry.lock` konsisten jika dependency berubah.
- Dokumentasi diperbarui jika perilaku atau setup berubah.
- Commit menggunakan Conventional Commits.

## 14. Larangan

- Jangan commit `.env`, token, API key, atau data pribadi.
- Tulis emoji/emoticon di source code sebagai escape Unicode ASCII, misalnya `\\u2705` atau `\\U0001f3b5`; output Discord tetap menampilkan emoji asli.
- Jangan hardcode token di kode.
- Jangan memakai `requests` blocking di dalam async command.
- Jangan memakai `discord.Intents.all()` tanpa justifikasi.
- Jangan menghapus `cogs/productive.py` tanpa keputusan eksplisit.
- Jangan menjalankan bot dengan token asli di CI.
- Jangan mengirim konten NSFW ke channel non-NSFW.
- Jangan menambahkan dependency voice (`PyNaCl`, `davey`, `ffmpeg`) tanpa kebutuhan fitur.
