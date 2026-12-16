# Desain: Autoplay rekomendasi YouTube (`>autoplay` / `>ap`)

## Ringkasan

Saklar per guild yang membuat bot terus memutar musik: ketika antrean habis
setelah sebuah lagu selesai, bot mengambil rekomendasi YouTube yang berkaitan
dengan lagu terakhir dan menambahkannya ke antrean. Saklar dinyalakan manual,
hanya berlaku selama bot berada di voice channel, dan mati otomatis saat bot
keluar atau terputus dari voice.

## Kenapa

Saat ini, begitu lagu terakhir selesai, `_play_next_locked` mengosongkan player
dan menjadwalkan idle disconnect 5 menit. Untuk sesi mendengarkan yang panjang,
pengguna harus terus menambah lagu manual. Autoplay menutup celah itu tanpa
mengubah cara kerja antrean manual.

## Tujuan

- Command `>autoplay` (alias `>ap`) menyalakan/mematikan autoplay per guild.
- Autoplay hanya bisa dinyalakan saat bot sudah berada di voice channel, dan
  hanya oleh anggota di voice channel yang sama (konsisten dengan `>leave`).
- Saat antrean kosong karena lagu selesai, bot menambah maksimal
  `MUSIC_AUTOPLAY_BATCH` (2) lagu rekomendasi dan melanjutkan pemutaran.
- Seed rekomendasi adalah **lagu terbaru yang diputar** (rencana B), sehingga
  pilihan lagu bergerak mengikuti lagu sebelumnya, bukan terpaku pada lagu
  pertama. Ini juga berlaku setelah `>stop` lalu `>play` lagu baru: seed
  berpindah ke lagu terbaru itu.
- Lagu yang diminta pengguna lewat `>play` masuk ke antrean **sebelum** lagu
  autoplay, sehingga permintaan pengguna tidak pernah tertunda oleh
  rekomendasi.
- Autoplay mati otomatis ketika bot tidak lagi berada di voice channel.
- Lagu yang sudah diputar pada sesi itu tidak diputar ulang oleh autoplay.
- Batas yang sudah ada tetap berlaku: antrean maksimal 100 track, durasi
  maksimal 15 menit, track unavailable dilewati.

## Non-tujuan

- Tidak disimpan ke disk; status autoplay hilang saat bot restart.
- Tidak mengubah perilaku `>queue`, `>shuffle`, `>remove`, atau vote skip.
- Tidak menambah dependency baru, slash command, atau database.
- Tidak membuat radio lintas guild atau playlist tersimpan.
- Tidak mengubah batas durasi maupun kapasitas antrean.

## Batasan

- Rekomendasi diambil dari YouTube Mix (`watch?v=<id>&list=RD<id>`), satu
  request flat `yt-dlp` per refill. Mix penuh berisi ratusan entri, jadi satu
  request cukup untuk beberapa kali refill.
- Mix membutuhkan video ID YouTube. Track yang berasal dari Spotify atau
  SoundCloud tidak punya ID tersebut, sehingga seed dicari lewat pencarian
  judul.
- Semua I/O wajib async, memakai timeout, dan punya fallback yang jelas
  (AGENTS.md bagian 8).

## Pendekatan yang dipertimbangkan

1. **Refill di dalam `_play_next_locked` saat antrean kosong** — dipilih.
   Satu titik kontrol yang sudah memegang `playback_lock`, otomatis berlaku
   untuk lagu selesai maupun `>skip`, dan tidak menambah task baru.
2. **Task background yang menjaga N lagu di depan** — ditolak. Permintaan
   eksplisit adalah "jika antrean kosong"; menambah lagu jauh di depan membuat
   `>queue` berisi lagu yang belum tentu diputar, menambah lock dan state.
3. **Pre-generate mix saat `>play`** — ditolak. Boros request untuk lagu yang
   mungkin di-skip, dan seed menjadi basi saat lagu berganti.

Kebijakan seed:

- **A. Selalu lagu awal** — ditolak: makin lama makin sering mengulang lagu
  yang sama.
