# Antrean Playlist Instan + Prefetch — Rencana Implementasi

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `>play <playlist>` langsung menampilkan seluruh playlist di antrean dan memutar lagu pertama tanpa menunggu ekstraksi massal, dengan tiga lagu berikutnya disiapkan di latar belakang.

**Architecture:** Playlist diambil sebagai daftar ringan (flat/metadata), lalu diubah menjadi `Track` yang belum punya stream URL. Stream baru di-resolve saat giliran oleh `resolve_pending`, dengan prefetch sekuensial 3 track ke depan. `play_next` menjadi loop yang di-serialisasi per player dan punya state `preparing` agar `>skip`/`>stop` tetap bekerja saat resolve berjalan.

**Tech Stack:** Python 3.11+, discord.py 2.7, yt-dlp, aiohttp, pytest, asyncio.

**Spec:** `docs/superpowers/specs/2026-12-14-playlist-instant-queue-design.md`

## Global Constraints

- Prefix command `>`; jangan ubah perilaku command lain.
- Semua I/O eksternal async + timeout; tidak boleh memakai `requests`.
- Batas antrean `MUSIC_MAX_QUEUE = 50`; batas durasi `MUSIC_MAX_TRACK_SECONDS = 600`.
- Prefetch maksimal 3 track dan sekuensial (jangan paralel).
- Jangan menambah dependency baru.
- Test tidak boleh menyentuh jaringan atau Discord asli.
- Jangan commit `.env` atau rahasia.
- Pesan/embed mengikuti gaya yang sudah ada; queue tetap plain text tanpa bold.
- Conventional Commits per tugas.

## Review Focus

1. **Stop/leave saat lagu pertama sedang di-resolve** — tidak boleh ada audio yang mulai setelah resolve selesai. Test di Task 4.
2. **Voice terputus saat resolve** — track tidak boleh masuk antrean dua kali. Test di Task 3 dan Task 4.
3. **Track gagal resolve** — prefetch tidak boleh memilih track yang sama terus, dan playback tidak boleh loop tanpa akhir. Test di Task 3 dan Task 4.
4. **Track unresolved** — URL stream kosong tidak boleh sampai ke `FFmpegPCMAudio`. Test di Task 2 dan Task 4.
5. **`>play` baru saat lagu sedang disiapkan** — hanya menambah ke antrean, tidak memulai loop playback kedua. Test di Task 4.

---

### Task 1: Konfigurasi prefetch dan `track_id` Spotify

**Files:**
- Modify: `config.py:56-61`
- Modify: `utils.py:454-461`, `utils.py:536-578`
- Test: `tests/test_music.py:105-133`, `tests/test_music.py:413-419`

**Interfaces:**
- Consumes: tidak ada.
- Produces: `config.MUSIC_PREFETCH_COUNT: int = 3`, `config.MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS: int = 20`, `utils.SpotifyTrackMetadata.track_id: str = ""`.

- [ ] **Step 1: Tulis test yang gagal**

Di `tests/test_music.py`, tambahkan assertion `track_id` ke `test_parse_spotify_track_payload` (payload diberi `"id": "abc123"`) dan test baru:

```python
def test_parse_spotify_track_payload_without_id_leaves_track_id_empty() -> None:
    metadata = utils.parse_spotify_track_payload(
        {"name": "Lagu", "artists": [{"name": "A"}]}
    )
    assert metadata.track_id == ""
```

Tambahkan juga ke `test_music_config_values`:

```python
assert config.MUSIC_PREFETCH_COUNT == 3
assert config.MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS == 20
```

- [ ] **Step 2: Jalankan test untuk memastikan gagal**

Run: `poetry run pytest tests/test_music.py::test_parse_spotify_track_payload tests/test_music.py::test_music_config_values -v`
Expected: FAIL karena `track_id`/konstanta belum ada.

- [ ] **Step 3: Implementasi**

`config.py`, setelah konstanta musik yang ada:

```python
MUSIC_PREFETCH_COUNT = 3
MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS = 20
```

