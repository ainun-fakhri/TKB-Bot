# Desain: Antrean Playlist Instan + Prefetch

Tanggal: 2026-12-14
Status: disetujui dan diimplementasikan

## Tujuan dan alasan

Saat ini `>play <playlist>` menahan pemutaran sampai **seluruh** playlist selesai
diekstrak. YouTube playlist mengekstrak tiap video satu per satu (masing-masing
bisa sampai 60 detik); Spotify playlist me-resolve tiap lagu ke YouTube/SoundCloud
satu per satu. Untuk playlist 20–50 lagu, pengguna bisa menunggu bermenit-menit
sebelum lagu pertama berbunyi.

Yang diinginkan: playlist terasa instan — lagu pertama mulai secepat mungkin,
seluruh daftar langsung terlihat di `>queue`, dan pergantian lagu tidak punya
jeda tambahan.

## Perilaku saat ini (titik yang diubah)

- `extract_youtube_playlist` mengambil daftar video (flat), lalu memanggil
  `extract_youtube` untuk **setiap** video secara berurutan.
- `_play_youtube_playlist` menunggu semua track selesai, baru menambah ke queue
  dan memanggil `play_next`.
- `extract_spotify_playlist` mengambil metadata cepat, tetapi
  `_play_spotify_playlist` me-resolve tiap metadata ke YouTube/SoundCloud
  berurutan sebelum memutar apa pun.
- `Track` immutable dan wajib punya `url` stream saat dibuat, sehingga antrean
  tidak bisa diisi track yang belum di-resolve.

## Tujuan

1. `>play` playlist: lagu pertama mulai diputar secepat resolve satu track.
2. Seluruh playlist yang muat langsung masuk `>queue` (judul, durasi, uploader,
   thumbnail), tanpa menunggu stream diekstrak.
3. Tiga lagu berikutnya disiapkan di latar belakang (prefetch) sehingga
   pergantian lagu mulus.
4. Urutan playlist dipertahankan; batas 50 track, batas durasi 10 menit, dan
   skip track unavailable tetap berlaku.
5. Perilaku lagu tunggal, kontrol queue, dan pemulihan voice tidak berubah.

## Non-goal

- Cache stream URL lintas sesi atau lintas guild.
- Resolve paralel banyak track sekaligus (risiko rate limit YouTube).
- Perubahan tampilan `>queue` (indikator "menyiapkan" tidak ditambahkan).
- Dukungan playlist baru selain YouTube dan Spotify yang sudah ada.

## Anti-goal (kegagalan yang harus dihindari)

- Playlist tampil instan tetapi lagu pertama tetap menunggu seluruh playlist.
- Task prefetch tertinggal setelah `>stop`, `>leave`, atau disconnect; resolve
  yang telanjur berjalan tetap dibatasi timeout ekstraksi.
- Track unresolved (tanpa stream URL) sampai ke `FFmpegPCMAudio`.
- Track yang gagal di-resolve menyebabkan loop skip tanpa akhir.
- Prefetch membanjiri YouTube dengan puluhan ekstraksi bersamaan.

## Pendekatan yang dipertimbangkan

| Opsi | Ringkas | Trade-off |
|---|---|---|
| A. Background fill | Lagu 1 diputar, sisanya diekstrak berurutan di latar belakang | Perubahan kecil, tetapi queue terlihat tumbuh dan skip cepat bisa mendahului isi queue |
| **B. Antrean instan + prefetch (dipilih)** | Daftar ringan langsung masuk queue; stream dicari saat giliran, 3 lagu ke depan disiapkan | UX terbaik dan tahan gagal; perlu refactor model Track dan `play_next` |
| C. Antrean instan tanpa prefetch | Sama seperti B tanpa penyiapan awal | Paling sederhana, tetapi ada jeda 2–4 detik di tiap pergantian lagu |

Opsi B dipilih karena memenuhi tujuan "tidak menunggu" untuk lagu pertama
sekaligus untuk tampilan antrean, dan lebih tahan terhadap track unavailable
dibanding mengekstrak seluruh playlist di awal.

## Desain

### 1. Model `Track`

`Track` di `cogs/music.py` berubah dari immutable menjadi mutable
(`@dataclass` tanpa `frozen=True`) dan mendapat field baru:

```python
url: str = ""                      # stream URL; kosong = belum di-resolve
query: Optional[utils.MusicQuery] = None  # cara resolve stream saat giliran
resolve_failed: bool = False       # sudah dicoba dan gagal; jangan ulang
```