- **B. Lagu terakhir yang selesai** — dipilih: rekomendasi bergerak maju,
  sesuai perilaku radio YouTube.

## Keputusan desain

### State

- `MusicPlayer.autoplay: bool = False`
- `MusicPlayer.last_played: Optional[Track]` — track terakhir yang benar-benar
  mulai diputar; dipakai sebagai seed.
- `MusicPlayer.played_ids: list[str]` — ID video YouTube yang sudah diputar
  pada sesi ini, dibatasi `MUSIC_AUTOPLAY_HISTORY_LIMIT` (200) secara FIFO.
- `Track.source: str = "user"` — penanda asal track (`"user"` atau
  `"autoplay"`), dipakai saat menyisipkan permintaan baru.

Tidak ada state global; semuanya per guild dan hilang saat bot restart.

### Command

`>autoplay [on|off|status]`, alias `>ap`:

- Tanpa argumen: toggle, lalu laporkan status baru.
- `on` / `off`: set eksplisit.
- `status`: laporkan status tanpa mengubah apa pun.
- Menyalakan saat bot tidak di voice → pesan error, arahkan ke `>join`/`>play`.
- Menyalakan wajib memakai `_require_same_voice` seperti `>leave`; mematikan
  boleh dilakukan kapan saja tanpa syarat voice.
- `help=` diisi agar muncul di kategori Musik pada `>help`.

### Antrean permintaan pengguna

`>play` (single track maupun playlist) tidak lagi menempel di ujung antrean.
`Track` diberi penanda asal, lalu permintaan pengguna disisipkan setelah blok
permintaan pengguna terakhir dan sebelum track autoplay pertama.

Konsekuensinya:

- Permintaan pengguna selalu diputar sebelum rekomendasi autoplay.
- Urutan antar permintaan pengguna tetap FIFO: permintaan yang lebih dulu tetap
  diputar lebih dulu.
- Saat antrean kosong atau hanya berisi track autoplay, permintaan baru
  langsung menjadi lagu berikutnya setelah lagu yang sedang diputar.
- Track hasil playlist tetap menjadi satu blok berurutan.

Alternatif yang dipertimbangkan: sisip di posisi 0 sehingga permintaan paling
baru selalu diputar lebih dulu. Ditolak karena membuat urutan antar pengguna
menjadi LIFO.

### Refill

Dipanggil dari `_play_next_locked` ketika `player.queue` kosong dan
`player.autoplay` aktif:

1. Ambil seed video ID dari `last_played` (`webpage_url` YouTube). Bila bukan
   URL YouTube, cari `ytsearch1: <judul> <uploader>` secara flat untuk
   mendapatkan ID.
2. Ambil mix `https://www.youtube.com/watch?v=<id>&list=RD<id>` dengan
   `extract_flat`, `playlistend=MUSIC_AUTOPLAY_MIX_LIMIT` (25), timeout
   `MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS`.
3. Saring kandidat: buang seed itu sendiri, ID yang sudah ada di `played_ids`,
   ID duplikat dalam batch, entri live/upcoming, dan durasi di atas
   `MUSIC_MAX_TRACK_SECONDS`.
4. Ambil maksimal `min(MUSIC_AUTOPLAY_BATCH, sisa kapasitas)` track, bangun
   `Track` lazy lewat `track_from_flat_entry`, tambahkan ke antrean.
5. Kirim satu baris pesan: jumlah lagu ditambahkan dan judul seed.
6. Lanjutkan loop pemutaran yang sudah ada (resolve + prefetch bekerja seperti
   track lazy playlist).

Bila mix gagal atau tidak menghasilkan kandidat:

- Fallback: `ytsearch1: <judul> <uploader>` milik `last_played`, ambil satu
  track yang belum pernah diputar.
- Bila fallback juga gagal: kirim pesan bahwa autoplay tidak menemukan
  rekomendasi, lalu jalankan idle disconnect seperti perilaku sekarang.

### Reset saat keluar voice