`utils.SpotifyTrackMetadata`: tambahkan field terakhir `track_id: str = ""`.

`parse_spotify_track_payload`: sebelum `return`, ambil id:

```python
raw_track_id = payload.get("id")
track_id = raw_track_id.strip() if isinstance(raw_track_id, str) else ""
```

lalu sertakan `track_id=track_id` di konstruktor. Jangan ubah `parse_spotify_oembed_payload`.

- [ ] **Step 4: Jalankan test untuk memastikan lulus**

Run: `poetry run pytest tests/test_music.py -q`
Expected: PASS semua.

- [ ] **Step 5: Commit**

```bash
git add config.py utils.py tests/test_music.py
git commit -m "feat(music): siapkan konfigurasi prefetch dan id track Spotify"
```

---

### Task 2: Model `Track` lazy dan helper metadata

**Files:**
- Modify: `cogs/music.py:39-58` (`Track`), tambah helper setelah `track_from_entry`
- Test: `tests/test_music.py`

**Interfaces:**
- Consumes: `utils.MusicQuery`, `utils.SpotifyTrackMetadata`, `config.SPOTIFY_TRACK_PAGE_URL`.
- Produces:
  - `Track.url: str = ""`, `Track.query: utils.MusicQuery | None = None`, `Track.resolve_failed: bool = False`, properti `Track.is_resolved -> bool`.
  - `track_from_flat_entry(entry: dict[str, Any], source: str) -> Optional[Track]`
  - `track_from_spotify_metadata(metadata: utils.SpotifyTrackMetadata) -> Track`

- [ ] **Step 1: Tulis test yang gagal**

```python
def test_track_is_resolved_only_with_stream_url() -> None:
    assert _track().is_resolved is True
    pending = Track(title="Lagu", webpage_url="https://youtu.be/abc")
    assert pending.is_resolved is False
    assert pending.display_url == "https://youtu.be/abc"


def test_track_from_flat_entry_builds_unresolved_youtube_track() -> None:
    entry = {
        "id": "abc123",
        "title": "Lagu",
        "duration": 180,
        "uploader": "Channel",
        "thumbnails": [{"url": "https://img.example/kecil.jpg"},
                       {"url": "https://img.example/besar.jpg"}],
    }
    track = track_from_flat_entry(entry, "YouTube")
    assert track is not None
    assert track.is_resolved is False
    assert track.url == ""
    assert track.webpage_url == "https://www.youtube.com/watch?v=abc123"
    assert track.query == utils.MusicQuery(
        kind="youtube", value="https://www.youtube.com/watch?v=abc123"
    )
    assert track.duration_seconds == 180
    assert track.uploader == "Channel"
    assert track.thumbnail == "https://img.example/besar.jpg"


def test_track_from_flat_entry_rejects_entry_without_id_or_url() -> None:
    assert track_from_flat_entry({"title": "Lagu"}, "YouTube") is None


def test_track_from_spotify_metadata_builds_lazy_search_track() -> None:
    metadata = utils.SpotifyTrackMetadata(
        title="Yellow",
        artist="Coldplay",
        duration_seconds=266,
        thumbnail="https://img.example/cover.jpg",
        track_id="4uLU6hMCjMI75M1A2tKUQC",
    )
    track = track_from_spotify_metadata(metadata)
    assert track.is_resolved is False
    assert track.title == "Yellow"
    assert track.uploader == "Coldplay"
    assert track.query == utils.MusicQuery(kind="search", value="Yellow Coldplay")
    assert track.webpage_url == (
        "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"
    )
```

Tambahkan import `track_from_flat_entry, track_from_spotify_metadata` di `tests/test_music.py`.

- [ ] **Step 2: Jalankan test untuk memastikan gagal**

Run: `poetry run pytest tests/test_music.py -q -k "flat_entry or spotify_metadata or is_resolved"`
Expected: FAIL karena helper/field belum ada.

- [ ] **Step 3: Implementasi**