Properti baru:

```python
@property
def is_resolved(self) -> bool:
    return bool(self.url)
```

`display_url` tetap `webpage_url or url`. Track hasil `track_from_entry`
(stream langsung) tidak berubah perilakunya; `url` terisi sejak awal.

### 2. Helper murni baru

- `track_from_flat_entry(entry: dict, source: str) -> Optional[Track]`
  - Membangun Track **belum resolved** dari entri flat yt-dlp.
  - `webpage_url`: `webpage_url`/`original_url` bila ada; jika tidak, dari
    `id` menjadi `https://www.youtube.com/watch?v={id}`.
  - `query = MusicQuery(kind="youtube", value=webpage_url)`.
  - Judul, durasi, uploader, dan thumbnail diambil dari entri flat; thumbnail
    boleh dari `thumbnail` atau `thumbnails[-1]["url"]`.
  - Mengembalikan `None` bila tidak ada id/URL yang bisa dijadikan halaman lagu.
- `track_from_spotify_metadata(metadata: SpotifyTrackMetadata) -> Track`
  - `query = MusicQuery(kind="search", value=metadata.search_query)`.
  - `uploader` diisi `metadata.artist` atau `"Spotify"`.
  - `webpage_url` diisi `config.SPOTIFY_TRACK_PAGE_URL` bila
    `metadata.track_id` tersedia, selain itu kosong.

Perubahan pendukung di `utils.py`: `SpotifyTrackMetadata` mendapat field
`track_id: str = ""`. `parse_spotify_track_payload` mengisi field itu dari
`payload["id"]` bila ada (string tidak kosong); oEmbed tetap mengosongkannya.
Dengan begitu `extract_spotify_playlist` tidak perlu mengubah tipe
kembaliannya, dan test parser yang sudah ada hanya perlu tambahan assertion.

Keduanya fungsi murni supaya bisa diuji tanpa jaringan.

### 3. Pengambilan daftar playlist

- `fetch_youtube_playlist(playlist_id) -> list[Track]` menggantikan peran
  `extract_youtube_playlist`: satu request flat (`extract_flat: "in_playlist"`,
  timeout `MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS` = 20 detik), lalu membangun
  lazy Track dengan `track_from_flat_entry`.
  - Track dengan durasi diketahui > `MUSIC_MAX_TRACK_SECONDS` langsung dibuang.
  - Tidak ada ekstraksi per video di tahap ini.
- `extract_spotify_playlist(playlist_id, limit)` berhenti paginasi begitu
  metadata yang terkumpul mencapai `limit`, bukan mengambil seluruh playlist
  lebih dulu. Pemanggil mengirim `limit = MUSIC_MAX_QUEUE - len(player.queue)`.
- `_play_youtube_playlist` dan `_play_spotify_playlist`:
  1. Bila antrean sudah penuh, kirim "❌ Antrean penuh" dan berhenti.
  2. Kirim "⏳ Memuat daftar playlist...".
  3. Ambil daftar dengan retry 2x seperti sekarang.
  4. Bangun lazy Track (YouTube) / dari metadata (Spotify), saring durasi.
  5. Tambahkan berurutan sampai kapasitas tersisa; hitung yang dilewati.
  6. Kirim embed ringkasan (jumlah ditambahkan, isi antrean, jumlah dilewati,
     dan catatan bila daftar yang diambil mencapai batas kapasitas antrean).
  7. Bila belum ada yang diputar, panggil `play_next`; bila sudah ada yang
     diputar, panggil `schedule_prefetch`.

Tidak ada lagi penantian resolve massal sebelum embed ringkasan dikirim.

### 4. Resolve saat giliran + prefetch

