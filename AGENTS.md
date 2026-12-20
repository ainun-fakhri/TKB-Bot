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
- `pytest` (`^9.2`, grup dev) — untuk test
- `ruff` (`^0.17.8`, grup dev) — lint dan format
- `pre-commit` (`^4.7.0`, grup dev) — hook sebelum commit

Zona waktu memakai `zoneinfo` dari stdlib; dependency `pytz` sudah dihapus.
Lint, format, pre-commit, dan CI GitHub Actions sudah terpasang.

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
  test_skip_vote.py     # test logika vote skip
  test_fun.py           # test offline command API quote/cat
  test_sholat.py        # test offline lokasi, embed, fallback jadwal sholat
  test_main.py          # test offline on_command_error
  test_packaging.py     # test sinkronisasi requirements.txt dan pyproject.toml
.github/workflows/ci.yml # CI: compile, lint, format check, pytest (Python 3.11 & 3.14)
.pre-commit-config.yaml  # hook Ruff dan pytest sebelum commit
.env.example            # template environment
.gitignore              # .env dan file lokal tidak boleh masuk Git
README.md               # dokumentasi untuk manusia
poetry.lock             # lockfile dependency Poetry
pyproject.toml          # metadata, dependency, konfigurasi pytest dan ruff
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

Deployment Python non-Docker memakai `requirements.txt` dari root project.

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

Cek lint dan format:

```bash
poetry run ruff check .
poetry run ruff format --check .
```

Cek metadata project dan lockfile:

```bash
poetry check --lock
```

Jalankan test:

```bash
poetry run pytest
```

Jalankan pre-commit untuk semua file:

```bash
poetry run pre-commit run --all-files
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

- `cogs/productive.py`: hanya command `nrp` yang tersedia; command akademik lain
  dan data kontak dosen sudah dihapus. `>nrp` masih menampilkan NRP dan nama
  mahasiswa di channel.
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
- CI menjalankan test pada Python 3.11 dan 3.14; semua test harus tetap offline
  dan tidak membutuhkan token Discord atau `ffmpeg`.
- Jika login gagal dengan `LoginFailure: Improper token has been passed.` atau
  `401 Unauthorized`, penyebabnya hampir pasti token yang dimasukkan bukan Bot Token
  Discord yang valid.

## 12. Roadmap Perbaikan dan Fitur

Terakhir diperbarui: 2026-12-20.

### Kondisi saat ini

**Selesai**

- Migrasi Replit ke homeserver, `.env` permission 600, `.gitignore`, README, dan remote Git.
- Intent minimal + Message Content Intent, guard `TOKEN`, `on_command_error`, dan logging terstruktur.
- HTTP async `aiohttp` dengan timeout, error handling, cooldown, cache quote 60 detik, serta validasi response `quote`/`cat`/`sholat`.
- `zoneinfo` menggantikan `pytz`, konfigurasi terpusat di `config.py`, type hint/docstring, rename class `Fun`/`Productive`, dan penyederhanaan `nh`.
- `>sholat` memakai myQuran v3 dengan dropdown provinsi/kota dari `data/sholat_locations.json`.
- `>nrp` aktif; command akademik lain di `cogs/productive.py` sudah dihapus.
- Musik: package `cogs/music/` dengan `>play`, `>join`, `>pause`, `>resume`, `>skip`, `>forceskip`, `>stop`, `>queue`, `>np`, `>volume`, `>leave`, `>remove`, `>shuffle`, dan `>autoplay`.
- Sumber musik: YouTube -> metadata Spotify (Web API atau oEmbed) -> SoundCloud; playlist YouTube/Spotify dimuat lazy, prefetch 3 track, batas durasi 15 menit, antrean 100 track.
- Kontrol voice: skip vote, forceskip, idle disconnect 5 menit, empty-channel disconnect 3 menit, pemulihan voice, dan retry stream setelah kegagalan ffmpeg.
- Autoplay rekomendasi YouTube Mix, 2 track per refill, riwayat 200 ID, reset saat keluar voice; lagu autoplay disembunyikan dari `>queue` dan dibuang saat pengguna memutar lagu baru agar rekomendasi mengikuti seed terbaru.
- Test offline untuk musik, help, utils, skip vote, loader package, command API `fun`/`sholat`, `on_command_error`, dan sinkronisasi packaging (`pytest`, tanpa jaringan/`ffmpeg`).
- Quality gate: Ruff lint/format, pre-commit (Ruff + pytest), dan GitHub Actions CI pada Python 3.11 dan 3.14 untuk push ke `main` dan pull request.
- Metadata project memakai PEP 621 (`[project]`); Poetry dipin ke 2.5.2 di CI dan Docker, dan `requirements.txt` disinkronkan dengan `[project].dependencies` lewat test packaging.
- Deployment Docker Compose multi-stage (ffmpeg, Deno, non-root, log rotation, `restart: unless-stopped`) dan dukungan deployment Python non-Docker via `requirements.txt`.
- Smoke test `scripts/check_music.py` dan runbook update `yt-dlp` di README.
- Runbook operator di README: restart/update kode, rollback kode dan dependency, serta verifikasi `ffmpeg` dan Deno untuk Docker Compose dan non-Docker.

**Belum ada / batasan**

- `davey` masih dipin ke `>=0.1.7,<0.2.0` sampai `discord.py` mendukung davey 0.2.
- Playlist YouTube dibatasi `playlistend`; banyak entri awal yang difilter dapat membuat antrean sedikit di bawah kapasitas.

### Now - prioritas aktif

Tidak ada; prioritas aktif berikutnya ada di Next.

### Next - setelah quality gate

1. **Pemeliharaan dependency**: Dependabot mingguan aktif untuk dependency Python, GitHub Actions, dan pre-commit. Lepas pin `davey` saat `discord.py > 2.7.1` rilis: perbarui `pyproject.toml`, jalankan `poetry lock`, sinkronkan `requirements.txt`, jalankan test, uji voice live dengan minimal 2 akun, perbarui README/AGENTS, lalu hapus ignore `davey` di `.github/dependabot.yml`.

### Later - P3

| Item | Detail |
|---|---|
| Slash/hybrid commands | Migrasi bertahap tanpa menghilangkan prefix `>`. |
| Pemeliharaan data sholat | Jalankan `scripts/generate_sholat_locations.py` bila daftar kab/kota API berubah. |
| Database | SQLite untuk fitur tugas, reminder, atau data kelas jika dibutuhkan. |
| Monitoring | Health check proses dan notifikasi jika bot mati. |
| Admin commands | Command khusus owner untuk reload cog dan melihat status. |
| Peringkat pencarian musik | Gunakan metadata untuk memilih hasil `ytsearch` yang lebih relevan. |

### Riwayat milestone

- 2026-12-07/08: fondasi musik, fallback Spotify -> SoundCloud, dan test musik awal.
- 2026-12-09: dukungan playlist YouTube dan Spotify.
- 2026-12-10: perbaikan kontrol voice dan idle disconnect.
- 2026-12-14: tautan lagu di embed, antrean playlist lazy, prefetch, dan retry stream.
- 2026-12-15: skip vote dan forceskip.
- 2026-12-16: autoplay rekomendasi YouTube.
- 2026-12-17: refactor package `cogs/music/`, retry stream, Docker Compose, dan `requirements.txt`.
- 2026-12-19: quality gate Ruff, pre-commit, dan GitHub Actions CI.
- 2026-12-19: keputusan `cogs/productive.py` — hanya `>nrp` dipertahankan, command akademik lain dan data pribadi dihapus.
- 2026-12-19: migrasi metadata project ke PEP 621, pin Poetry 2.5.2 di CI, dan test sinkronisasi `requirements.txt`.
- 2026-12-19: test offline untuk `fun`, `sholat`, dan `on_command_error`.
- 2026-12-20: Dependabot untuk dependency Python/Actions/pre-commit dan runbook operator di README.

## 13. Definition of Done

Sebuah perubahan dianggap selesai jika:

- Kode berhasil dikompilasi.
- `poetry run ruff check .` dan `poetry run ruff format --check .` lolos.
- `poetry run pytest` lolos.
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