Autoplay dimatikan (`False`) ketika bot benar-benar tidak lagi berada di voice
channel:

- `MusicPlayer.disconnect()` — mencakup `>leave`, idle disconnect, empty-channel
  disconnect.
- Jalur kegagalan `_recover_voice` dan jalur putus tanpa lagu tersisa di
  `on_voice_state_update`.

Reconnect internal discord.py yang berhasil dalam masa tenggang **tidak**
mematikan autoplay, karena bot tidak pernah benar-benar keluar dari channel.

`>stop` tidak mematikan autoplay: bot tetap di voice, hanya playback yang
dihentikan. Karena `>stop` membatalkan token playback, refill tidak berjalan
saat itu; autoplay kembali bekerja pada lagu berikutnya yang diputar.

### Tampilan

- `>np` menampilkan status autoplay sebagai field tambahan.
- `>queue` saat antrean kosong dan autoplay aktif menyebutkan bahwa autoplay
  sedang menunggu rekomendasi.

### Konfigurasi

Ditambahkan di `config.py`:

- `MUSIC_AUTOPLAY_BATCH = 2`
- `MUSIC_AUTOPLAY_MIX_LIMIT = 25`
- `MUSIC_AUTOPLAY_HISTORY_LIMIT = 200`

### Helper murni

- `utils.youtube_video_id(url) -> str` — ambil ID dari URL `watch`, `youtu.be`,
  `shorts`; kembalikan string kosong untuk URL non-YouTube.
- `autoplay_candidates(entries, seed_id, played_ids, limit, max_seconds)` di
  `cogs/music.py` — saring dan ubah entri flat menjadi `Track` lazy.

Keduanya bisa diuji tanpa jaringan dan tanpa Discord.

## Test

`tests/test_music.py` dan `tests/test_utils.py`:

- `youtube_video_id`: watch, youtu.be, shorts, URL non-YouTube.
- `autoplay_candidates`: membuang seed, ID yang sudah diputar, duplikat, live,
  dan durasi terlalu panjang; menghormati `limit`; mempertahankan urutan.
- Command: toggle, `on`, `off`, `status`, error saat bot tidak di voice, syarat
  voice channel yang sama.
- Penyisipan permintaan: permintaan baru menyalip track autoplay tetapi tetap
  di belakang permintaan pengguna lain; playlist masuk sebagai satu blok; queue
  kosong berarti permintaan langsung jadi lagu berikutnya.
- Refill: antrean kosong + autoplay aktif menambah 2 track dan melanjutkan
  pemutaran; sisa kapasitas dihormati; refill gagal memicu idle disconnect;
  `>stop` tidak memicu refill.
- Seed: `>play` lagu baru setelah `>stop` membuat refill berikutnya memakai lagu
  terbaru sebagai seed.
- Reset: `disconnect()` mematikan autoplay; kegagalan recovery mematikan
  autoplay; reconnect yang berhasil mempertahankannya.

Test memakai `AudioSource` palsu dan mix yang di-stub, jadi tidak butuh
`ffmpeg` maupun jaringan.

## Verifikasi

- `poetry run python -m compileall -q ...`
- `poetry run pytest`
- load semua cog tanpa connect (sesuai AGENTS.md bagian 6)
- uji manual di server test: `>join`, `>ap`, `>play` satu lagu pendek, tunggu
  lagu selesai, pastikan rekomendasi masuk; `>leave` lalu `>join` lagi dan
  pastikan autoplay kembali nonaktif.

## Dokumentasi

- `README.md`: daftar command musik, bagian musik, dan catatan perilaku autoplay.
- `AGENTS.md`: tabel command musik, tabel config, dan catatan update bertanggal.

## Yang diserahkan ke builder

- Nama dan letak helper, struktur pesan, serta detail logging.
- Pemilihan titik tepat di `_play_next_locked` untuk memanggil refill tanpa
  mengubah perilaku token playback yang sudah ada.
- Penyesuaian test yang sudah ada bila struktur loop berubah.
