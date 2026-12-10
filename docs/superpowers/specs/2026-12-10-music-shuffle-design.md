# Music Shuffle — Design

**Tanggal:** 2026-12-10
**Status:** Disetujui

## Tujuan

Menambahkan command `>shuffle` agar member bisa mengacak urutan lagu yang menunggu di antrean tanpa menghentikan lagu yang sedang diputar.

## Perilaku

- `>shuffle` mengacak `MusicPlayer.queue` in-place dengan `random.shuffle`.
- `MusicPlayer.current` tidak disentuh; lagu aktif tetap berjalan.
- Antrean kosong → `❌ Antrean kosong.`
- Antrean berisi 1 lagu → `❌ Butuh minimal 2 lagu di antrean untuk diacak.`
- Sukses → `🔀 Antrean diacak (N lagu).`
- Tidak ada alias.
- `>queue` otomatis menampilkan urutan baru karena membaca `player.queue` saat dipanggil.

## Pendekatan

Logika pengacakan diletakkan di method murni `MusicPlayer.shuffle_queue() -> int` supaya bisa dites tanpa Discord. Command hanya menangani pesan ke user.

Alternatif yang ditolak: mencampur lagu aktif kembali ke antrean (menghentikan playback) dan menyimpan urutan asli untuk undo (tidak diminta, menambah state).

## Non-goal

- Tidak ada opsi `>shuffle` untuk memilih jumlah lagu.
- Tidak ada tombol shuffle di view `>queue`.
- Tidak ada undo urutan asli.

## Test

- Shuffle mengubah urutan tanpa mengubah isi antrean dan tidak menyentuh `player.current`.
- Antrean < 2 lagu mengembalikan 0 dan tidak mengubah apa pun.