- `Music.resolve_pending(player, track) -> Optional[Track]`:
  - Kembalikan `track` bila `is_resolved`.
  - Kembalikan `None` bila `resolve_failed`.
  - Dedupe: satu task resolve per track, disimpan di
    `player.resolve_tasks[id(track)]`; pemanggil berikutnya menunggu task yang
    sama (mencegah ekstraksi ganda antara prefetch dan `play_next`). Entri dict
    dihapus lewat done-callback.
  - Task internal memanggil `resolve_track(track.query)`; bila berhasil, salin
    `url` dan `http_headers` ke track, lalu isi `webpage_url`, `thumbnail`,
    `uploader`, **dan `duration_seconds`** hanya bila nilainya masih kosong/0.
    Metadata playlist yang sudah ada tidak ditimpa. Dengan begitu cek durasi
    setelah resolve (bagian 5 langkah 4) benar-benar berjalan untuk entri flat
    yang durasinya belum diketahui.
  - Hanya kegagalan ekstraksi sungguhan yang men-set `resolve_failed = True`.
    `asyncio.CancelledError` tidak boleh diubah menjadi kegagalan dan harus
    dilepas ulang (`raise`) sebelum blok `except Exception`. `resolve_failed`
    tidak di-reset dalam sesi yang sama; track yang gagal permanen dilewati.
- `MusicPlayer` mendapat:
  - `prefetch_task: Optional[asyncio.Task]`
  - `resolve_tasks: dict[int, asyncio.Task]`
  - `cancel_prefetch()` — membatalkan **hanya** task prefetch, bukan task
    resolve per track. Resolve yang sedang berjalan dibiarkan selesai
    (dibatasi timeout ekstraksi) dan hasilnya tetap masuk ke track, sehingga
    track tersebut siap dipakai setelah voice pulih. Ini juga menghindari
    `CancelledError` yang tidak perlu di `play_next`.
  - `prefetch_worker` membungkus penantian resolve dengan `asyncio.shield`,
    supaya pembatalan prefetch tidak membatalkan resolve yang mungkin sedang
    ditunggu `play_next`.
- `Music.schedule_prefetch(player)`:
  - Tidak membuat task baru bila `prefetch_task` masih berjalan.
  - Tidak melakukan apa pun bila tidak ada track unresolved di queue.
  - Membuat `_prefetch_worker(player)`.
- `_prefetch_worker(player)` berjalan **sekuensial** sampai
  `MUSIC_PREFETCH_COUNT` (= 3) track terdepan yang belum resolved dan belum
  bertanda `resolve_failed` sudah siap, atau queue habis. Track gagal dilewati
  agar worker tidak memilih track yang sama berulang-ulang. Sekuensial dipilih
  untuk menghindari rate limit YouTube. Worker berhenti sendiri setelah target
  terpenuhi; `play_next` menjadwalkannya lagi setiap kali lagu baru mulai.
- `cancel_prefetch()` dipanggil di `MusicPlayer.disconnect()`,
  `handle_disconnect()`, dan command `stop`.
- `handle_disconnect()` tidak boleh memasukkan `current` kembali ke queue bila
  `preparing` aktif: track itu sudah di-pop oleh `play_next` dan akan
  dikembalikan sendiri oleh loop tersebut. Tanpa pengecualian ini, track yang
  sedang di-resolve akan masuk dua kali saat voice terputus.

### 5. `play_next`, state "menyiapkan", dan kontrol

`MusicPlayer` mendapat `playback_lock: asyncio.Lock` dan seluruh isi
`play_next` dijalankan di bawah lock itu, sehingga tidak mungkin ada dua loop
yang mem-pop queue dan memanggil `voice.play` bersamaan (mis. dari callback
lagu selesai, `>skip`, `>play` baru, dan pemulihan voice).

`play_next` diubah menjadi loop (bukan rekursi) dengan urutan:

1. Bila queue kosong: reset state + `schedule_idle_disconnect` (seperti sekarang).
2. Pop track.
3. Bila belum resolved:
   - Set `player.preparing = track` dan `player.current = track`, lalu
     `token = player.next_playback_token()`.
   - `await resolve_pending(player, track)` (biasanya sudah siap karena
     prefetch). Reset `player.preparing = None` di `finally`.
   - **Setelah await, cek token lagi.** Bila `token != player.playback_token`,
     sebuah kontrol sudah menyerobot:
     - `player.drop_prepared_track` aktif (`>skip`/`>stop`): reset flag, buang
       track yang baru di-resolve, lalu `continue` ke track berikutnya (atau
       keluar bila queue kosong).
     - tanpa flag (voice terputus): kembalikan track ke depan queue bila masih
       muat, lalu `return`; pemulihan voice akan memanggil `play_next` lagi.
   - Bila resolve gagal: reset `player.current = None`, kirim
     "⚠️ Lewati **judul**: tidak tersedia." lalu lanjut ke track berikutnya.