`Track` menjadi `@dataclass` mutable dengan field baru di akhir:

```python
query: Optional[utils.MusicQuery] = None
resolve_failed: bool = False

@property
def is_resolved(self) -> bool:
    return bool(self.url)
```

Buat `url: str = ""` (default) dan pertahankan field lama. `track_from_entry` tidak berubah.

`track_from_flat_entry`: ambil `webpage_url`/`original_url` yang valid; fallback ke watch URL dari `id`; fallback ke `url` yang berupa http(s). Thumbnail: `thumbnail`, lalu `thumbnails` dari belakang. Durasi dengan konversi aman. Kembalikan `Track(url="", query=MusicQuery(kind="youtube", value=webpage_url), ...)` atau `None` bila tidak ada halaman.

`track_from_spotify_metadata`: bangun `webpage_url` dari `config.SPOTIFY_TRACK_PAGE_URL` bila `metadata.track_id`, uploader `metadata.artist or "Spotify"`, query `MusicQuery(kind="search", value=metadata.search_query)`.

- [ ] **Step 4: Jalankan test**

Run: `poetry run pytest tests/test_music.py -q`
Expected: PASS, termasuk test lama `Track(...)` dan `track_from_entry`.

**Review Focus test:** unresolved track hanya boleh diputar lewat resolve; `is_resolved` False dan `url == ""` dipastikan di sini.

- [ ] **Step 5: Commit**

```bash
git add cogs/music.py tests/test_music.py
git commit -m "feat(music): tambah model track lazy untuk playlist"
```

---

### Task 3: Resolve saat giliran, prefetch, dan state player

**Files:**
- Modify: `cogs/music.py` (`MusicPlayer`, `Music`)
- Test: `tests/test_music.py`

**Interfaces:**
- Consumes: `Track.is_resolved`, `track.query`, `resolve_track`, `config.MUSIC_PREFETCH_COUNT`.
- Produces:
  - `MusicPlayer.resolve_tasks: dict[int, asyncio.Task]`
  - `MusicPlayer.prefetch_task: Optional[asyncio.Task]`
  - `MusicPlayer.cancel_prefetch() -> None`
  - `Music.resolve_pending(player, track) -> Optional[Track]`
  - `Music.schedule_prefetch(player) -> None`
  - `Music._prefetch_worker(player) -> None`

- [ ] **Step 1: Tulis test yang gagal**

