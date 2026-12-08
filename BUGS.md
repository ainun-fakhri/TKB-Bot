# BUGS — Catatan Bug Musik dan Rencana Perbaikan

> **STATUS: HANYA CATATAN. JANGAN PERBAIKI DULU.**
> File ini dibuat 2026-12-08 di branch `feature/music` atas permintaan pemilik
> proyek. Bug di bawah **belum diperbaiki**. Agent berikutnya boleh memperbaiki
> setelah rencana disetujui pemilik proyek.

## Konteks: yang sudah diperbaiki pada 2026-12-08

- **Audio hening total (SUDAH diperbaiki, terverifikasi):** `discord.py 2.7.1`
  tidak kompatibel dengan `davey 0.2.0`. davey 0.2 memindahkan derivasi kunci
  DAVE ke `prepare_transition`/`execute_transition` yang tidak pernah dipanggil
  discord.py 2.7.1, sehingga `can_encrypt=False` dan client Discord membuang
  audio bot. Perbaikan: pin `davey = ">=0.1.7,<0.2.0"` di `pyproject.toml`.
  Log verifikasi: `Memutar ... dave=1, can_encrypt=True, is_playing=True`.
  Lepas pin setelah discord.py mendukung davey 0.2 (Rapptz/discord.py#10548).
- **Command `>join` (SUDAH ditambahkan):** join/pindah voice channel melalui
  `Music.ensure_voice()`, dengan cek izin **Speak**.
- **Diagnostik playback (SUDAH ditambahkan):** log state DAVE/`can_encrypt`,
  stderr ffmpeg ditangkap ke buffer dan dilaporkan saat playback error.

Bug di bawah muncul setelah perbaikan di atas.

---

## BUG-001 — `>play` gagal setelah `>join`: "Already connected to a voice channel"

**Tingkat:** Tinggi (menghalangi pemutaran)
**Fitur terdampak:** `>play`, `>join` (`cogs/music.py`, `Music.ensure_voice`)

### Gejala

1. User menjalankan `>join` (atau `>play` pertama).
2. Sebelum koneksi voice benar-benar selesai, user menjalankan `>play <judul>`.
3. Bot membalas:
   `❌ Gagal join voice channel: Already connected to a voice channel.`
   Lagu tidak diputar, padahal bot sedang/akan terhubung.

### Bukti log (2026-12-08 10:16)

```text
10:16:40,311 [INFO] discord.voice_state: Connecting to voice...
10:16:54,444 [ERROR] tkb-bot.music: Gagal join voice channel 'General'
  File "cogs/music.py", line 415, in ensure_voice
    player.voice_client = await channel.connect()
discord.errors.ClientException: Already connected to a voice channel.
```

### Analisis penyebab

- `ensure_voice()` hanya memeriksa `player.voice_client`:

  ```python
  if player.voice_client and player.voice_client.is_connected():
      ...
  player.voice_client = await channel.connect()
  ```

- `player.voice_client` baru diisi **setelah** `await channel.connect()`
  selesai. Sementara itu `ctx.guild.voice_client` (state milik discord.py)
  sudah terisi begitu proses connect dimulai.
- Dua command yang berjalan hampir bersamaan (`>join` lalu `>play`) sama-sama
  lolos pengecekan, lalu salah satunya memanggil `channel.connect()` kedua kali
  dan discord.py melempar `ClientException('Already connected to a voice
  channel.')`.
- Tidak ada `asyncio.Lock` per guild/player untuk menyerialkan proses koneksi.

### Rencana perbaikan (usulan)

1. Di `ensure_voice()`, utamakan `ctx.guild.voice_client`:
   - Jika `guild.voice_client` ada dan terhubung ke channel lain → `move_to()`.
   - Jika ada tetapi sedang connecting/reconnecting → tunggu, jangan `connect()`
     baru.
   - Jika `guild.voice_client` ada tapi dalam proses putus → bersihkan state
     player dan coba lagi.
2. Tambahkan `asyncio.Lock` pada `MusicPlayer` (mis. `connect_lock`) dan bungkus
   seluruh alur join/move di dalamnya.
3. Tangani `discord.ClientException` secara khusus: bila pesan "Already
   connected", adopsi `ctx.guild.voice_client` ke `player.voice_client` alih-alih
   melaporkan gagal.
4. `>play` dan `>join` wajib memakai satu jalur kode yang sama
   (`ensure_voice`).
5. Tambah test unit untuk logika pemilihan koneksi (fake voice client):
   - player kosong + guild kosong → `connect()`
   - player kosong + guild terhubung → adopsi, tanpa `connect()`
   - guild terhubung ke channel lain → `move_to()`
   - dua pemanggilan bersamaan → hanya satu `connect()`

### Kriteria selesai

- `>join` lalu `>play` berurutan cepat tidak pernah menghasilkan
  "Already connected".
- Hanya satu proses `connect()` yang berjalan per guild pada satu waktu.
- `>join` saat bot sudah di channel lain memindahkan bot (bukan error).

---

## BUG-002 — Voice terputus di tengah lagu / gagal join intermiten

**Tingkat:** Tinggi (gangguan pemutaran)
**Fitur terdampak:** semua command musik/voice (`>join`, `>play`, `pause`,
`resume`, `skip`, `volume`)

### Gejala

- Kadang bot gagal join meski user sudah di voice channel.
- Kadang suara berhenti di tengah lagu; bot lalu reconnect sendiri.
- Kadang reconnect gagal dan bot keluar dari voice.

### Bukti log (2026-12-08 10:17–10:18)

```text
10:17:08,293 Voice handshake complete. Endpoint found: c-nrt10-b71262dd.discord.media:8443
10:17:10,314 Timed out connecting to voice
10:17:18,851 Connecting to voice... (attempt 1)
10:17:20,326 Voice connection complete.
10:17:30,299 Memutar 'Peterpan - Semua Tentang Kita' ... can_encrypt=True
10:17:37,830 Timed out connecting to voice
10:17:37,830 The voice handshake is being terminated ...
10:17:38,132 Disconnected from voice by force... potentially reconnecting.
10:18:07,833 Gagal join voice channel 'General' (TimeoutError, discover_ip)
10:18:08,133 Reconnect was unsuccessful, disconnecting from voice normally...
10:18:14,540 Voice connection complete.  (connect ulang berhasil)
```

### Analisis penyebab (hipotesis, perlu verifikasi)

1. **Koneksi ganda / handshake bertumpuk.** Log memperlihatkan beberapa
   `Connecting to voice...` dalam rentang singkat, bersamaan dengan playback
   yang sedang berjalan. Setiap `connect()` baru dapat mengakhiri handshake
   yang lama ("The voice handshake is being terminated"), yang menjelaskan
   audio terputus di tengah lagu. Ini kemungkinan besar satu akar masalah
   dengan **BUG-001** (tidak ada lock/adopsi voice client).
2. **Jaringan/UDP ke voice endpoint.** `Timed out connecting to voice` dan
   `discover_ip` yang di-cancel menunjukkan paket UDP/voice handshake tidak
   selesai tepat waktu. Endpoint yang dipakai `c-nrt10-...discord.media`
   (region Jepang) sementara channel berada di region lain/Singapore.
   Homeserver bisa mengalami packet loss/jitter ke endpoint tersebut.
3. **Reconnect discord.py + state player tidak disinkronkan.** Saat
   `discord.voice_state` disconnect paksa, `player.is_playing` tetap `True`
   dan `player.voice_client` masih menunjuk objek lama; command berikutnya
   bisa memakai state basi.

### Rencana perbaikan (usulan)

1. Selesaikan **BUG-001** lebih dulu (lock + adopsi `guild.voice_client`);
   kemungkinan besar ini juga menghilangkan disconnect akibat handshake ganda.
2. Tangani event `on_voice_state_update` (atau `VoiceClient` disconnect):
   - set `player.voice_client = None`, `is_playing = False`, `current = None`;
   - kirim pesan ke channel bahwa koneksi terputus dan antrean dipertahankan;
   - jadwalkan reconnect terkontrol (maks. N percobaan, backoff), bukan
     menunggu command berikutnya.
3. Verifikasi jaringan homeserver ke voice endpoint:
   - cek loss/latency UDP ke `*.discord.media`;
   - pertimbangkan set `rtc_region` channel atau `voice_client` ke region
     terdekat;
   - pastikan tidak ada firewall yang memblokir UDP acak.
4. Tambahkan timeout eksplisit yang lebih longgar/terukur pada `connect()`
   (mis. `timeout=60`) dan pesan error yang membedakan timeout jaringan vs
   izin.
5. Tambahkan log `on_voice_state_update` untuk melihat kapan bot keluar/masuk.

### Kriteria selesai

- Tidak ada `Timed out connecting to voice` berulang saat kondisi jaringan
  normal.
- Audio tidak berhenti karena handshake baru saat playback berjalan.
- Saat koneksi benar-benar putus, user mendapat pesan jelas dan bot tidak
  menyisakan state "playing" palsu.

---

## BUG-003 — Status "playing" dan state player tidak sinkron dengan voice client

**Tingkat:** Sedang
**Fitur terdampak:** `>pause`, `>resume`, `>skip`, `>stop`, `>np`, `>queue`,
`>leave`

### Gejala

- Setelah disconnect paksa/reconnect, command kontrol bisa menjawab
  "Tidak ada lagu yang diputar" padahal embed masih menampilkan lagu, atau
  sebaliknya.
- `>stop`/`>skip` bisa memanggil `stop()` pada voice client yang sudah tidak
  terhubung.

### Analisis penyebab

- `MusicPlayer.is_playing`, `is_paused`, `current`, dan `voice_client`
  dikelola manual dan tidak ada satu sumber kebenaran.
- Tidak ada handler untuk event disconnect/reconnect dari discord.py, sehingga
  state hanya berubah saat command berikutnya dijalankan.

### Rencana perbaikan (usulan)

1. Turunkan status playing dari `voice_client.is_playing()` dan
   `voice_client.is_connected()` alih-alih flag manual (atau sinkronkan flag
   di satu helper `refresh_state()`).
2. Pasang callback `after` dan handler disconnect untuk membersihkan state.
3. Tambah test unit untuk transisi state (playing → disconnected → play_next).

### Kriteria selesai

- `>np`/`>queue` selalu konsisten dengan kondisi voice client.
- Tidak ada command yang mengoperasikan voice client yang sudah mati.

---

## BUG-004 — `yt-dlp` tanpa JavaScript runtime (risiko laten)

**Tingkat:** Rendah–Sedang (belum gagal, tapi deprecated)
**Fitur terdampak:** `>play` sumber YouTube

### Gejala

Setiap ekstraksi YouTube menulis warning:

```text
WARNING: [youtube] No supported JavaScript runtime could be found. Only deno is
enabled by default; ... YouTube extraction without a JS runtime has been
deprecated, and some formats may be missing.
```

### Analisis

Ekstraksi masih berhasil saat ini, tetapi yt-dlp menyatakan jalur tanpa JS
runtime sudah deprecated dan sebagian format bisa hilang. Bisa menjadi
penyebab playback gagal/henti di masa depan.

### Rencana perbaikan (usulan)

1. Install Deno di homeserver (atau runtime JS lain yang didukung yt-dlp) dan
   dokumentasikan di README/AGENTS.
2. Tambahkan cek di `scripts/check_music.py` atau runbook `yt-dlp`.
3. Pantau format yang tersedia setelah update yt-dlp.

### Kriteria selesai

- Warning JS runtime hilang saat ekstraksi.
- `scripts/check_music.py --source youtube` tetap OK.

---

## Matriks fitur terdampak

| Fitur | Command | Bug terkait | Status |
|---|---|---|---|
| Join voice | `>join` | BUG-001, BUG-002 | Baru ditambahkan; rawan race & timeout |
| Putar lagu | `>play` | BUG-001, BUG-002, BUG-004 | Audio sudah keluar (DAVE fix) tetapi bisa gagal join/putus |
| Jeda/lanjut | `>pause`, `>resume` | BUG-003 | State bisa basi setelah reconnect |
| Lewati/stop | `>skip`, `>stop` | BUG-003 | Bisa memanggil voice client mati |
| Info antrean | `>queue`, `>np` | BUG-003 | Bisa tidak konsisten |
| Volume | `>volume` | BUG-003 | Aman selama voice client hidup |
| Keluar | `>leave` | BUG-002 | Bisa gagal bila state sudah bersih |
| Ekstraksi YouTube | internal | BUG-004 | Masih bekerja, ada warning |

## Urutan pengerjaan yang disarankan

1. **BUG-001** — lock + adopsi `guild.voice_client` (kemungkinan memperbaiki
   sebagian BUG-002).
2. **BUG-002** — observasi jaringan + handler disconnect/reconnect.
3. **BUG-003** — sinkronisasi state player.
4. **BUG-004** — install JS runtime untuk yt-dlp.

## File yang kemungkinan disentuh

- `cogs/music.py` — `MusicPlayer`, `ensure_voice`, `play_next`, command kontrol,
  handler `on_voice_state_update`.
- `config.py` — konstanta timeout/retry voice bila diperlukan.
- `tests/test_music.py` — test state machine dan pemilihan koneksi.
- `README.md`, `AGENTS.md` — dokumentasi perilaku baru.

## Catatan verifikasi

- Verifikasi perbaikan DAVE yang sudah ada: log `Memutar ... dave=1,
  can_encrypt=True`. Jika `can_encrypt=False`, pin `davey` rusak/terlepas.
- Jangan menguji dengan token asli di CI. Test otomatis harus memakai fake
  voice client.
- Bot saat ini dijalankan manual; belum ada systemd service, sehingga log
  hanya ada di terminal pemilik.