4. Cek durasi (`MUSIC_MAX_TRACK_SECONDS`) memakai durasi hasil resolve bila
   sebelumnya tidak diketahui; skip dengan pesan bila terlalu panjang.
5. Bila voice tidak terhubung: kembalikan track ke depan queue dan berhenti
   (seperti sekarang).
6. Buat `FFmpegPCMAudio` + volume transformer, `play`, kirim embed "Sekarang
   diputar", lalu `schedule_prefetch(player)`.
7. Bila pembuatan/play gagal: kirim pesan error dan lanjut ke track berikutnya
   dalam loop yang sama.

State baru di `MusicPlayer`: `preparing: Optional[Track] = None`,
`drop_prepared_track: bool = False`.

Perubahan kontrol:

- `>skip`: bila `preparing` aktif, set `drop_prepared_track = True`, bump
  `playback_token`, kosongkan `current`/flag playing, dan kirim pesan; **jangan**
  memanggil `play_next` (loop yang sedang menunggu resolve akan melanjutkan
  sendiri ke track berikutnya). Bila tidak sedang menyiapkan, perilakunya sama
  seperti sekarang.
- `>stop`: bila `preparing` aktif, set `drop_prepared_track = True`. Guard
  "tidak ada lagu" tetap lolos karena `current` sudah diisi saat menyiapkan.
  `stop` membump token, mengosongkan queue, dan membatalkan prefetch; loop yang
  menunggu resolve melihat token basi + queue kosong lalu berhenti tanpa
  memutar apa pun.
- `>play` saat `preparing` aktif: track baru hanya ditambahkan ke queue (embed
  "Ditambahkan ke antrean"), tidak memanggil `play_next`, sehingga tidak ada
  loop kedua.
- `>np` selama menyiapkan: menampilkan track yang sedang disiapkan dengan status
  "⏳ Menyiapkan". `>pause`/`>resume` tetap mengikuti voice client dan boleh
  menolak selama belum ada audio; `>volume` tidak berubah.
- `>queue`, `>shuffle`, `>remove` tidak berubah dan bekerja pada lazy Track.

`>skip` tidak perlu membatalkan prefetch: worker membaca ulang queue dari depan
setiap iterasi, sehingga otomatis menyesuaikan. `>stop` membatalkan prefetch
karena queue dikosongkan.

### 6. Konfigurasi

Tambahan di `config.py`:

```python
MUSIC_PREFETCH_COUNT = 3
MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS = 20
```

### 7. Dokumentasi

- README bagian musik: jelaskan bahwa playlist masuk antrean instan, stream
  disiapkan saat giliran, dan lagu pertama diputar tanpa menunggu seluruh
  playlist.
- AGENTS.md bagian known issues/fitur musik: catat model lazy + prefetch, nilai
  config baru, dan batasannya (lagu unavailable baru diketahui saat giliran).

## Kasus tepi dan perilaku yang diharapkan

- Playlist > kapasitas: hanya track yang muat di antrean yang diambil dan
  dimasukkan; embed menyebut batas kapasitas tercapai.
- Antrean sudah penuh saat `>play <playlist>`: pesan "Antrean penuh", tidak ada
  request daftar playlist yang sia-sia.
- Playlist ditambahkan saat lagu lain sedang diputar: track baru di-append;
  prefetch menyiapkan yang terdepan, bukan memotong lagu aktif.
- `>remove <n>` pada track yang belum resolved: track hilang dari queue; bila
  prefetch sedang me-resolve track itu, hasilnya dibuang (tidak dimasukkan lagi).
- `>shuffle`: mencampur track resolved dan belum; tiap track tetap di-resolve
  saat giliran.
- `>skip` saat lagu pertama sedang di-resolve: track yang belum sempat diputar
  dibuang, lalu track berikutnya diputar. Tidak ada dua lagu yang mulai
  bersamaan.
- `>stop` saat lagu sedang di-resolve: tidak ada audio yang mulai setelah
  resolve selesai; queue kosong dan idle disconnect terjadwal.
- `>stop` saat prefetch berjalan: task prefetch dibatalkan; queue kosong.
  Resolve yang sudah telanjur berjalan dibiarkan selesai (hasilnya dibuang
  karena track tidak lagi di queue) dan tidak menandai track gagal.
- Voice terputus saat lagu sedang di-resolve: prefetch dibatalkan, queue
  dipertahankan, `play_next` yang menunggu melihat token basi dan
  mengembalikan track ke depan queue; setelah pemulihan track dilanjutkan.