```python
def test_resolve_pending_fills_stream_and_missing_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog = Music(client=None)  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        pending = Track(
            title="Lagu",
            duration_seconds=0,
            webpage_url="https://youtu.be/abc",
            uploader="YouTube",
            thumbnail="",
            query=utils.MusicQuery(kind="youtube", value="https://youtu.be/abc"),
        )
        resolved = _track("Hasil")
        resolved.duration_seconds = 200
        resolved.thumbnail = "https://img.example/thumb.jpg"
        resolved.webpage_url = "https://youtu.be/abc"
        resolved.http_headers = {"User-Agent": "UA"}

        async def fake_resolve(query):
            return resolved

        monkeypatch.setattr(cog, "resolve_track", fake_resolve)

        result = await cog.resolve_pending(player, pending)

        assert result is pending
        assert pending.is_resolved is True
        assert pending.duration_seconds == 200
        assert pending.thumbnail == "https://img.example/thumb.jpg"
        assert pending.http_headers == {"User-Agent": "UA"}
        assert pending.uploader == "YouTube"  # metadata playlist dipertahankan
    asyncio.run(run())


def test_resolve_pending_dedupes_concurrent_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog = Music(client=None)  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        pending = Track(title="Lagu", query=utils.MusicQuery(kind="search", value="x"))
        calls = 0

        async def fake_resolve(query):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.01)
            return _track("Hasil")

        monkeypatch.setattr(cog, "resolve_track", fake_resolve)

        results = await asyncio.gather(
            cog.resolve_pending(player, pending),
            cog.resolve_pending(player, pending),
        )

        assert results == [pending, pending]
        assert calls == 1
    asyncio.run(run())


def test_resolve_pending_marks_failure_and_does_not_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog = Music(client=None)  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        pending = Track(title="Lagu", query=utils.MusicQuery(kind="search", value="x"))
        calls = 0

        async def fake_resolve(query):
            nonlocal calls
            calls += 1
            return None

        monkeypatch.setattr(cog, "resolve_track", fake_resolve)

        assert await cog.resolve_pending(player, pending) is None
        assert pending.resolve_failed is True
        assert await cog.resolve_pending(player, pending) is None
        assert calls == 1
    asyncio.run(run())


def test_prefetch_worker_prepares_limited_upcoming_tracks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        monkeypatch.setattr(config, "MUSIC_PREFETCH_COUNT", 2)
        cog = Music(client=None)  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        pending = [
            Track(title=str(i), query=utils.MusicQuery(kind="search", value=str(i)))
            for i in range(4)
        ]
        player.queue.extend(pending)

        async def fake_resolve(query):
            return _track(query.value)

        monkeypatch.setattr(cog, "resolve_track", fake_resolve)

        await cog._prefetch_worker(player)

        assert [track.is_resolved for track in pending] == [True, True, False, False]
    asyncio.run(run())


def test_cancel_prefetch_leaves_running_resolve_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog = Music(client=None)  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        pending = Track(title="Lagu", query=utils.MusicQuery(kind="search", value="x"))
        started = asyncio.Event()
        release = asyncio.Event()

        async def fake_resolve(query):
            started.set()
            await release.wait()
            return _track("Hasil")

        monkeypatch.setattr(cog, "resolve_track", fake_resolve)

        player.queue.append(pending)
        cog.schedule_prefetch(player)
        await started.wait()
        player.cancel_prefetch()
        release.set()
        await asyncio.sleep(0.02)

        assert pending.is_resolved is True
        assert player.prefetch_task is None
        assert pending.resolve_failed is False
    asyncio.run(run())


def test_handle_disconnect_does_not_requeue_track_being_prepared() -> None:
    guild = FakeGuild()
    channel = FakeVoiceChannel(10, guild)
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    player.voice_client = FakeVoiceClient(channel)
    pending = Track(title="Lagu", query=utils.MusicQuery(kind="search", value="x"))
    player.current = pending
    player.preparing = pending

    interrupted = player.handle_disconnect()

    assert interrupted is None
    assert player.queue == []
    assert player.current is None
```

Catatan: test yang memakai `FakeGuild`/`FakeVoiceClient` diletakkan setelah definisi fake tersebut.

- [ ] **Step 2: Jalankan test untuk memastikan gagal**

Run: `poetry run pytest tests/test_music.py -q -k "resolve_pending or prefetch or prepared"`
Expected: FAIL karena method/field belum ada.

- [ ] **Step 3: Implementasi**

`MusicPlayer`:

```python
prefetch_task: Optional[asyncio.Task] = field(default=None, repr=False)
resolve_tasks: dict[int, asyncio.Task] = field(default_factory=dict, repr=False)

def cancel_prefetch(self) -> None:
    if self.prefetch_task and not self.prefetch_task.done():
        self.prefetch_task.cancel()
    self.prefetch_task = None
```

Panggil `cancel_prefetch()` di `disconnect()` dan `handle_disconnect()`. Di `handle_disconnect`, `interrupted = None` bila `self.preparing is not None`, selain itu seperti sekarang.

`Music._resolve_stream_for(track)`: ambil `query = track.query or MusicQuery(kind="search", value=track.webpage_url or track.title)`, `await self.resolve_track(query)`, tangkap `CancelledError` lalu `raise`, tangkap `Exception` lain → log + `None`. Bila hasil ada, salin `url`, `http_headers`; isi `webpage_url`, `thumbnail`, `uploader` bila kosong/`"Unknown"`; isi `duration_seconds` bila `<= 0`. Bila gagal set `resolve_failed = True`.

