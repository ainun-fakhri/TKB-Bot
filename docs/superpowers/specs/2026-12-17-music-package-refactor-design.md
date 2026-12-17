# Design: Pecah `cogs/music.py` menjadi package `cogs/music/`

Tanggal: 2026-12-17
Branch: `refactor/music-package`

## Tujuan

`cogs/music.py` sudah 2.558 baris dan mencampur model, ekstraksi, autoplay,
voice, playback, skip vote, view, dan command. Pecah menjadi package
`cogs/music/` agar setiap fitur punya file sendiri, tanpa mengubah perilaku,
nama command, alias, kategori `>help`, maupun API publik yang dipakai test dan
script.

## Non-goal

- Tidak mengubah perilaku command, pesan, cooldown, timeout, atau alur musik.
- Tidak mengubah `utils.py` atau `config.py`.
- Tidak mengubah desain state `MusicPlayer` atau menambah fitur baru.
- Tidak memecah menjadi beberapa `commands.Cog`; tetap satu cog `Music`.

## Pendekatan yang dipilih

Dua pendekatan dipertimbangkan:

1. **Package `cogs/music/` + mixin per fitur (dipilih).** Satu class `Music`
   dirakit dari mixin. Perubahan mekanis, nama method dan perilaku tetap,
   test lama hampir seluruhnya tetap jalan.
2. **Cog tipis + service class terpisah.** Batas tanggung jawab lebih tegas,
   tetapi refactor besar dan berisiko regresi pada state/test. Tidak dipilih.

## Struktur file

```text
cogs/music/
  __init__.py     # setup(client), re-export API publik untuk kompatibilitas
  cog.py          # class Music: __init__, cog_load, cog_unload, get_player,
                  # _require_same_voice
  models.py       # Track, MusicPlayer, has_human_members
  tracks.py       # first_entry, track_from_entry, track_from_flat_entry,
                  # track_from_spotify_metadata, YDL_BASE_OPTIONS, EMBED_COLOUR
  extraction.py   # ExtractionMixin: YouTube/SoundCloud/Spotify, playlist,
                  # resolve_track/resolve_pending/prefetch
  autoplay.py     # AutoplayMixin + autoplay_candidates + command >autoplay
  voice.py        # VoiceMixin: koneksi/pemulihan voice, listener
                  # on_voice_state_update, command >join dan >leave
  playback.py     # PlaybackMixin: play_next, _play_next_locked,
                  # _on_track_finished, command >play + playlist helper,
                  # >pause, >resume, >stop
  skip_vote.py    # SkipVoteView + SkipVoteMixin: vote skip, >skip, >forceskip
  queue.py        # MusicQueueView + QueueMixin: >queue, >np, >shuffle,
                  # >remove, >volume
```

`cogs/music.py`, `cogs/_music_queue_view.py`, dan `cogs/_skip_vote_view.py`
dihapus setelah isinya dipindah.

## Detail rakitan class

```python
class Music(
    ExtractionMixin,
    AutoplayMixin,
    VoiceMixin,
    PlaybackMixin,
    SkipVoteMixin,
    QueueMixin,
    commands.Cog,
):
    ...
```

Discord.py memindai seluruh MRO saat membentuk cog, sehingga command dan
listener yang didekorasi di mixin tetap terdaftar. Mixin tidak mewarisi
`commands.Cog`; hanya `Music` yang melakukannya.

Method antarfitur tetap dipanggil lewat `self` seperti sekarang (misalnya
`self.resolve_track`, `self._perform_skip`, `self._notify`). Referensi tipe
lintas modul memakai `TYPE_CHECKING` untuk mencegah import melingkar.
`MusicPlayer._empty_disconnect_countdown` memakai fungsi murni
`has_human_members` di `models.py`, bukan `Music._has_human_members`, agar
`models.py` tidak perlu mengimpor cog.

## Kompatibilitas

- `cogs/music/__init__.py` me-re-export minimal:
  `Music`, `MusicPlayer`, `Track`, `autoplay_candidates`, `first_entry`,
  `track_from_entry`, `track_from_flat_entry`, `track_from_spotify_metadata`,
  `MusicQueueView`, `SkipVoteView`, `EMBED_COLOUR`, `YDL_BASE_OPTIONS`,
  `discord`, dan `YoutubeDL`.
- Re-export `discord` dan `YoutubeDL` menjaga target monkeypatch test
  `cogs.music.discord.FFmpegPCMAudio` dan
  `cogs.music.YoutubeDL.extract_info`; keduanya adalah modul/class object yang
  sama dengan yang dipakai modul fitur.
- `scripts/check_music.py` tetap memakai `from cogs.music import Music, Track`.
- `tests/test_skip_vote.py` diubah mengimpor `SkipVoteView` dari
  `cogs.music.skip_vote` (path lama `cogs._skip_vote_view` hilang).
- Loader di `main.py` diperluas: selain file `cogs/*.py`, muat package
  `cogs/<nama>/` yang punya `__init__.py` (tetap melewati nama berawalan `_`).
  Ekstensi dimuat sebagai `cogs.<nama>`; untuk file tetap `cogs.<stem>`.
- `cogs/music/cog.py` memakai nama class `Music`, sehingga
  `HELP_CATEGORY_NAMES["Music"]` dan kategorisasi `>help` tidak berubah.
- Nama logger tetap `tkb-bot.music`; semua modul memakai logger yang sama.

## Dokumentasi

- `AGENTS.md`: perbarui struktur proyek, referensi `cogs/music.py`, dan
  tambahkan catatan update tanggal ini.
- `README.md`: perbarui daftar struktur proyek yang menyebut `music.py`.

## Verifikasi

1. `poetry run python -m compileall -q main.py config.py utils.py cogs tests scripts`
2. `poetry run pytest` (seluruh test, termasuk `test_music.py`, `test_skip_vote.py`,
   `test_help.py`).
3. Script load cog dari AGENTS.md memastikan semua cog termuat, command musik
   lengkap (termasuk alias), dan cog `Music` ada.
4. Cek `main.load()` memuat package `cogs.music` sebagai `cogs.music`.
5. `git diff --stat` memastikan file lama terhapus dan tidak ada file rahasia.

## Hal yang diserahkan ke builder

- Urutan pemindahan method yang aman dan rollback bertahap tidak diperlukan
  karena perubahan dilakukan dalam satu commit logis.
- Rapikan import yang tidak terpakai di tiap modul tanpa mengubah perilaku.