- Semua track gagal di-resolve: loop skip selesai ketika queue kosong, lalu
  idle disconnect terjadwal; tidak ada rekursi tak terbatas.
- Pembatalan task resolve tidak pernah men-set `resolve_failed`; hanya
  kegagalan ekstraksi sungguhan yang melakukannya.
- Spotify tanpa credential: perilaku error sekarang dipertahankan.

## Pengujian

Test baru di `tests/test_music.py` (tanpa jaringan/Discord asli), memakai
`FakeVoiceClient`/`FakeTextChannel` yang sudah ada:

1. `track_from_flat_entry`: watch URL dari id, thumbnail dari `thumbnails`,
   track belum resolved, durasi terbaca.
2. `track_from_flat_entry` menolak entri tanpa id/URL.
3. `track_from_spotify_metadata`: search query, uploader artis, halaman track,
   belum resolved.
4. `Track.is_resolved` dan `display_url` untuk track belum resolved.
5. `resolve_pending` mengisi `url`/`http_headers` dan mengisi metadata yang
   kosong (termasuk `duration_seconds`) tanpa menimpa metadata playlist.
6. `resolve_pending` dedupe: dua pemanggilan bersamaan hanya mengekstrak sekali.
7. `resolve_pending` gagal: `resolve_failed=True`, pemanggilan berikutnya tidak
   mengekstrak ulang.
8. Task resolve yang dibatalkan tidak men-set `resolve_failed`.
9. `_prefetch_worker` menyiapkan maksimal `MUSIC_PREFETCH_COUNT` track terdepan
   dan berhenti.
10. `play_next` melewati track gagal lalu memutar track valid berikutnya.
11. `play_next` melewati track yang ternyata >10 menit setelah resolve.
12. `play_next` menjadwalkan prefetch setelah playback dimulai.
13. `play_next` tidak berjalan ganda saat dipanggil bersamaan (lock).
14. `>skip` saat `preparing` aktif membuang track yang disiapkan dan memutar
    track berikutnya tanpa memanggil `play_next` kedua.
15. `>stop` saat `preparing` aktif mengosongkan queue dan tidak memutar apa pun
    setelah resolve selesai.
16. Voice terputus saat `preparing` mengembalikan track ke depan queue tepat
    satu kali (tidak dobel dari `handle_disconnect` + loop `play_next`).
17. `disconnect`/`stop` membatalkan prefetch tanpa membatalkan resolve task yang
    sedang berjalan.
18. `_play_youtube_playlist`/`_play_spotify_playlist` (dengan fungsi fetch
    di-monkeypatch) mengisi queue tanpa memanggil resolve, memutar track
    pertama, dan melaporkan jumlah terpotong/dilewati.

Test parser Spotify yang sudah ada ditambah assertion `track_id`; test yang
tidak menyertakan `id` tetap menghasilkan `track_id == ""`.

Regresi yang sudah ada (`tests/test_music.py` dan `tests/test_utils.py`) harus
tetap lulus.

## Risiko dan mitigasi

- **Rate limit YouTube**: prefetch sekuensial maksimal 3 track, bukan paralel.
- **Thread yt-dlp tidak bisa dihentikan paksa**: resolve yang sudah berjalan
  dibiarkan selesai dan dibatasi timeout ekstraksi 120 detik; prefetch tidak
  membatalkannya, hanya berhenti menjadwalkan yang baru. Ini mencegah
  `CancelledError` bocor ke `play_next` sekaligus menghindari penumpukan task
  yang setengah jalan.
- **Stream URL kedaluwarsa**: justru berkurang karena URL baru dibuat mendekati
  waktu putar, bukan di awal playlist.
- **Metadata flat tidak lengkap** (mis. durasi kosong): durasi 0 dianggap tidak
  diketahui dan tetap diizinkan; durasi sebenarnya dicek lagi setelah resolve.

## Yang diserahkan ke pelaksana

- Nama persis method internal (`resolve_pending`, `_prefetch_worker`,
  `fetch_youtube_playlist`) boleh disesuaikan selama kontrak di atas dijaga.
- Penempatan helper parsing flat di `cogs/music.py` (bukan `utils.py`) karena
  bergantung pada `Track`; helper murni tanpa I/O tetap wajib.
- Susunan pesan/embed ringkasan boleh mengikuti gaya embed yang sudah ada.