`Music.resolve_pending(player, track)`: cek resolved/failed; dedupe lewat `player.resolve_tasks[id(track)]`; done-callback menghapus entri; `await task`.

`Music.schedule_prefetch(player)`: buat task bila belum ada task aktif dan ada track `not is_resolved and not resolve_failed`.

`Music._prefetch_worker(player)`: loop; ambil maksimal `config.MUSIC_PREFETCH_COUNT` track queue yang belum resolved/gagal; berhenti bila kosong; `await asyncio.shield(self.resolve_pending(player, upcoming[0]))`; tangkap `CancelledError` dan berhenti. Di `finally`, set `player.prefetch_task = None` hanya bila task itu masih menunjuk ke task sekarang.

- [ ] **Step 4: Jalankan test**

Run: `poetry run pytest tests/test_music.py -q`
Expected: PASS.

**Review Focus test:** track gagal tidak dipilih ulang prefetch (test prefetch hanya menyiapkan 2 dari 4); disconnect saat prepare tidak menduplikasi track.

- [ ] **Step 5: Commit**

```bash
git add cogs/music.py tests/test_music.py
git commit -m "feat(music): tambah resolve lazy dan prefetch antrean"
```

---

### Task 4: `play_next` loop, lock, dan kontrol saat menyiapkan

**Files:**
- Modify: `cogs/music.py` (`play_next`, `skip`, `stop`, `play`, `nowplaying`, `MusicPlayer`)
- Test: `tests/test_music.py`

**Interfaces:**
- Consumes: `resolve_pending`, `schedule_prefetch`, `Track.is_resolved`, `Track.query`.
- Produces:
  - `MusicPlayer.playback_lock: asyncio.Lock`
  - `MusicPlayer.preparing: Optional[Track]`
  - `MusicPlayer.drop_prepared_track: bool`
  - `Music.play_next(player, channel)` tetap signature lama.

- [ ] **Step 1: Tulis test yang gagal**

```python
def test_play_next_skips_failed_track_and_plays_next(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, _, cog, player = _voice_setup()
        voice = FakeVoiceClient(channel)
        player.voice_client = voice
        failed = Track(title="Gagal", resolve_failed=True)
        good = _track("Bagus")
        player.queue.extend([failed, good])
        text = FakeTextChannel()

        await cog.play_next(player, text)

        assert voice.playing is True
        assert player.current is good
        assert any("Lewati" in str(m) for m in text.messages)
    asyncio.run(run())


def test_play_next_skips_track_over_duration_limit_after_resolve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, _, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        pending = Track(
            title="Panjang",
            duration_seconds=700,
            query=utils.MusicQuery(kind="search", value="x"),
        )
        good = _track("Bagus")
        player.queue.extend([pending, good])

        async def fake_resolve(p, track):
            return track

        monkeypatch.setattr(cog, "resolve_pending", fake_resolve)

        await cog.play_next(player, FakeTextChannel())

        assert player.current is good
    asyncio.run(run())


def test_play_next_schedules_prefetch_after_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, _, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        player.queue.append(_track("Lagu"))
        scheduled = []
        monkeypatch.setattr(cog, "schedule_prefetch", lambda p: scheduled.append(p))

        await cog.play_next(player, FakeTextChannel())

        assert scheduled == [player]
    asyncio.run(run())


def test_play_next_is_serialized_by_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, _, cog, player = _voice_setup()
        voice = FakeVoiceClient(channel)
        player.voice_client = voice
        player.queue.extend([_track("a"), _track("b")])
        played = []
        original = voice.play

        def play(source, *, after=None):
            played.append(player.current.title)
            original(source, after=after)

        monkeypatch.setattr(voice, "play", play)

        await asyncio.gather(
            cog.play_next(player, FakeTextChannel()),
            cog.play_next(player, FakeTextChannel()),
        )

        assert played == ["a"]
        assert player.queue == [_track("b")] or [t.title for t in player.queue] == ["b"]
    asyncio.run(run())


def test_skip_during_prepare_drops_pending_track(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        pending = Track(title="A", query=utils.MusicQuery(kind="search", value="a"))
        player.queue.extend([pending, _track("B")])
        player.preparing = pending
        player.current = pending
        called = []

        async def fake_play_next(p, c):
            called.append((p, c))

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.skip.callback(cog, ctx)

        assert player.drop_prepared_track is True
        assert player.current is None
        assert called == []
    asyncio.run(run())


def test_stop_during_prepare_marks_prepared_track_dropped() -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        pending = Track(title="A", query=utils.MusicQuery(kind="search", value="a"))
        player.preparing = pending
        player.current = pending
        player.queue.append(pending)

        await cog.stop.callback(cog, ctx)

        assert player.drop_prepared_track is True
        assert player.queue == []
        assert player.current is None
    asyncio.run(run())


def test_play_during_prepare_only_enqueues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        player.preparing = Track(title="A", query=utils.MusicQuery(kind="search", value="a"))
        player.current = player.preparing
        called = []

        async def fake_play_next(p, c):
            called.append((p, c))

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        async def fake_resolve(query):
            return _track("Baru")

        monkeypatch.setattr(cog, "resolve_track", fake_resolve)

        await cog.play.callback(cog, ctx, query="lagu baru")

        assert called == []
        assert [t.title for t in player.queue] == ["Baru"]
    asyncio.run(run())


def test_nowplaying_shows_preparing_status() -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        pending = Track(title="A", webpage_url="https://youtu.be/a")
        player.preparing = pending
        player.current = pending

        await cog.nowplaying.callback(cog, ctx)

        embed = ctx.channel.messages[-1]
        assert any(field.value == "⏳ Menyiapkan" for field in embed.fields)
    asyncio.run(run())
```

Test `play_next` memakai `discord.FFmpegPCMAudio`; konstruktor tidak menjalankan proses, hanya `FakeVoiceClient.play` yang dipanggil, jadi aman tanpa ffmpeg.

- [ ] **Step 2: Jalankan test untuk memastikan gagal**

Run: `poetry run pytest tests/test_music.py -q -k "play_next or during_prepare or preparing"`
Expected: FAIL.

- [ ] **Step 3: Implementasi**

`MusicPlayer`: tambah `playback_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)`, `preparing: Optional[Track] = None`, `drop_prepared_track: bool = False`.

`play_next` menjadi `async with player.playback_lock:` yang memanggil loop internal. Di awal, bila `player.voice_client` ada dan `is_playing()` bernilai True, return tanpa memutar apa pun (mencegah lagu tumpang tindih saat pemanggil kedua menunggu lock). Loop:

1. queue kosong → reset + idle, return.
2. pop.
3. bila unresolved: set `preparing`/`current`, bump token, `await resolve_pending` dalam `try/finally` yang mereset `preparing`. Setelah await:
   - token basi + `drop_prepared_track` → reset flag, buang, lanjut;
   - token basi tanpa flag → kembalikan ke depan queue (bila muat), reset state, return;
   - hasil `None` → reset current, pesan "⚠️ Lewati **judul**: tidak tersedia.", lanjut.
4. cek durasi → pesan + lanjut bila terlalu panjang.
5. voice tidak tersambung → kembalikan ke depan queue + pesan, return.
6. bump token, set current, buat `FFmpegPCMAudio`/volume, `play`, kirim embed, `schedule_prefetch`, return.
7. exception → pesan, reset state, lanjut.

`disconnect()` dan `stop` set `drop_prepared_track = True`; `skip` saat `preparing` set flag + bump token + reset state dan **tidak** memanggil `play_next`; `stop` membatalkan prefetch; `play` memperlakukan `preparing` seperti sedang sibuk (hanya enqueue); `nowplaying` memakai status "⏳ Menyiapkan" bila `preparing is not None`.

- [ ] **Step 4: Jalankan test**

Run: `poetry run pytest tests/test_music.py -q`
Expected: PASS.

**Review Focus test:** stop during prepare, lock serialization, and no double playback.

- [ ] **Step 5: Commit**

```bash
git add cogs/music.py tests/test_music.py
git commit -m "feat(music): putar lagu playlist saat giliran dengan kontrol aman"
```

---

### Task 5: Daftar playlist ringan dan handler instan

**Files:**
- Modify: `cogs/music.py` (`extract_youtube_playlist` → `fetch_youtube_playlist`, `extract_spotify_playlist`, `_play_youtube_playlist`, `_play_spotify_playlist`)
- Test: `tests/test_music.py`

**Interfaces:**
- Consumes: `track_from_flat_entry`, `track_from_spotify_metadata`, `config.MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS`.
- Produces:
  - `Music.fetch_youtube_playlist(playlist_id: str, limit: int) -> list[Track]`
  - `Music.extract_spotify_playlist(playlist_id: str, limit: int) -> list[utils.SpotifyTrackMetadata]`
  - Handler playlist mengisi queue tanpa memanggil `resolve_track`.

- [ ] **Step 1: Tulis test yang gagal**

```python
def test_play_youtube_playlist_enqueues_lazy_tracks_without_resolving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        lazy = [
            Track(title="A", query=utils.MusicQuery(kind="youtube", value="u1")),
            Track(title="B", query=utils.MusicQuery(kind="youtube", value="u2")),
        ]
        resolved_calls = []
        started = []

        async def fake_fetch(playlist_id, limit):
            assert limit == config.MUSIC_MAX_QUEUE
            return lazy

        async def fake_resolve(query):
            resolved_calls.append(query)
            return _track("stream")

        async def fake_play_next(p, c):
            started.append(c)

        monkeypatch.setattr(cog, "fetch_youtube_playlist", fake_fetch)
        monkeypatch.setattr(cog, "resolve_track", fake_resolve)
        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog._play_youtube_playlist(ctx, player, "PL123")

        assert [t.title for t in player.queue] == ["A", "B"]
        assert resolved_calls == []
        assert started == [ctx.channel]
    asyncio.run(run())


def test_play_spotify_playlist_builds_lazy_tracks_without_resolving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        metadata = [
            utils.SpotifyTrackMetadata(title="A", artist="Artis", track_id="id1"),
            utils.SpotifyTrackMetadata(title="B", artist="Artis", track_id="id2"),
        ]
        resolved_calls = []
        started = []

        async def fake_extract(playlist_id, limit):
            assert limit == config.MUSIC_MAX_QUEUE
            return metadata

        async def fake_resolve(query):
            resolved_calls.append(query)
            return _track("stream")

        async def fake_play_next(p, c):
            started.append(c)

        monkeypatch.setattr(cog, "extract_spotify_playlist", fake_extract)
        monkeypatch.setattr(cog, "resolve_track", fake_resolve)
        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog._play_spotify_playlist(ctx, player, "pl")

        assert [t.title for t in player.queue] == ["A", "B"]
        assert all(t.is_resolved is False for t in player.queue)
        assert resolved_calls == []
        assert started == [ctx.channel]
    asyncio.run(run())


def test_playlist_handler_rejects_full_queue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        for index in range(config.MUSIC_MAX_QUEUE):
            player.add_to_queue(_track(str(index)))
        called = []
        monkeypatch.setattr(
            cog, "fetch_youtube_playlist", lambda *a: called.append(a)
        )

        await cog._play_youtube_playlist(ctx, player, "PL123")

        assert any("Antrean penuh" in str(m) for m in ctx.channel.messages)
        assert called == []
    asyncio.run(run())


def test_fetch_youtube_playlist_uses_flat_entries_and_filters_duration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog = Music(client=None)  # type: ignore[arg-type]
        info = {
            "entries": [
                {"id": "a", "title": "A", "duration": 100},
                {"id": "b", "title": "B", "duration": 700},
                {"id": "c", "title": "C", "duration": 0},
            ]
        }

        def fake_extract(self, url, download=False):
            return info

        monkeypatch.setattr("cogs.music.YoutubeDL.extract_info", fake_extract)

        tracks = await cog.fetch_youtube_playlist("PL123", 10)

        assert [t.title for t in tracks] == ["A", "C"]
        assert all(t.is_resolved is False for t in tracks)
    asyncio.run(run())
```

- [ ] **Step 2: Jalankan test untuk memastikan gagal**

Run: `poetry run pytest tests/test_music.py -q -k "playlist"`
Expected: FAIL.

- [ ] **Step 3: Implementasi**

`fetch_youtube_playlist`: opsi `extract_flat: "in_playlist"`, `noplaylist: False`, `ignoreerrors: True`; timeout `config.MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS`; bangun `track_from_flat_entry`; buang durasi > batas; berhenti saat `len(tracks) >= limit`.

`extract_spotify_playlist(playlist_id, limit)`: return `[]` bila `limit <= 0`; berhenti/truncate saat mencapai `limit`.

Handler YouTube/Spotify: cek antrean penuh sebelum fetch; kirim pesan memuat; retry 2x; bangun lazy track; enqueue sampai kapasitas; kirim embed ringkasan dengan catatan kapasitas; panggil `play_next` bila tidak ada yang diputar/menyiapkan, selain itu `schedule_prefetch`. Tidak ada `resolve_track` di handler.

- [ ] **Step 4: Jalankan test**

Run: `poetry run pytest tests/test_music.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add cogs/music.py tests/test_music.py
git commit -m "feat(music): isi antrean playlist secara instan"
```

---

### Task 6: Dokumentasi dan verifikasi penuh

**Files:**
- Modify: `README.md` (bagian Musik/Playlist)
- Modify: `AGENTS.md` (bagian musik/known issues)
- Modify: `docs/superpowers/specs/2026-12-14-playlist-instant-queue-design.md` (status)

**Interfaces:**
- Consumes: semua perilaku Task 1–5.
- Produces: dokumentasi yang cocok dengan perilaku baru.

- [ ] **Step 1: Perbarui README bagian Playlist**

Ganti penjelasan "Bot akan mengunduh semua track dari playlist" dengan: daftar playlist langsung masuk antrean; stream dicari saat giliran; tiga lagu berikutnya disiapkan di belakang; lagu unavailable/terlalu panjang dilewati saat giliran. Sebutkan `MUSIC_PREFETCH_COUNT` dan `MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS`.

- [ ] **Step 2: Perbarui AGENTS.md**

Di ringkasan fitur musik/known issues: catat model lazy + prefetch, dua config baru, dan batasan bahwa unavailable baru diketahui saat giliran.

- [ ] **Step 3: Verifikasi kompilasi dan test**

Run: `poetry run python -m compileall -q main.py config.py utils.py cogs tests scripts`
Expected: tidak ada output error.

Run: `poetry run pytest`
Expected: semua test lulus.

Run:
```bash
poetry run python - <<'PY'
import asyncio
import main

async def check():
    await main.load()
    print("commands:", sorted(c.name for c in main.client.commands))
    print("cogs:", sorted(main.client.cogs))
    await main.client.close()

asyncio.run(check())
PY
```
Expected: semua cog termuat, tidak ada exception.

- [ ] **Step 4: Commit**

```bash
git add README.md AGENTS.md docs/superpowers/specs/2026-12-14-playlist-instant-queue-design.md
git commit -m "docs(music): dokumentasikan antrean playlist instan"
```

---

## Catatan eksekusi

- Urutan tugas penting: Task 1 → 2 → 3 → 4 → 5 → 6.
- Jangan menjalankan bot dengan token asli.
- Bila test lama gagal karena `Track` sekarang mutable, perbaiki test/konstruktor
  tanpa mengubah perilaku yang diuji.
- Bila `discord.FFmpegPCMAudio` perlu di-monkeypatch di lingkungan tanpa ffmpeg,
  lakukan di test, bukan di kode produksi.
