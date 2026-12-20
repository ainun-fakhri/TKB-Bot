"""Test logika musik tanpa koneksi Discord atau jaringan."""

import asyncio
from types import SimpleNamespace

import discord
import pytest
from yt_dlp.utils import DownloadError

import config
import utils
from cogs.music import (
    Music,
    MusicPlayer,
    MusicQueueView,
    Track,
    autoplay_candidates,
    first_entry,
    track_from_entry,
    track_from_flat_entry,
    track_from_spotify_metadata,
)


class _FakePCMAudio(discord.AudioSource):
    """Pengganti FFmpegPCMAudio agar test tidak menjalankan proses ffmpeg."""

    def __init__(self, source, **kwargs) -> None:
        self.source = source
        self.stderr = kwargs.get("stderr")

    def read(self) -> bytes:
        return b""


@pytest.fixture(autouse=True)
def _no_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cegah test menyentuh ffmpeg atau jaringan lewat konstruktor audio."""
    monkeypatch.setattr("cogs.music.discord.FFmpegPCMAudio", _FakePCMAudio)


def _track(title: str = "Lagu") -> Track:
    return Track(
        title=title,
        url="https://example.com/stream",
        duration_seconds=180,
        uploader="Uploader",
    )


def test_classify_music_query_youtube_urls() -> None:
    for query in (
        "https://www.youtube.com/watch?v=abc123",
        "youtube.com/watch?v=abc123&t=10",
        "https://youtu.be/abc123",
        "https://music.youtube.com/watch?v=abc123",
        "https://youtube.com/shorts/abc123",
    ):
        result = utils.classify_music_query(query)
        assert result.kind == "youtube"
        assert result.value == query


def test_classify_music_query_spotify_track() -> None:
    track_id = "4uLU6hMCjMI75M1A2tKUQC"
    for query in (
        f"https://open.spotify.com/track/{track_id}",
        f"open.spotify.com/track/{track_id}?si=abc",
        f"https://open.spotify.com/track/{track_id}?si=abc#frag",
        f"https://open.spotify.com/intl-id/track/{track_id}",
    ):
        result = utils.classify_music_query(query)
        assert result.kind == "spotify"
        assert result.track_id == track_id


def test_classify_music_query_plain_text_and_playlist_spotify() -> None:
    assert utils.classify_music_query("Semua Tentang Kita").kind == "search"
    assert (
        utils.classify_music_query(
            "https://open.spotify.com/playlist/4uLU6hMCjMI75M1A2tKUQC"
        ).kind
        == "spotify_playlist"
    )
    assert (
        utils.classify_music_query("https://open.spotify.com/track/terlalu-pendek").kind
        == "search"
    )


def test_classify_music_query_rejects_empty() -> None:
    with pytest.raises(ValueError):
        utils.classify_music_query("   ")


def test_parse_spotify_oembed_payload() -> None:
    metadata = utils.parse_spotify_oembed_payload(
        {
            "title": " Yellow ",
            "author_name": " Coldplay ",
            "thumbnail_url": " https://img.example/cover.jpg ",
        }
    )

    assert metadata.title == "Yellow"
    assert metadata.artist == "Coldplay"
    assert metadata.thumbnail == "https://img.example/cover.jpg"
    assert metadata.search_query == "Yellow Coldplay"


def test_parse_spotify_oembed_payload_without_artist() -> None:
    metadata = utils.parse_spotify_oembed_payload({"title": "Yellow"})

    assert metadata.artist == ""
    assert metadata.search_query == "Yellow"


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {},
        {"title": ""},
        {"title": 123},
    ],
)
def test_parse_spotify_oembed_payload_invalid(payload) -> None:
    with pytest.raises(ValueError):
        utils.parse_spotify_oembed_payload(payload)


def test_parse_spotify_track_payload() -> None:
    metadata = utils.parse_spotify_track_payload(
        {
            "id": "abc123",
            "name": "Yellow",
            "duration_ms": 266_000,
            "artists": [{"name": "Coldplay"}],
            "album": {"images": [{"url": "https://img.example/cover.jpg"}]},
        }
    )

    assert metadata.title == "Yellow"
    assert metadata.artist == "Coldplay"
    assert metadata.duration_seconds == 266
    assert metadata.thumbnail == "https://img.example/cover.jpg"
    assert metadata.track_id == "abc123"


def test_parse_spotify_track_payload_without_id_leaves_track_id_empty() -> None:
    metadata = utils.parse_spotify_track_payload(
        {"name": "Lagu", "artists": [{"name": "A"}]}
    )

    assert metadata.track_id == ""


def test_parse_spotify_track_payload_joins_artists_and_tolerates_missing_image() -> (
    None
):
    metadata = utils.parse_spotify_track_payload(
        {
            "name": "Lagu",
            "duration_ms": -1,
            "artists": [{"name": "A"}, {"name": "B"}, {}],
        }
    )

    assert metadata.artist == "A, B"
    assert metadata.duration_seconds == 0
    assert metadata.thumbnail == ""


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"name": ""},
        {"name": "Lagu"},
        {"name": "Lagu", "artists": []},
        {"name": "Lagu", "artists": [{"name": ""}]},
        {"name": "Lagu", "artists": [{}]},
    ],
)
def test_parse_spotify_track_payload_invalid(payload) -> None:
    with pytest.raises(ValueError):
        utils.parse_spotify_track_payload(payload)


def test_first_entry_handles_video_and_search_results() -> None:
    video = {"title": "Lagu", "url": "https://stream"}
    assert first_entry(video) == video

    search = {"entries": [video, {"title": "lain"}]}
    assert first_entry(search) == video

    assert first_entry({"entries": []}) is None
    assert first_entry({"entries": [None]}) is None
    assert first_entry(None) is None


def test_track_duration_limit() -> None:
    assert utils.is_track_duration_allowed(0, 600) is True
    assert utils.is_track_duration_allowed(600, 600) is True
    assert utils.is_track_duration_allowed(601, 600) is False

    with pytest.raises(ValueError):
        utils.is_track_duration_allowed(10, 0)


def test_music_player_queue_limit() -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]

    for index in range(config.MUSIC_MAX_QUEUE):
        assert player.add_to_queue(_track(str(index))) == index + 1

    with pytest.raises(ValueError):
        player.add_to_queue(_track("penuh"))


def test_music_autoplay_config_values() -> None:
    assert config.MUSIC_AUTOPLAY_BATCH == 2
    assert config.MUSIC_AUTOPLAY_MIX_LIMIT == 25
    assert config.MUSIC_AUTOPLAY_HISTORY_LIMIT == 200


def test_player_autoplay_defaults_off() -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    assert player.autoplay is False
    assert player.last_played is None
    assert player.played_ids == []


def test_remember_played_trims_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "MUSIC_AUTOPLAY_HISTORY_LIMIT", 3)
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]

    for video_id in ("a", "b", "c", "d"):
        player.remember_played(video_id)
    player.remember_played("")

    assert player.played_ids == ["b", "c", "d"]


def test_disconnect_resets_autoplay_state() -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        player.autoplay = True
        player.last_played = _track("A")
        player.remember_played("abc")

        await player.disconnect()

        assert player.autoplay is False
        assert player.last_played is None
        assert player.played_ids == []

    asyncio.run(run())


def test_insert_request_clears_old_autoplay_tracks() -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    first = Track(title="A")
    autoplay = Track(title="X", source="autoplay")
    player.queue.extend([first, autoplay])

    position = player.insert_request(Track(title="B"))

    assert [track.title for track in player.queue] == ["A", "B"]
    assert position == 2


def test_insert_request_drops_autoplay_when_queue_has_only_autoplay() -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    player.queue.append(Track(title="X", source="autoplay"))

    assert player.insert_request(Track(title="A")) == 1
    assert [track.title for track in player.queue] == ["A"]


def test_visible_queue_excludes_autoplay_tracks() -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    player.queue.extend(
        [
            Track(title="A"),
            Track(title="X", source="autoplay"),
            Track(title="B"),
        ]
    )

    assert [track.title for track in player.visible_queue()] == ["A", "B"]


def test_clear_autoplay_tracks_keeps_user_tracks() -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    player.queue.extend(
        [
            Track(title="A"),
            Track(title="X", source="autoplay"),
            Track(title="B"),
        ]
    )

    assert player.clear_autoplay_tracks() == 1
    assert [track.title for track in player.queue] == ["A", "B"]


def test_insert_request_raises_when_queue_is_full() -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    player.queue.extend(Track(title=f"t{i}") for i in range(config.MUSIC_MAX_QUEUE))

    with pytest.raises(ValueError):
        player.insert_request(Track(title="baru"))


def test_shuffle_queue_reorders_upcoming_tracks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    for title in ("a", "b", "c"):
        player.add_to_queue(_track(title))
    player.current = _track("aktif")

    monkeypatch.setattr("random.shuffle", lambda items: items.reverse())

    assert player.shuffle_queue() == 3
    assert [track.title for track in player.queue] == ["c", "b", "a"]
    assert player.current.title == "aktif"


def test_shuffle_queue_keeps_autoplay_tracks_at_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    player.queue.extend(
        [
            _track("a"),
            _track("b"),
            Track(title="X", source="autoplay"),
        ]
    )

    monkeypatch.setattr("random.shuffle", lambda items: items.reverse())

    assert player.shuffle_queue() == 2
    assert [track.title for track in player.queue] == ["b", "a", "X"]


def test_shuffle_queue_needs_two_tracks() -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]

    assert player.shuffle_queue() == 0
    assert player.queue == []

    player.add_to_queue(_track("satu"))
    assert player.shuffle_queue() == 0
    assert [track.title for track in player.queue] == ["satu"]


def test_music_player_disconnect_clears_state() -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    player.add_to_queue(_track())
    player.current = _track("aktif")
    player.is_playing = True
    token = player.playback_token

    asyncio.run(player.disconnect())

    assert player.queue == []
    assert player.current is None
    assert player.is_playing is False
    assert player.playback_token != token


def _fake_cog(
    monkeypatch: pytest.MonkeyPatch,
    *,
    youtube: Track | None = None,
    soundcloud: Track | None = None,
    spotify: utils.SpotifyTrackMetadata | None = None,
) -> tuple[Music, dict[str, list[str]]]:
    cog = Music.__new__(Music)
    calls: dict[str, list[str]] = {
        "youtube": [],
        "soundcloud": [],
        "spotify": [],
    }

    async def fake_youtube(query: str) -> Track | None:
        calls["youtube"].append(query)
        return youtube

    async def fake_soundcloud(query: str) -> Track | None:
        calls["soundcloud"].append(query)
        return soundcloud

    async def fake_spotify(track_id: str) -> utils.SpotifyTrackMetadata | None:
        calls["spotify"].append(track_id)
        return spotify

    monkeypatch.setattr(cog, "extract_youtube", fake_youtube)
    monkeypatch.setattr(cog, "extract_soundcloud", fake_soundcloud)
    monkeypatch.setattr(cog, "fetch_spotify_metadata", fake_spotify)
    return cog, calls


def test_resolve_track_prefers_youtube(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = _track()
    cog, calls = _fake_cog(monkeypatch, youtube=expected)

    result = asyncio.run(
        cog.resolve_track(utils.classify_music_query("Semua Tentang Kita"))
    )

    assert result is expected
    assert calls["youtube"] == ["Semua Tentang Kita"]
    assert calls["soundcloud"] == []
    assert calls["spotify"] == []


def test_resolve_track_falls_back_to_soundcloud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = _track("SoundCloud")
    cog, calls = _fake_cog(monkeypatch, soundcloud=expected)

    result = asyncio.run(cog.resolve_track(utils.classify_music_query("Lagu")))

    assert result is expected
    assert calls["soundcloud"] == ["Lagu"]
    assert calls["spotify"] == []


def test_resolve_track_uses_spotify_metadata_for_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = _track("Yellow")
    metadata = utils.SpotifyTrackMetadata(title="Yellow", artist="Coldplay")
    cog, calls = _fake_cog(
        monkeypatch,
        soundcloud=expected,
        spotify=metadata,
    )

    query = utils.classify_music_query(
        "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"
    )
    result = asyncio.run(cog.resolve_track(query))

    assert result is expected
    assert calls["spotify"] == ["4uLU6hMCjMI75M1A2tKUQC"]
    assert calls["youtube"] == ["Yellow Coldplay"]
    assert calls["soundcloud"] == ["Yellow Coldplay"]


def test_resolve_track_spotify_without_metadata_tries_raw_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = _track("raw")
    cog, calls = _fake_cog(monkeypatch, soundcloud=expected)

    query = utils.classify_music_query(
        "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"
    )
    result = asyncio.run(cog.resolve_track(query))

    assert result is expected
    assert calls["youtube"] == [query.value]
    assert calls["soundcloud"] == [query.value]


def test_resolve_track_spotify_retries_raw_query_after_metadata_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    metadata = utils.SpotifyTrackMetadata(title="Yellow", artist="Coldplay")
    cog, calls = _fake_cog(monkeypatch, spotify=metadata)

    query = utils.classify_music_query(
        "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"
    )
    result = asyncio.run(cog.resolve_track(query))

    assert result is None
    assert calls["soundcloud"] == ["Yellow Coldplay", query.value]


def test_track_requester_defaults_to_unknown() -> None:
    assert Track(title="Lagu").requester_id == 0


def test_track_display_url_prefers_webpage_url() -> None:
    track = Track(
        title="Lagu",
        url="https://rr7---sn-x.googlevideo.com/videoplayback?itag=251",
        webpage_url="https://www.youtube.com/watch?v=abc123",
        duration_seconds=180,
    )

    assert track.display_url == "https://www.youtube.com/watch?v=abc123"


def test_track_display_url_falls_back_to_stream_url() -> None:
    track = Track(
        title="Lagu",
        url="https://example.com/stream",
        duration_seconds=180,
    )

    assert track.display_url == "https://example.com/stream"


def test_track_from_entry_keeps_stream_url_for_playback() -> None:
    entry = {
        "url": "https://rr7---sn-x.googlevideo.com/videoplayback?itag=251",
        "webpage_url": "https://www.youtube.com/watch?v=abc123",
        "title": "Lagu",
        "duration": 180,
        "uploader": "Channel",
        "thumbnail": "https://i.ytimg.com/vi/abc123/hq.jpg",
    }

    track = track_from_entry(entry, "YouTube")

    assert track is not None
    assert track.url == entry["url"]
    assert track.display_url == "https://www.youtube.com/watch?v=abc123"
    assert track.title == "Lagu"
    assert track.duration_seconds == 180


def test_track_from_entry_without_webpage_url_uses_stream_url() -> None:
    entry = {
        "url": "https://example.com/stream",
        "title": "Lagu",
        "duration": 180,
    }

    track = track_from_entry(entry, "SoundCloud")

    assert track is not None
    assert track.display_url == "https://example.com/stream"


def test_track_from_entry_rejects_missing_stream_url() -> None:
    assert track_from_entry({"title": "Lagu"}, "YouTube") is None
    assert track_from_entry({"url": ""}, "YouTube") is None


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
        "thumbnails": [
            {"url": "https://img.example/kecil.jpg"},
            {"url": "https://img.example/besar.jpg"},
        ],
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


def _mix_entry(
    video_id: str,
    *,
    title: str = "Lagu",
    duration: int = 200,
    live_status: str | None = None,
) -> dict:
    entry = {
        "id": video_id,
        "title": title,
        "duration": duration,
        "uploader": "Channel",
        "url": f"https://www.youtube.com/watch?v={video_id}",
    }
    if live_status:
        entry["live_status"] = live_status
    return entry


def test_autoplay_candidates_filters_and_marks_source() -> None:
    entries = [
        _mix_entry("seed0000001"),
        _mix_entry("played00001"),
        _mix_entry("ok000000001"),
        _mix_entry("ok000000001", title="Duplikat"),
        _mix_entry("live0000001", live_status="is_live"),
        _mix_entry("long0000001", duration=1000),
        {"title": "tanpa id"},
        "bukan dict",
    ]

    result = autoplay_candidates(
        entries,
        seed_id="seed0000001",
        played_ids={"played00001"},
        limit=5,
        max_seconds=900,
    )

    assert [track.webpage_url for track in result] == [
        "https://www.youtube.com/watch?v=ok000000001"
    ]
    assert result[0].source == "autoplay"


def test_autoplay_candidates_respects_limit_and_unknown_duration() -> None:
    entries = [_mix_entry(f"ok{i:09d}", duration=0) for i in range(5)]

    result = autoplay_candidates(
        entries, seed_id="", played_ids=set(), limit=2, max_seconds=900
    )

    assert len(result) == 2


def test_autoplay_candidates_handles_non_list_payload() -> None:
    assert autoplay_candidates(None, "", set(), 2, 900) == []
    assert autoplay_candidates([], "", set(), 0, 900) == []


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


def test_ffmpeg_before_options_includes_user_agent() -> None:
    with_headers = Track(
        title="Lagu",
        url="https://example.com/stream",
        duration_seconds=180,
        http_headers={"User-Agent": "Mozilla/5.0 Test"},
    )
    options = Music.ffmpeg_before_options(with_headers)
    assert "-reconnect_streamed 1" in options
    assert "-user_agent 'Mozilla/5.0 Test'" in options

    without_headers = Track(
        title="Lagu",
        url="https://example.com/stream",
        duration_seconds=180,
    )
    assert "-user_agent" not in Music.ffmpeg_before_options(without_headers)


def test_music_config_values() -> None:
    assert config.MUSIC_MAX_QUEUE == 100
    assert config.MUSIC_MAX_TRACK_SECONDS == 900
    assert config.MUSIC_IDLE_DISCONNECT_SECONDS == 300
    assert config.MUSIC_DEFAULT_VOLUME == 100
    assert config.MUSIC_PREFETCH_COUNT == 3
    assert config.MUSIC_PLAYLIST_LIST_TIMEOUT_SECONDS == 20
    assert "{track_id}" in config.SPOTIFY_TRACK_API_URL
    assert "{track_id}" in config.SPOTIFY_TRACK_PAGE_URL


def test_spotify_credentials_requires_both_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
    monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    assert Music.spotify_credentials() is None

    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "client-id")
    assert Music.spotify_credentials() is None

    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "client-secret")
    assert Music.spotify_credentials() == ("client-id", "client-secret")


# --- Voice: pemilihan koneksi dan sinkronisasi state -----------------------


class _FakePermissions:
    def __init__(self, speak: bool = True) -> None:
        self.speak = speak


class _FakeConnectionState:
    def __init__(self, name: str = "connected") -> None:
        self.name = name


class _FakeConnection:
    def __init__(self, state: str = "connected") -> None:
        self.state = _FakeConnectionState(state)


class FakeVoiceClient:
    """Voice client palsu untuk menguji logika koneksi tanpa Discord."""

    def __init__(
        self,
        channel: "FakeVoiceChannel",
        *,
        connected: bool = True,
        state: str = "connected",
    ) -> None:
        self.channel = channel
        self.connected = connected
        self.moves: list[FakeVoiceChannel] = []
        self.stop_calls = 0
        self.disconnect_forces: list[bool] = []
        self.playing = False
        self.paused = False
        self.play_calls = 0
        self.after = None
        self.sources: list[object] = []
        self.wait_result = True
        self._connection = _FakeConnection(state)

    def is_connected(self) -> bool:
        return self.connected

    def is_playing(self) -> bool:
        return self.playing

    def is_paused(self) -> bool:
        return self.paused

    def wait_until_connected(self, timeout: float | None = None) -> bool:
        if self.wait_result:
            self.connected = True
            self._connection.state.name = "connected"
        else:
            self.connected = False
            self._connection.state.name = "disconnected"
        return self.wait_result

    async def move_to(self, channel: "FakeVoiceChannel", *, timeout=None) -> None:
        self.moves.append(channel)
        self.channel = channel
        self.connected = True
        self._connection.state.name = "connected"

    async def disconnect(self, *, force: bool = False) -> None:
        self.disconnect_forces.append(force)
        self.connected = False
        self.playing = False
        self.paused = False
        self._connection.state.name = "disconnected"
        if self.channel.guild.voice_client is self:
            self.channel.guild.voice_client = None

    def stop(self) -> None:
        self.stop_calls += 1
        self.playing = False

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def play(self, source, *, after=None) -> None:
        self.play_calls += 1
        self.playing = True
        self.after = after
        self.sources.append(source)


class FakeVoiceChannel:
    def __init__(
        self,
        channel_id: int,
        guild: "FakeGuild",
        name: str = "General",
        *,
        speak: bool = True,
    ) -> None:
        self.id = channel_id
        self.guild = guild
        self.name = name
        self.speak = speak
        self.connect_calls = 0
        self.connect_delay = 0.0
        self.connect_error: Exception | None = None
        self.members: list[SimpleNamespace] = []

    def permissions_for(self, member) -> _FakePermissions:
        return _FakePermissions(self.speak)

    async def connect(self, *, timeout: float = 30.0) -> "FakeVoiceClient":
        self.connect_calls += 1
        if self.connect_error is not None:
            voice = FakeVoiceClient(
                self,
                connected=True,
                state="connected",
            )
            self.guild.voice_client = voice
            raise self.connect_error
        voice = FakeVoiceClient(
            self,
            connected=False,
            state="got_both_voice_updates",
        )
        self.guild.voice_client = voice
        if self.connect_delay:
            await asyncio.sleep(self.connect_delay)
        voice.connected = True
        voice._connection.state.name = "connected"
        return voice


class FakeGuild:
    def __init__(self, guild_id: int = 1, owner_id: int = 0) -> None:
        self.id = guild_id
        self.owner_id = owner_id
        self.me = SimpleNamespace()
        self.voice_client: FakeVoiceClient | None = None


class FakeMessage:
    def __init__(self, content=None, embed=None, view=None) -> None:
        self.content = content
        self.embed = embed
        self.view = view
        self.edits: list[tuple[object, object, object]] = []

    async def edit(self, *, content=None, embed=None, view=None) -> "FakeMessage":
        self.content = content
        self.embed = embed
        self.view = view
        self.edits.append((content, embed, view))
        return self


class FakeTextChannel:
    def __init__(self) -> None:
        self.messages: list[object] = []

    async def send(self, content=None, *, embed=None, view=None) -> FakeMessage:
        self.messages.append(content if content is not None else embed)
        return FakeMessage(content, embed, view)


class FakeContext:
    def __init__(
        self,
        guild: FakeGuild,
        voice_channel: FakeVoiceChannel | None,
        *,
        author_id: int = 100,
        administrator: bool = False,
    ) -> None:
        self.guild = guild
        self.channel = FakeTextChannel()
        self.author = SimpleNamespace(
            id=author_id,
            bot=False,
            guild_permissions=SimpleNamespace(administrator=administrator),
            voice=(
                SimpleNamespace(channel=voice_channel)
                if voice_channel is not None
                else None
            ),
        )

    async def send(self, content=None, *, embed=None, view=None) -> FakeMessage:
        return await self.channel.send(content, embed=embed, view=view)

    async def defer(self) -> None:
        pass


def _member(member_id: int, *, bot: bool = False) -> SimpleNamespace:
    return SimpleNamespace(id=member_id, bot=bot)


async def _wait_for(predicate, timeout: float = 1.0) -> None:
    """Tunggu sampai `predicate` True atau gagal karena timeout."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() >= deadline:
            raise AssertionError("Kondisi test tidak terpenuhi sebelum timeout")
        await asyncio.sleep(0.005)


def _voice_setup(
    guild_id: int = 1,
) -> tuple[FakeGuild, FakeVoiceChannel, FakeContext, Music, MusicPlayer]:
    guild = FakeGuild(guild_id)
    channel = FakeVoiceChannel(10, guild)
    ctx = FakeContext(guild, channel)
    cog = Music(client=None)  # type: ignore[arg-type]
    player = MusicPlayer(guild_id=guild_id, cog=cog)
    return guild, channel, ctx, cog, player


class FakeInteractionResponse:
    def __init__(self) -> None:
        self.edits: list[tuple[object, object]] = []
        self.messages: list[tuple[str, bool]] = []

    async def edit_message(self, *, embed=None, view=None) -> None:
        self.edits.append((embed, view))

    async def send_message(self, content: str, *, ephemeral: bool = False) -> None:
        self.messages.append((content, ephemeral))


class FakeInteraction:
    def __init__(self, user) -> None:
        self.user = user
        self.response = FakeInteractionResponse()


def _skip_vote_setup(requester_id, member_ids):
    guild, channel, ctx, cog, player = _voice_setup()
    channel.members = [_member(member_id) for member_id in member_ids]
    voice = FakeVoiceClient(channel)
    voice.playing = True
    player.voice_client = voice
    track = _track("A")
    track.requester_id = requester_id
    player.current = track
    cog.players[guild.id] = player
    return guild, channel, ctx, cog, player, track


def _lifecycle_setup():
    """Setup untuk test dengan on_voice_state_update (client punya user.id=99)."""
    guild = FakeGuild()
    channel = FakeVoiceChannel(10, guild)
    ctx = FakeContext(guild, channel)
    cog = Music(client=SimpleNamespace(user=SimpleNamespace(id=99)))
    player = MusicPlayer(guild_id=guild.id, cog=cog)
    text = FakeTextChannel()
    player.last_text_channel = text
    cog.players[guild.id] = player
    return guild, channel, ctx, cog, player, text


def test_ensure_voice_connects_when_guild_has_no_voice_client() -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()

        result = await cog.ensure_voice(ctx, player)

        assert result is channel
        assert channel.connect_calls == 1
        assert guild.voice_client is not None
        assert player.voice_client is guild.voice_client

    asyncio.run(run())


def test_ensure_voice_adopts_existing_connected_client() -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        existing = FakeVoiceClient(channel)
        guild.voice_client = existing

        result = await cog.ensure_voice(ctx, player)

        assert result is channel
        assert channel.connect_calls == 0
        assert player.voice_client is existing

    asyncio.run(run())


def test_ensure_voice_moves_when_connected_elsewhere() -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        other = FakeVoiceChannel(11, guild, name="Lain")
        existing = FakeVoiceClient(other)
        guild.voice_client = existing

        result = await cog.ensure_voice(ctx, player)

        assert result is channel
        assert existing.moves == [channel]
        assert channel.connect_calls == 0
        assert player.voice_client is existing

    asyncio.run(run())


def test_ensure_voice_waits_for_in_progress_connection() -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        connecting = FakeVoiceClient(
            channel,
            connected=False,
            state="got_both_voice_updates",
        )
        guild.voice_client = connecting

        result = await cog.ensure_voice(ctx, player)

        assert result is channel
        assert channel.connect_calls == 0
        assert player.voice_client is connecting
        assert connecting.connected is True

    asyncio.run(run())


def test_ensure_voice_replaces_dead_voice_client() -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        dead = FakeVoiceClient(channel, connected=False, state="disconnected")
        dead.wait_result = False
        guild.voice_client = dead

        result = await cog.ensure_voice(ctx, player)

        assert result is channel
        assert dead.disconnect_forces == [True]
        assert channel.connect_calls == 1
        assert player.voice_client is not dead
        assert player.voice_client is not None
        assert player.voice_client.is_connected()

    asyncio.run(run())


def test_ensure_voice_adopts_client_when_connect_raises_already_connected() -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        channel.connect_error = discord.ClientException(
            "Already connected to a voice channel."
        )

        result = await cog.ensure_voice(ctx, player)

        assert result is channel
        assert channel.connect_calls == 1
        assert player.voice_client is guild.voice_client
        assert player.voice_client is not None
        assert player.voice_client.is_connected()
        assert ctx.channel.messages == []

    asyncio.run(run())


def test_ensure_voice_serializes_concurrent_connects() -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        channel.connect_delay = 0.05

        results = await asyncio.gather(
            cog.ensure_voice(ctx, player),
            cog.ensure_voice(ctx, player),
        )

        assert results == [channel, channel]
        assert channel.connect_calls == 1
        assert player.voice_client is guild.voice_client

    asyncio.run(run())


def test_refresh_state_clears_stale_playing_state() -> None:
    guild = FakeGuild()
    channel = FakeVoiceChannel(10, guild)
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    player.voice_client = FakeVoiceClient(channel, connected=False)
    player.current = _track("aktif")
    player.is_playing = True

    player.refresh_state()

    assert player.voice_client is None
    assert player.current is None
    assert player.is_playing is False
    assert player.is_paused is False


def test_refresh_state_syncs_paused_from_voice_client() -> None:
    guild = FakeGuild()
    channel = FakeVoiceChannel(10, guild)
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    voice = FakeVoiceClient(channel)
    voice.paused = True
    player.voice_client = voice

    player.refresh_state()

    assert player.is_playing is True
    assert player.is_paused is True


def test_handle_disconnect_requeues_current_track_and_preserves_queue() -> None:
    guild = FakeGuild()
    channel = FakeVoiceChannel(10, guild)
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    player.voice_client = FakeVoiceClient(channel)
    active = _track("aktif")
    upcoming = _track("berikutnya")
    player.current = active
    player.queue.append(upcoming)
    player.is_playing = True

    interrupted = player.handle_disconnect()

    assert interrupted is active
    assert player.voice_client is None
    assert player.current is None
    assert player.is_playing is False
    assert player.queue == [active, upcoming]


def _listener_member(guild: FakeGuild, bot_id: int = 99) -> SimpleNamespace:
    return SimpleNamespace(id=bot_id, guild=guild)


def test_voice_state_update_cleans_state_and_notifies_on_external_disconnect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild = FakeGuild()
        channel = FakeVoiceChannel(10, guild)
        bot = Music(client=SimpleNamespace(user=SimpleNamespace(id=99)))
        player = MusicPlayer(guild_id=guild.id, cog=bot)
        text = FakeTextChannel()
        player.last_text_channel = text
        player.voice_client = FakeVoiceClient(channel)
        player.current = _track("aktif")
        player.queue.append(_track("berikutnya"))
        bot.players[guild.id] = player
        recovered: list[tuple[MusicPlayer, FakeGuild, FakeVoiceChannel]] = []

        async def fake_recover(p, g, c) -> None:
            recovered.append((p, g, c))

        monkeypatch.setattr(bot, "_recover_voice", fake_recover)

        await bot.on_voice_state_update(
            _listener_member(guild),
            SimpleNamespace(channel=channel),
            SimpleNamespace(channel=None),
        )
        await asyncio.sleep(0)

        assert player.voice_client is None
        assert player.current is None
        assert player.queue[0].title == "aktif"
        assert recovered == [(player, guild, channel)]
        assert any("terputus" in str(message) for message in text.messages)

    asyncio.run(run())


def test_voice_state_drop_without_queue_disables_autoplay() -> None:
    async def run() -> None:
        guild = FakeGuild()
        channel = FakeVoiceChannel(10, guild)
        bot = Music(client=SimpleNamespace(user=SimpleNamespace(id=99)))
        player = MusicPlayer(guild_id=guild.id, cog=bot)
        text = FakeTextChannel()
        player.last_text_channel = text
        player.voice_client = FakeVoiceClient(channel)
        player.autoplay = True
        player.last_played = _track("A")
        player.remember_played("abc")
        bot.players[guild.id] = player

        await bot.on_voice_state_update(
            _listener_member(guild),
            SimpleNamespace(channel=channel),
            SimpleNamespace(channel=None),
        )

        assert player.autoplay is False
        assert player.last_played is None
        assert player.played_ids == []

    asyncio.run(run())


def test_voice_state_update_skips_recovery_after_manual_leave(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild = FakeGuild()
        channel = FakeVoiceChannel(10, guild)
        bot = Music(client=SimpleNamespace(user=SimpleNamespace(id=99)))
        player = MusicPlayer(guild_id=guild.id, cog=bot)
        text = FakeTextChannel()
        player.last_text_channel = text
        player.voice_client = FakeVoiceClient(channel)
        player.manual_disconnect = True
        bot.players[guild.id] = player
        recovered: list[object] = []

        async def fake_recover(*args) -> None:
            recovered.append(args)

        monkeypatch.setattr(bot, "_recover_voice", fake_recover)

        await bot.on_voice_state_update(
            _listener_member(guild),
            SimpleNamespace(channel=channel),
            SimpleNamespace(channel=None),
        )
        await asyncio.sleep(0)

        assert player.manual_disconnect is False
        assert player.voice_client is None
        assert recovered == []
        assert text.messages == []

    asyncio.run(run())


def test_voice_state_update_ignores_other_members_and_moves() -> None:
    async def run() -> None:
        guild = FakeGuild()
        channel = FakeVoiceChannel(10, guild)
        bot = Music(client=SimpleNamespace(user=SimpleNamespace(id=99)))
        player = MusicPlayer(guild_id=guild.id, cog=bot)
        voice = FakeVoiceClient(channel)
        player.voice_client = voice
        bot.players[guild.id] = player

        await bot.on_voice_state_update(
            _listener_member(guild, bot_id=1),
            SimpleNamespace(channel=channel),
            SimpleNamespace(channel=None),
        )
        await bot.on_voice_state_update(
            _listener_member(guild),
            SimpleNamespace(channel=channel),
            SimpleNamespace(channel=FakeVoiceChannel(11, guild)),
        )

        assert player.voice_client is voice

    asyncio.run(run())


def test_recover_voice_reconnects_after_grace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild = FakeGuild()
        channel = FakeVoiceChannel(10, guild)
        bot = Music(client=SimpleNamespace(user=SimpleNamespace(id=99)))
        player = MusicPlayer(guild_id=guild.id, cog=bot)
        text = FakeTextChannel()
        player.last_text_channel = text
        player.queue.append(_track("lagu"))
        monkeypatch.setattr(config, "MUSIC_VOICE_RECOVERY_GRACE_SECONDS", 0.0)
        monkeypatch.setattr(config, "MUSIC_VOICE_RECONNECT_BACKOFF_SECONDS", 0.0)
        played: list[FakeTextChannel] = []

        async def fake_play_next(p, target) -> None:
            played.append(target)

        monkeypatch.setattr(bot, "play_next", fake_play_next)

        await bot._recover_voice(player, guild, channel)

        assert guild.voice_client is not None
        assert player.voice_client is guild.voice_client
        assert played == [text]
        assert any("tersambung kembali" in str(m) for m in text.messages)

    asyncio.run(run())


def test_recover_voice_reports_failure_after_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild = FakeGuild()
        channel = FakeVoiceChannel(10, guild)
        channel.connect_error = discord.ClientException("gagal")
        bot = Music(client=SimpleNamespace(user=SimpleNamespace(id=99)))
        player = MusicPlayer(guild_id=guild.id, cog=bot)
        text = FakeTextChannel()
        player.last_text_channel = text
        player.queue.append(_track("lagu"))
        monkeypatch.setattr(config, "MUSIC_VOICE_RECOVERY_GRACE_SECONDS", 0.0)
        monkeypatch.setattr(config, "MUSIC_VOICE_RECONNECT_BACKOFF_SECONDS", 0.0)
        monkeypatch.setattr(config, "MUSIC_VOICE_RECONNECT_ATTEMPTS", 1)
        player.autoplay = True
        player.last_played = _track("seed")
        player.remember_played("abc")

        await bot._recover_voice(player, guild, channel)

        assert channel.connect_calls >= 1
        assert len(text.messages) >= 1
        assert any("Gagal memulihkan" in str(m) for m in text.messages)
        assert player.autoplay is False
        assert player.last_played is None
        assert player.played_ids == []

    asyncio.run(run())


def test_find_autoplay_seed_prefers_youtube_url() -> None:
    async def run() -> None:
        cog = Music.__new__(Music)
        track = Track(
            title="A",
            webpage_url="https://www.youtube.com/watch?v=hhn-nGSuenM",
        )

        assert await cog.find_autoplay_seed(track) == "hhn-nGSuenM"

    asyncio.run(run())


def test_find_autoplay_seed_searches_title_for_non_youtube_track(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog = Music.__new__(Music)
        captured: dict[str, object] = {}

        def fake_extract(self_ydl, url, download=False):
            captured["url"] = url
            captured["opts"] = self_ydl.params
            return {"entries": [{"id": "found000001"}]}

        monkeypatch.setattr("cogs.music.YoutubeDL.extract_info", fake_extract)
        track = Track(
            title="Kenangan Terindah",
            uploader="SamSonS",
            webpage_url="https://soundcloud.com/samsons/kenangan-terindah",
        )

        assert await cog.find_autoplay_seed(track) == "found000001"
        assert str(captured["url"]).startswith("ytsearch1:")

    asyncio.run(run())


def test_fetch_autoplay_mix_requests_radio_playlist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog = Music.__new__(Music)
        captured: dict[str, object] = {}

        def fake_extract(self_ydl, url, download=False):
            captured["url"] = url
            captured["opts"] = self_ydl.params
            return {"entries": [{"id": "a"}, {"id": "b"}]}

        monkeypatch.setattr("cogs.music.YoutubeDL.extract_info", fake_extract)

        entries = await cog.fetch_autoplay_mix("seed0000001")

        assert entries == [{"id": "a"}, {"id": "b"}]
        assert captured["url"] == (
            "https://www.youtube.com/watch?v=seed0000001&list=RDseed0000001"
        )
        assert captured["opts"]["playlistend"] == config.MUSIC_AUTOPLAY_MIX_LIMIT
        assert captured["opts"]["extract_flat"] == "in_playlist"

    asyncio.run(run())


def test_fetch_autoplay_mix_returns_empty_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog = Music.__new__(Music)

        def failing(error):
            def fake_extract(self_ydl, url, download=False):
                raise error

            return fake_extract

        for error in (DownloadError("gagal"), asyncio.TimeoutError()):
            monkeypatch.setattr("cogs.music.YoutubeDL.extract_info", failing(error))
            assert await cog.fetch_autoplay_mix("seed0000001") == []

    asyncio.run(run())


def test_js_runtime_options_prefer_deno_and_include_node(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "shutil.which",
        lambda name: "/usr/local/bin/node" if name == "node" else None,
    )

    options = Music.ydl_js_runtimes()

    assert "deno" in options
    assert options["node"] == {"path": "/usr/local/bin/node"}


def test_js_runtime_options_without_node(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: None)

    assert Music.ydl_js_runtimes() == {"deno": {}}


def test_new_voice_config_values() -> None:
    assert config.MUSIC_VOICE_CONNECT_TIMEOUT_SECONDS >= 30
    assert config.MUSIC_VOICE_RECONNECT_ATTEMPTS >= 1
    assert config.MUSIC_VOICE_RECONNECT_BACKOFF_SECONDS >= 0
    assert config.MUSIC_VOICE_RECOVERY_GRACE_SECONDS >= 0
    assert config.MUSIC_EMPTY_CHANNEL_DISCONNECT_SECONDS == 180


# --- Leave: hanya untuk pengguna di voice channel yang sama -----------------


def _leave_setup() -> tuple[FakeGuild, FakeVoiceChannel, Music, MusicPlayer]:
    guild = FakeGuild()
    channel = FakeVoiceChannel(10, guild)
    cog = Music(client=SimpleNamespace(user=SimpleNamespace(id=99)))  # type: ignore[arg-type]
    player = MusicPlayer(guild_id=guild.id, cog=cog)
    voice = FakeVoiceClient(channel)
    guild.voice_client = voice
    player.voice_client = voice
    cog.players[guild.id] = player
    return guild, channel, cog, player


def test_autoplay_command_toggles_and_reports_status() -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        ctx = FakeContext(guild, channel)

        await cog.autoplay.callback(cog, ctx)
        assert player.autoplay is True
        assert "aktif" in str(ctx.channel.messages[-1])

        await cog.autoplay.callback(cog, ctx, "off")
        assert player.autoplay is False

        await cog.autoplay.callback(cog, ctx, "status")
        assert "nonaktif" in str(ctx.channel.messages[-1])

    asyncio.run(run())


def test_autoplay_command_requires_bot_in_voice() -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        player.voice_client = None
        guild.voice_client = None
        ctx = FakeContext(guild, channel)

        await cog.autoplay.callback(cog, ctx, "on")

        assert player.autoplay is False
        assert any("voice channel" in str(m) for m in ctx.channel.messages)

    asyncio.run(run())


def test_autoplay_command_requires_same_voice_channel() -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        other = FakeVoiceChannel(11, guild, name="Lain")
        ctx = FakeContext(guild, other)

        await cog.autoplay.callback(cog, ctx, "on")

        assert player.autoplay is False
        assert any("sama" in str(m) for m in ctx.channel.messages)

    asyncio.run(run())


def test_autoplay_command_can_turn_off_outside_voice() -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        player.autoplay = True
        ctx = FakeContext(guild, None)

        await cog.autoplay.callback(cog, ctx, "off")

        assert player.autoplay is False

    asyncio.run(run())


def test_autoplay_command_rejects_unknown_action() -> None:
    async def run() -> None:
        guild, channel, cog, _ = _leave_setup()
        ctx = FakeContext(guild, channel)

        await cog.autoplay.callback(cog, ctx, "nyala")

        assert any("Gunakan" in str(m) for m in ctx.channel.messages)

    asyncio.run(run())


def test_leave_rejects_user_not_in_voice_channel() -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        ctx = FakeContext(guild, None)

        await cog.leave.callback(cog, ctx)

        assert player.voice_client is not None
        assert guild.voice_client is not None
        assert any("voice" in str(m) for m in ctx.channel.messages)

    asyncio.run(run())


def test_leave_rejects_user_in_different_voice_channel() -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        other = FakeVoiceChannel(11, guild, name="Lain")
        ctx = FakeContext(guild, other)

        await cog.leave.callback(cog, ctx)

        assert player.voice_client is not None
        assert any("sama" in str(m) for m in ctx.channel.messages)

    asyncio.run(run())


def test_leave_disconnects_when_user_in_same_voice_channel() -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        ctx = FakeContext(guild, channel)

        await cog.leave.callback(cog, ctx)

        assert player.voice_client is None
        assert guild.voice_client is None
        assert any("keluar" in str(m) for m in ctx.channel.messages)

    asyncio.run(run())


# --- Disconnect otomatis saat voice channel hanya berisi bot ----------------


def test_voice_state_update_schedules_empty_disconnect_after_last_human_leaves() -> (
    None
):
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        channel.members = []

        await cog.on_voice_state_update(
            _listener_member(guild, bot_id=1),
            SimpleNamespace(channel=channel),
            SimpleNamespace(channel=None),
        )

        assert player.empty_task is not None

    asyncio.run(run())


def test_voice_state_update_cancels_empty_disconnect_when_human_joins() -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        player.schedule_empty_disconnect(channel.id)
        assert player.empty_task is not None

        await cog.on_voice_state_update(
            _listener_member(guild, bot_id=1),
            SimpleNamespace(channel=None),
            SimpleNamespace(channel=channel),
        )

        assert player.empty_task is None

    asyncio.run(run())


def test_voice_state_update_bot_leaving_does_not_cancel_empty_timer() -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        player.schedule_empty_disconnect(channel.id)
        member = SimpleNamespace(id=2, guild=guild, bot=True)

        await cog.on_voice_state_update(
            member,
            SimpleNamespace(channel=None),
            SimpleNamespace(channel=channel),
        )

        assert player.empty_task is not None

    asyncio.run(run())


def test_empty_disconnect_countdown_disconnects_when_channel_has_no_humans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        channel.members = [SimpleNamespace(bot=True)]
        monkeypatch.setattr(config, "MUSIC_EMPTY_CHANNEL_DISCONNECT_SECONDS", 0.0)

        await player._empty_disconnect_countdown(channel.id)

        assert player.voice_client is None
        assert guild.voice_client is None

    asyncio.run(run())


def test_empty_disconnect_countdown_keeps_bot_when_human_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        channel.members = [SimpleNamespace(bot=False)]
        monkeypatch.setattr(config, "MUSIC_EMPTY_CHANNEL_DISCONNECT_SECONDS", 0.0)

        await player._empty_disconnect_countdown(channel.id)

        assert player.voice_client is not None
        assert guild.voice_client is not None

    asyncio.run(run())


# --- Idle disconnect setelah antrean habis / tidak ada lagu -----------------


def test_idle_disconnect_countdown_disconnects_after_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        player.is_playing = False
        player.last_text_channel = FakeTextChannel()
        monkeypatch.setattr(config, "MUSIC_IDLE_DISCONNECT_SECONDS", 0.0)

        player.schedule_idle_disconnect()
        assert player.idle_task is not None
        await player.idle_task

        assert player.voice_client is None
        assert guild.voice_client is None
        assert player.last_text_channel.messages == [
            "\u23f0 Bot keluar dari voice channel karena tidak ada aktivitas."
        ]

    asyncio.run(run())


def test_play_next_with_empty_queue_schedules_idle_disconnect() -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        player.is_playing = False

        await cog.play_next(player, FakeTextChannel())

        assert player.idle_task is not None

    asyncio.run(run())


def test_finished_track_with_empty_queue_schedules_idle_disconnect() -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        player.is_playing = True
        player.playback_token = 3

        await cog._on_track_finished(player, 3, FakeTextChannel())

        assert player.is_playing is False
        assert player.idle_task is not None

    asyncio.run(run())


def test_join_schedules_idle_disconnect() -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        cog.players.pop(guild.id, None)
        player.voice_client = None
        guild.voice_client = None
        ctx = FakeContext(guild, channel)

        await cog.join.callback(cog, ctx)

        player = cog.players[guild.id]
        assert player.voice_client is not None
        assert player.idle_task is not None

    asyncio.run(run())


def test_play_that_fails_to_resolve_schedules_idle_disconnect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        player.voice_client = None
        guild.voice_client = None
        ctx = FakeContext(guild, channel)

        async def no_track(query):
            return None

        monkeypatch.setattr(cog, "resolve_track", no_track)

        await cog.play.callback(cog, ctx, query="lagu tidak ada")

        player = cog.players[guild.id]
        assert player.voice_client is not None
        assert player.idle_task is not None

    asyncio.run(run())


# --- Resolve lazy dan prefetch ---------------------------------------------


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
        assert pending.uploader == "YouTube"

    asyncio.run(run())


def test_resolve_pending_dedupes_concurrent_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog = Music(client=None)  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        pending = Track(
            title="Lagu",
            query=utils.MusicQuery(kind="search", value="x"),
        )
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
        assert player.resolve_tasks == {}

    asyncio.run(run())


def test_resolve_pending_marks_failure_and_does_not_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog = Music(client=None)  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        pending = Track(
            title="Lagu",
            query=utils.MusicQuery(kind="search", value="x"),
        )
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


def test_resolve_pending_cancelled_task_does_not_mark_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog = Music(client=None)  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        pending = Track(
            title="Lagu",
            query=utils.MusicQuery(kind="search", value="x"),
        )
        started = asyncio.Event()

        async def fake_resolve(query):
            started.set()
            await asyncio.sleep(10)

        monkeypatch.setattr(cog, "resolve_track", fake_resolve)

        task = asyncio.create_task(cog.resolve_pending(player, pending))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert pending.resolve_failed is False

    asyncio.run(run())


def test_prefetch_worker_prepares_limited_upcoming_tracks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        monkeypatch.setattr(config, "MUSIC_PREFETCH_COUNT", 2)
        cog = Music(client=None)  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        pending = [
            Track(
                title=str(index),
                query=utils.MusicQuery(kind="search", value=str(index)),
            )
            for index in range(4)
        ]
        player.queue.extend(pending)

        async def fake_resolve(query):
            return _track(query.value)

        monkeypatch.setattr(cog, "resolve_track", fake_resolve)

        await cog._prefetch_worker(player)

        assert [track.is_resolved for track in pending] == [
            True,
            True,
            False,
            False,
        ]

    asyncio.run(run())


def test_prefetch_worker_skips_failed_track(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        monkeypatch.setattr(config, "MUSIC_PREFETCH_COUNT", 2)
        cog = Music(client=None)  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        failed = Track(title="Gagal", resolve_failed=True)
        pending = Track(
            title="Siap",
            query=utils.MusicQuery(kind="search", value="siap"),
        )
        player.queue.extend([failed, pending])

        async def fake_resolve(query):
            return _track("Hasil")

        monkeypatch.setattr(cog, "resolve_track", fake_resolve)

        await cog._prefetch_worker(player)

        assert pending.is_resolved is True

    asyncio.run(run())


def test_cancel_prefetch_leaves_running_resolve_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog = Music(client=None)  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        pending = Track(
            title="Lagu",
            query=utils.MusicQuery(kind="search", value="x"),
        )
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
    pending = Track(
        title="Lagu",
        query=utils.MusicQuery(kind="search", value="x"),
    )
    player.current = pending
    player.preparing = pending

    interrupted = player.handle_disconnect()

    assert interrupted is None
    assert player.queue == []
    assert player.current is None


# --- Playback lazy, lock, dan kontrol saat menyiapkan ----------------------


def test_play_next_skips_failed_track_and_plays_next() -> None:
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
        assert any("Lewati" in str(message) for message in text.messages)

    asyncio.run(run())


def test_playback_failure_retries_same_track_with_fresh_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, _, _, _ = _voice_setup()
        loop = asyncio.get_running_loop()
        cog = Music(client=SimpleNamespace(loop=loop))  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        voice = FakeVoiceClient(channel)
        player.voice_client = voice
        broken = _track("Rusak")
        broken.url = "https://old.example/stream"
        following = _track("Berikutnya")
        player.queue.extend([broken, following])
        text = FakeTextChannel()

        async def fake_resolve_track(query):
            fresh = _track("Rusak")
            fresh.url = "https://fresh.example/stream"
            return fresh

        monkeypatch.setattr(cog, "resolve_track", fake_resolve_track)

        await cog.play_next(player, text)
        assert voice.play_calls == 1
        assert player.current is broken

        voice.playing = False
        voice.after(discord.FFmpegProcessError("FFmpeg exited with code 8"))
        await _wait_for(lambda: voice.play_calls == 2)

        assert broken.url == "https://fresh.example/stream"
        assert player.current is broken
        assert player.queue == [following]

    asyncio.run(run())


def test_playback_retry_does_not_resend_now_playing_embed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, _, _, _ = _voice_setup()
        loop = asyncio.get_running_loop()
        cog = Music(client=SimpleNamespace(loop=loop))  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        voice = FakeVoiceClient(channel)
        player.voice_client = voice
        broken = _track("Rusak")
        player.queue.append(broken)
        text = FakeTextChannel()

        async def fake_resolve_track(query):
            fresh = _track("Rusak")
            fresh.url = "https://fresh.example/stream"
            return fresh

        monkeypatch.setattr(cog, "resolve_track", fake_resolve_track)

        await cog.play_next(player, text)
        assert len(text.messages) == 1

        voice.playing = False
        voice.after(discord.FFmpegProcessError("FFmpeg exited with code 8"))
        await _wait_for(lambda: voice.play_calls == 2)

        assert len(text.messages) == 1

    asyncio.run(run())


def test_playback_failure_after_retry_skips_with_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, _, _, _ = _voice_setup()
        loop = asyncio.get_running_loop()
        cog = Music(client=SimpleNamespace(loop=loop))  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        voice = FakeVoiceClient(channel)
        player.voice_client = voice
        broken = _track("Rusak")
        following = _track("Berikutnya")
        player.queue.extend([broken, following])
        text = FakeTextChannel()

        async def fake_resolve_track(query):
            fresh = _track("Rusak")
            fresh.url = "https://fresh.example/stream"
            return fresh

        monkeypatch.setattr(cog, "resolve_track", fake_resolve_track)

        await cog.play_next(player, text)
        voice.playing = False
        voice.after(discord.FFmpegProcessError("FFmpeg exited with code 8"))
        await _wait_for(lambda: voice.play_calls == 2)

        voice.playing = False
        voice.after(discord.FFmpegProcessError("FFmpeg exited with code 8"))
        await _wait_for(lambda: player.current is following)

        assert voice.play_calls == 3
        assert any(
            "Rusak" in str(message) and "Lewati" in str(message)
            for message in text.messages
        )

    asyncio.run(run())


def test_playback_stderr_detects_failure_when_error_is_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, _, _, _ = _voice_setup()
        loop = asyncio.get_running_loop()
        cog = Music(client=SimpleNamespace(loop=loop))  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        voice = FakeVoiceClient(channel)
        player.voice_client = voice
        broken = _track("Rusak")
        player.queue.append(broken)
        text = FakeTextChannel()

        async def fake_resolve_track(query):
            fresh = _track("Rusak")
            fresh.url = "https://fresh.example/stream"
            return fresh

        monkeypatch.setattr(cog, "resolve_track", fake_resolve_track)

        await cog.play_next(player, text)
        source = voice.sources[-1].original
        source.stderr.write(
            b"[https @ 0x1] HTTP error 403 Forbidden\n"
            b"Error opening input: Server returned 403 Forbidden\n"
        )

        voice.playing = False
        voice.after(None)
        await _wait_for(lambda: voice.play_calls == 2)

        assert broken.url == "https://fresh.example/stream"

    asyncio.run(run())


def test_playback_normal_finish_moves_to_next_without_retry() -> None:
    async def run() -> None:
        _, channel, _, _, _ = _voice_setup()
        loop = asyncio.get_running_loop()
        cog = Music(client=SimpleNamespace(loop=loop))  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        voice = FakeVoiceClient(channel)
        player.voice_client = voice
        first = _track("Pertama")
        second = _track("Kedua")
        player.queue.extend([first, second])

        await cog.play_next(player, FakeTextChannel())
        voice.playing = False
        voice.after(None)
        await _wait_for(lambda: player.current is second)

        assert voice.play_calls == 2

    asyncio.run(run())


def test_playback_failure_ignored_when_token_changed() -> None:
    async def run() -> None:
        _, channel, _, _, _ = _voice_setup()
        loop = asyncio.get_running_loop()
        cog = Music(client=SimpleNamespace(loop=loop))  # type: ignore[arg-type]
        player = MusicPlayer(guild_id=1, cog=cog)
        voice = FakeVoiceClient(channel)
        player.voice_client = voice
        player.queue.append(_track("Rusak"))

        await cog.play_next(player, FakeTextChannel())
        player.next_playback_token()
        voice.playing = False
        voice.after(discord.FFmpegProcessError("FFmpeg exited with code 8"))
        await asyncio.sleep(0.02)

        assert voice.play_calls == 1

    asyncio.run(run())


def test_play_next_skips_track_over_duration_limit_after_resolve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, _, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        pending = Track(
            title="Panjang",
            duration_seconds=1000,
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
        _, channel, _, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        player.queue.append(_track("Lagu"))
        scheduled = []
        monkeypatch.setattr(cog, "schedule_prefetch", lambda p: scheduled.append(p))

        await cog.play_next(player, FakeTextChannel())

        assert scheduled == [player]

    asyncio.run(run())


def _autoplay_setup(monkeypatch: pytest.MonkeyPatch):
    _, channel, _, cog, player = _voice_setup()
    player.voice_client = FakeVoiceClient(channel)
    player.autoplay = True
    player.last_played = Track(
        title="Seed", webpage_url="https://www.youtube.com/watch?v=seed0000001"
    )
    monkeypatch.setattr(cog, "schedule_prefetch", lambda p: None)
    return cog, player, channel


def test_autoplay_refill_adds_two_tracks_and_continues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog, player, _ = _autoplay_setup(monkeypatch)

        async def fake_seed(track):
            return "seed0000001"

        async def fake_mix(seed_id):
            return [
                _mix_entry("next0000001", title="Rekomendasi 1"),
                _mix_entry("next0000002", title="Rekomendasi 2"),
            ]

        async def fake_resolve(p, track):
            track.url = "https://example.com/stream"
            return track

        monkeypatch.setattr(cog, "find_autoplay_seed", fake_seed)
        monkeypatch.setattr(cog, "fetch_autoplay_mix", fake_mix)
        monkeypatch.setattr(cog, "resolve_pending", fake_resolve)
        text = FakeTextChannel()

        await cog.play_next(player, text)

        assert player.current.title == "Rekomendasi 1"
        assert [track.title for track in player.queue] == ["Rekomendasi 2"]
        assert not any("lagu rekomendasi ditambahkan" in str(m) for m in text.messages)

    asyncio.run(run())


def test_play_next_user_track_clears_queued_autoplay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, _, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        user_track = _track("Diminta")
        player.queue.extend([user_track, Track(title="Lama", source="autoplay")])
        monkeypatch.setattr(cog, "schedule_prefetch", lambda p: None)

        await cog.play_next(player, FakeTextChannel())

        assert player.current is user_track
        assert player.queue == []

    asyncio.run(run())


def test_autoplay_refill_stops_when_nothing_playable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog, player, _ = _autoplay_setup(monkeypatch)

        async def fake_seed(track):
            return "seed0000001"

        async def fake_mix(seed_id):
            return [_mix_entry("seed0000001")]

        async def fake_extract(query):
            return None

        monkeypatch.setattr(cog, "find_autoplay_seed", fake_seed)
        monkeypatch.setattr(cog, "fetch_autoplay_mix", fake_mix)
        monkeypatch.setattr(cog, "extract_youtube", fake_extract)
        text = FakeTextChannel()

        await cog.play_next(player, text)

        assert player.idle_task is not None
        assert player.current is None
        assert any("tidak menemukan rekomendasi" in str(m) for m in text.messages)

    asyncio.run(run())


def test_autoplay_refill_stops_when_seed_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog, player, _ = _autoplay_setup(monkeypatch)

        async def fake_seed(track):
            return ""

        async def fake_mix(seed_id):
            raise AssertionError("mix tidak boleh diambil tanpa seed")

        monkeypatch.setattr(cog, "find_autoplay_seed", fake_seed)
        monkeypatch.setattr(cog, "fetch_autoplay_mix", fake_mix)
        text = FakeTextChannel()

        added = await cog.autoplay_refill(player, text, 0)

        assert added == []
        assert any("tidak menemukan rekomendasi" in str(m) for m in text.messages)

    asyncio.run(run())


def test_autoplay_refill_falls_back_to_title_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog, player, _ = _autoplay_setup(monkeypatch)

        async def fake_seed(track):
            return "seed0000001"

        async def fake_mix(seed_id):
            return []

        async def fake_extract(query):
            return Track(
                title="Hasil Pencarian",
                url="https://example.com/stream",
                webpage_url="https://www.youtube.com/watch?v=fallback001",
            )

        monkeypatch.setattr(cog, "find_autoplay_seed", fake_seed)
        monkeypatch.setattr(cog, "fetch_autoplay_mix", fake_mix)
        monkeypatch.setattr(cog, "extract_youtube", fake_extract)

        added = await cog.autoplay_refill(player, FakeTextChannel(), 0)

        assert [track.title for track in added] == ["Hasil Pencarian"]
        assert added[0].source == "autoplay"

    asyncio.run(run())


def test_play_next_records_last_played_track(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, _, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        track = Track(
            title="Diputar",
            url="https://example.com/stream",
            webpage_url="https://www.youtube.com/watch?v=played00001",
        )
        player.queue.append(track)
        monkeypatch.setattr(cog, "schedule_prefetch", lambda p: None)

        await cog.play_next(player, FakeTextChannel())

        assert player.last_played is track
        assert player.played_ids == ["played00001"]

    asyncio.run(run())


def test_autoplay_refill_ignores_stop_during_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog, player, _ = _autoplay_setup(monkeypatch)
        fetched: list[str] = []

        async def fake_seed(track):
            return "seed0000001"

        async def fake_mix(seed_id):
            fetched.append(seed_id)
            player.next_playback_token()
            return [_mix_entry("next0000001")]

        monkeypatch.setattr(cog, "find_autoplay_seed", fake_seed)
        monkeypatch.setattr(cog, "fetch_autoplay_mix", fake_mix)

        await cog.play_next(player, FakeTextChannel())

        assert fetched == ["seed0000001"]
        assert player.queue == []
        assert player.voice_client.playing is False

    asyncio.run(run())


def test_autoplay_refill_respects_remaining_capacity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog, player, _ = _autoplay_setup(monkeypatch)
        player.queue.extend(
            Track(title=f"isi{i}", url="https://example.com/s")
            for i in range(config.MUSIC_MAX_QUEUE - 1)
        )

        async def fake_seed(track):
            return "seed0000001"

        async def fake_mix(seed_id):
            return [_mix_entry("next0000001"), _mix_entry("next0000002")]

        monkeypatch.setattr(cog, "find_autoplay_seed", fake_seed)
        monkeypatch.setattr(cog, "fetch_autoplay_mix", fake_mix)

        added = await cog.autoplay_refill(player, FakeTextChannel(), 0)

        assert len(added) == 1
        assert len(player.queue) == config.MUSIC_MAX_QUEUE

    asyncio.run(run())


def test_autoplay_refill_uses_latest_played_track_as_seed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog, player, _ = _autoplay_setup(monkeypatch)
        player.last_played = Track(
            title="Terbaru", webpage_url="https://youtu.be/newest00001"
        )
        seen: list[str] = []

        async def fake_seed(track):
            seen.append(track.title)
            return "newest00001"

        async def fake_mix(seed_id):
            return [_mix_entry("next0000001")]

        monkeypatch.setattr(cog, "find_autoplay_seed", fake_seed)
        monkeypatch.setattr(cog, "fetch_autoplay_mix", fake_mix)

        await cog.autoplay_refill(player, FakeTextChannel(), 0)

        assert seen == ["Terbaru"]

    asyncio.run(run())


def test_autoplay_off_does_not_refill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, _, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        player.autoplay = False
        called = []

        async def fake_refill(p, c, t):
            called.append(p)
            return []

        monkeypatch.setattr(cog, "autoplay_refill", fake_refill)

        await cog.play_next(player, FakeTextChannel())

        assert called == []
        assert player.idle_task is not None

    asyncio.run(run())


def test_autoplay_failed_track_is_not_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog, player, _ = _autoplay_setup(monkeypatch)

        async def fake_seed(track):
            return "seed0000001"

        async def fake_mix(seed_id):
            return [_mix_entry("bad00000001", title="Rusak")]

        async def fake_resolve(p, track):
            return None

        async def fake_extract(query):
            return None

        monkeypatch.setattr(cog, "find_autoplay_seed", fake_seed)
        monkeypatch.setattr(cog, "fetch_autoplay_mix", fake_mix)
        monkeypatch.setattr(cog, "resolve_pending", fake_resolve)
        monkeypatch.setattr(cog, "extract_youtube", fake_extract)
        text = FakeTextChannel()

        await asyncio.wait_for(cog.play_next(player, text), timeout=1)

        assert sum("tidak menemukan rekomendasi" in str(m) for m in text.messages) == 1
        assert player.idle_task is not None

    asyncio.run(run())


def test_play_next_is_serialized_by_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, _, cog, player = _voice_setup()
        voice = FakeVoiceClient(channel)
        player.voice_client = voice
        player.queue.extend([_track("a"), _track("b")])
        played: list[str] = []
        original = voice.play

        def play(source, *, after=None) -> None:
            played.append(player.current.title)
            original(source, after=after)

        monkeypatch.setattr(voice, "play", play)

        await asyncio.gather(
            cog.play_next(player, FakeTextChannel()),
            cog.play_next(player, FakeTextChannel()),
        )

        assert played == ["a"]
        assert [track.title for track in player.queue] == ["b"]

    asyncio.run(run())


def test_skip_during_prepare_drops_pending_track(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, ctx, cog, player = _voice_setup()
        cog.players[ctx.guild.id] = player
        player.voice_client = FakeVoiceClient(channel)
        pending = Track(
            title="A",
            query=utils.MusicQuery(kind="search", value="a"),
        )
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
        _, channel, ctx, cog, player = _voice_setup()
        cog.players[ctx.guild.id] = player
        player.voice_client = FakeVoiceClient(channel)
        pending = Track(
            title="A",
            query=utils.MusicQuery(kind="search", value="a"),
        )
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
        _, channel, ctx, cog, player = _voice_setup()
        cog.players[ctx.guild.id] = player
        player.voice_client = FakeVoiceClient(channel)
        pending = Track(
            title="A",
            query=utils.MusicQuery(kind="search", value="a"),
        )
        player.preparing = pending
        player.current = pending
        called = []

        async def fake_play_next(p, c):
            called.append((p, c))

        async def fake_resolve(query):
            return _track("Baru")

        monkeypatch.setattr(cog, "play_next", fake_play_next)
        monkeypatch.setattr(cog, "resolve_track", fake_resolve)

        await cog.play.callback(cog, ctx, query="lagu baru")

        assert called == []
        assert [track.title for track in player.queue] == ["Baru"]

    asyncio.run(run())


def test_play_assigns_requester_to_single_track(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        ctx = FakeContext(guild, channel, author_id=321)
        track = _track("A")

        async def fake_resolve(query):
            return track

        async def fake_play_next(p, c):
            return None

        monkeypatch.setattr(cog, "resolve_track", fake_resolve)
        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.play.callback(cog, ctx, query="lagu")

        assert player.queue[0] is track
        assert player.queue[0].requester_id == 321

    asyncio.run(run())


def test_play_clears_old_autoplay_recommendations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, cog, player = _leave_setup()
        ctx = FakeContext(guild, channel)
        player.queue.append(Track(title="Rekomendasi", source="autoplay"))
        player.current = Track(title="Sedang")

        async def fake_resolve(query):
            return _track("Diminta")

        async def fake_play_next(p, c):
            return None

        monkeypatch.setattr(cog, "resolve_track", fake_resolve)
        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.play.callback(cog, ctx, query="lagu")

        assert [track.title for track in player.queue] == ["Diminta"]

    asyncio.run(run())


def test_queue_view_hides_autoplay_tracks() -> None:
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    player.queue.extend(
        [
            _track("A"),
            Track(title="Rekomendasi", source="autoplay"),
            _track("B"),
        ]
    )
    view = MusicQueueView(author_id=1, player=player, prefix=">")

    embed = view._build_queue_embed()

    assert view._get_total_pages() == 1
    assert embed.title == "\U0001f4cb Antrean (2 track)"
    assert "A" in embed.description
    assert "B" in embed.description
    assert "Rekomendasi" not in embed.description


def test_queue_command_treats_only_autoplay_as_empty() -> None:
    async def run() -> None:
        _, channel, ctx, cog, player = _voice_setup()
        cog.players[ctx.guild.id] = player
        player.voice_client = FakeVoiceClient(channel)
        player.current = _track("A")
        player.autoplay = True
        player.queue.append(Track(title="Rekomendasi", source="autoplay"))

        await cog.queue.callback(cog, ctx)

        assert any("Antrean kosong" in str(m) for m in ctx.channel.messages)
        assert not any(isinstance(m, discord.Embed) for m in ctx.channel.messages)

    asyncio.run(run())


def test_remove_uses_visible_queue_positions() -> None:
    async def run() -> None:
        _, channel, ctx, cog, player = _voice_setup()
        cog.players[ctx.guild.id] = player
        player.voice_client = FakeVoiceClient(channel)
        player.queue.extend(
            [
                _track("A"),
                Track(title="Rekomendasi", source="autoplay"),
                _track("B"),
            ]
        )

        await cog.remove.callback(cog, ctx, position=2)

        assert [track.title for track in player.queue] == ["A", "Rekomendasi"]

    asyncio.run(run())


def test_nowplaying_shows_autoplay_status() -> None:
    async def run() -> None:
        _, channel, ctx, cog, player = _voice_setup()
        cog.players[ctx.guild.id] = player
        player.voice_client = FakeVoiceClient(channel)
        player.current = _track("A")
        player.autoplay = True

        await cog.nowplaying.callback(cog, ctx)

        embed = ctx.channel.messages[-1]
        assert any(
            field.name == "Autoplay" and field.value == "aktif"
            for field in embed.fields
        )

    asyncio.run(run())


def test_queue_empty_message_mentions_autoplay() -> None:
    async def run() -> None:
        _, channel, ctx, cog, player = _voice_setup()
        cog.players[ctx.guild.id] = player
        player.voice_client = FakeVoiceClient(channel)
        player.current = _track("A")
        player.autoplay = True

        await cog.queue.callback(cog, ctx)

        assert any("Autoplay" in str(m) for m in ctx.channel.messages)

    asyncio.run(run())


def test_nowplaying_shows_preparing_status() -> None:
    async def run() -> None:
        _, channel, ctx, cog, player = _voice_setup()
        cog.players[ctx.guild.id] = player
        player.voice_client = FakeVoiceClient(channel)
        pending = Track(title="A", webpage_url="https://youtu.be/a")
        player.preparing = pending
        player.current = pending

        await cog.nowplaying.callback(cog, ctx)

        embed = ctx.channel.messages[-1]
        assert any(field.value == "⏳ Menyiapkan" for field in embed.fields)

    asyncio.run(run())


# --- Daftar playlist ringan dan handler instan -----------------------------


def test_play_youtube_playlist_enqueues_lazy_tracks_without_resolving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, ctx, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        lazy = [
            Track(
                title="A",
                query=utils.MusicQuery(kind="youtube", value="u1"),
            ),
            Track(
                title="B",
                query=utils.MusicQuery(kind="youtube", value="u2"),
            ),
        ]
        resolved_calls = []
        started = []

        async def fake_fetch(playlist_id, limit):
            assert limit == config.MUSIC_MAX_QUEUE
            return lazy, 2

        async def fake_resolve(query):
            resolved_calls.append(query)
            return _track("stream")

        async def fake_play_next(p, c):
            started.append(c)

        monkeypatch.setattr(cog, "fetch_youtube_playlist", fake_fetch)
        monkeypatch.setattr(cog, "resolve_track", fake_resolve)
        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog._play_youtube_playlist(ctx, player, "PL123")

        assert [track.title for track in player.queue] == ["A", "B"]
        assert all(track.requester_id == ctx.author.id for track in player.queue)
        assert resolved_calls == []
        assert started == [ctx.channel]
        embed = ctx.channel.messages[-1]
        assert any(
            field.name == "Dilewati" and field.value == "2" for field in embed.fields
        )

    asyncio.run(run())


def test_play_spotify_playlist_builds_lazy_tracks_without_resolving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, ctx, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        metadata = [
            utils.SpotifyTrackMetadata(title="A", artist="Artis", track_id="id1"),
            utils.SpotifyTrackMetadata(title="B", artist="Artis", track_id="id2"),
        ]
        resolved_calls = []
        started = []

        async def fake_extract(playlist_id, limit):
            assert limit == config.MUSIC_MAX_QUEUE
            return metadata, 1

        async def fake_resolve(query):
            resolved_calls.append(query)
            return _track("stream")

        async def fake_play_next(p, c):
            started.append(c)

        monkeypatch.setattr(cog, "extract_spotify_playlist", fake_extract)
        monkeypatch.setattr(cog, "resolve_track", fake_resolve)
        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog._play_spotify_playlist(ctx, player, "pl")

        assert [track.title for track in player.queue] == ["A", "B"]
        assert all(track.requester_id == ctx.author.id for track in player.queue)
        assert all(not track.is_resolved for track in player.queue)
        assert resolved_calls == []
        assert started == [ctx.channel]
        embed = ctx.channel.messages[-1]
        assert any(
            field.name == "Dilewati" and field.value == "1" for field in embed.fields
        )

    asyncio.run(run())


def test_playlist_handler_clears_autoplay_before_capacity_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, ctx, cog, player = _voice_setup()
        player.voice_client = FakeVoiceClient(channel)
        player.queue.extend(
            Track(title=f"Rekomendasi {index}", source="autoplay")
            for index in range(config.MUSIC_MAX_QUEUE)
        )
        lazy = [
            Track(
                title="A",
                query=utils.MusicQuery(kind="youtube", value="u1"),
            )
        ]

        async def fake_fetch(playlist_id, limit):
            assert limit == config.MUSIC_MAX_QUEUE
            return lazy, 0

        async def fake_play_next(p, c):
            return None

        monkeypatch.setattr(cog, "fetch_youtube_playlist", fake_fetch)
        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog._play_youtube_playlist(ctx, player, "PL123")

        assert [track.title for track in player.queue] == ["A"]

    asyncio.run(run())


def test_playlist_handler_rejects_full_queue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, _, ctx, cog, player = _voice_setup()
        for index in range(config.MUSIC_MAX_QUEUE):
            player.add_to_queue(_track(str(index)))
        called = []

        async def fake_fetch(*args):
            called.append(args)

        monkeypatch.setattr(cog, "fetch_youtube_playlist", fake_fetch)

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
                {"id": "b", "title": "B", "duration": 1000},
                {"id": "c", "title": "C", "duration": 0},
            ]
        }

        def fake_extract(self, url, download=False):
            return info

        monkeypatch.setattr("cogs.music.YoutubeDL.extract_info", fake_extract)

        tracks, skipped = await cog.fetch_youtube_playlist("PL123", 10)

        assert [track.title for track in tracks] == ["A", "C"]
        assert skipped == 1
        assert all(not track.is_resolved for track in tracks)

    asyncio.run(run())


class _FakeSpotifyResponse:
    def __init__(self, payload: dict) -> None:
        self.status = 200
        self._payload = payload

    async def json(self) -> dict:
        return self._payload

    async def __aenter__(self) -> "_FakeSpotifyResponse":
        return self

    async def __aexit__(self, *args) -> bool:
        return False


class _FakeSpotifySession:
    """Session palsu yang memilih halaman berdasarkan parameter offset."""

    def __init__(self, pages: dict[int, dict]) -> None:
        self.pages = pages
        self.offsets: list[int] = []

    def get(self, url: str, *, headers=None, params=None):
        offset = int(params["offset"])
        self.offsets.append(offset)
        return _FakeSpotifyResponse(self.pages[offset])


def _spotify_item(title: str, duration_ms: int) -> dict:
    return {
        "track": {
            "id": f"id-{title}",
            "name": title,
            "duration_ms": duration_ms,
            "artists": [{"name": "Artis"}],
        }
    }


def test_extract_spotify_playlist_advances_offset_by_returned_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        cog = Music(client=None)  # type: ignore[arg-type]
        long_page = {
            "items": [
                _spotify_item(f"Panjang{index}", 1_000_000) for index in range(10)
            ],
            "next": "https://api.spotify.com/next",
        }
        valid_page = {
            "items": [_spotify_item(f"Lagu{index}", 180_000) for index in range(5)],
            "next": None,
        }
        session = _FakeSpotifySession({0: long_page, 10: valid_page})
        cog.session = session  # type: ignore[assignment]

        async def fake_token() -> str:
            return "token"

        monkeypatch.setattr(cog, "_get_spotify_token", fake_token)

        metadata, skipped = await cog.extract_spotify_playlist("pl", 10)

        assert session.offsets == [0, 10]
        assert [item.title for item in metadata] == [
            f"Lagu{index}" for index in range(5)
        ]
        assert skipped == 10

    asyncio.run(run())


# --- Regresi: stop/disconnect saat track sedang disiapkan ------------------


def test_stop_during_resolve_does_not_start_audio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, ctx, cog, player = _voice_setup()
        cog.players[ctx.guild.id] = player
        voice = FakeVoiceClient(channel)
        player.voice_client = voice
        pending = Track(title="A", query=utils.MusicQuery(kind="search", value="a"))
        player.queue.extend([pending, _track("B")])
        started = asyncio.Event()
        release = asyncio.Event()

        async def fake_resolve(p, track):
            started.set()
            await release.wait()
            return track

        monkeypatch.setattr(cog, "resolve_pending", fake_resolve)

        playback = asyncio.create_task(cog.play_next(player, ctx.channel))
        await started.wait()
        await cog.stop.callback(cog, ctx)
        release.set()
        await playback

        assert voice.play_calls == 0
        assert player.queue == []
        assert player.current is None

    asyncio.run(run())


def test_disconnect_during_resolve_requeues_track_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, _, cog, player = _voice_setup()
        voice = FakeVoiceClient(channel)
        player.voice_client = voice
        pending = Track(title="A", query=utils.MusicQuery(kind="search", value="a"))
        player.queue.extend([pending, _track("B")])
        started = asyncio.Event()
        release = asyncio.Event()

        async def fake_resolve(p, track):
            started.set()
            await release.wait()
            return track

        monkeypatch.setattr(cog, "resolve_pending", fake_resolve)

        playback = asyncio.create_task(cog.play_next(player, FakeTextChannel()))
        await started.wait()
        interrupted = player.handle_disconnect()
        release.set()
        await playback

        assert interrupted is None
        assert [track.title for track in player.queue] == ["A", "B"]
        assert voice.play_calls == 0

    asyncio.run(run())


def test_disconnect_while_idle_does_not_leave_stale_drop_flag() -> None:
    async def run() -> None:
        player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]

        await player.disconnect()

        assert player.drop_prepared_track is False

    asyncio.run(run())


def test_play_next_skips_track_that_stays_unresolved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        _, channel, _, cog, player = _voice_setup()
        voice = FakeVoiceClient(channel)
        player.voice_client = voice
        pending = Track(title="A", query=utils.MusicQuery(kind="search", value="a"))
        player.queue.append(pending)
        text = FakeTextChannel()

        async def fake_resolve(p, track):
            return track

        monkeypatch.setattr(cog, "resolve_pending", fake_resolve)

        await cog.play_next(player, text)

        assert voice.play_calls == 0
        assert any("tidak tersedia" in str(message) for message in text.messages)

    asyncio.run(run())


def test_recover_voice_resumes_queue_after_self_heal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        player.last_text_channel = ctx.channel
        player.queue.append(_track("A"))
        healed = FakeVoiceClient(channel)
        guild.voice_client = healed
        started = []

        async def fake_play_next(p, c):
            started.append((p, c))

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog._recover_voice(player, guild, channel)

        assert player.voice_client is healed
        assert started == [(player, ctx.channel)]

    asyncio.run(run())


def test_recover_voice_resumes_track_being_prepared(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        player.last_text_channel = ctx.channel
        player.preparing = Track(title="A")
        healed = FakeVoiceClient(channel)
        guild.voice_client = healed
        started = []

        async def fake_play_next(p, c):
            started.append((p, c))

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog._recover_voice(player, guild, channel)

        assert started == [(player, ctx.channel)]

    asyncio.run(run())


# --- Skip voting: requester, vote logic, interaction handling ----------------


def test_skip_by_requester_skips_immediately(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(100, [100, 200, 300])
        requester_ctx = FakeContext(guild, channel, author_id=100)
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.skip.callback(cog, requester_ctx)

        assert player.voice_client.stop_calls == 1
        assert called == [requester_ctx.channel]
        assert player.skip_vote is None

    asyncio.run(run())


def test_skip_by_non_requester_starts_vote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(200, [100, 200, 300])
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.skip.callback(cog, ctx)

        assert player.skip_vote is not None
        assert player.skip_vote.vote_count == 1
        assert player.voice_client.stop_calls == 0
        assert called == []
        assert player.skip_vote.message is not None

    asyncio.run(run())


def test_second_non_requester_vote_passes_and_skips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(200, [100, 200, 300])
        other = FakeContext(guild, channel, author_id=300)
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.skip.callback(cog, ctx)
        await cog.skip.callback(cog, other)

        assert player.skip_vote is None
        assert player.voice_client.stop_calls == 1
        assert called == [other.channel]

    asyncio.run(run())


def test_two_person_channel_requires_requester_to_skip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(200, [100, 200])
        requester_ctx = FakeContext(guild, channel, author_id=200)
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.skip.callback(cog, ctx)
        assert player.skip_vote is not None
        assert player.skip_vote.vote_count == 1

        await cog.skip.callback(cog, requester_ctx)
        assert player.voice_client.stop_calls == 1
        assert called == [requester_ctx.channel]

    asyncio.run(run())


def test_skip_when_requester_absent_skips_directly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(999, [100, 200])
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.skip.callback(cog, ctx)

        assert player.skip_vote is None
        assert player.voice_client.stop_calls == 1
        assert called == [ctx.channel]

    asyncio.run(run())


def test_skip_track_with_unknown_requester_skips_directly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(0, [100, 200])
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.skip.callback(cog, ctx)

        assert player.skip_vote is None
        assert player.voice_client.stop_calls == 1
        assert called == [ctx.channel]

    asyncio.run(run())


def test_skip_rejects_user_outside_bot_voice_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(200, [100, 200, 300])
        ctx.author.voice = SimpleNamespace(channel=FakeVoiceChannel(11, guild))
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.skip.callback(cog, ctx)

        assert player.skip_vote is None
        assert player.voice_client.stop_calls == 0
        assert any(
            "voice channel yang sama" in str(msg) for msg in ctx.channel.messages
        )

    asyncio.run(run())


def test_vote_button_toggles_and_skips_when_quorum_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(200, [100, 200, 300])
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.skip.callback(cog, ctx)
        vote = player.skip_vote
        assert vote is not None

        await cog._handle_skip_vote_interaction(
            vote, FakeInteraction(SimpleNamespace(id=100, bot=False))
        )
        assert vote.vote_count == 0

        await cog._handle_skip_vote_interaction(
            vote, FakeInteraction(SimpleNamespace(id=100, bot=False))
        )
        assert vote.vote_count == 1

        await cog._handle_skip_vote_interaction(
            vote, FakeInteraction(SimpleNamespace(id=300, bot=False))
        )
        assert player.skip_vote is None
        assert player.voice_client.stop_calls == 1
        assert called == [vote.channel]

    asyncio.run(run())


def test_non_requester_vote_during_prepare_passes_and_drops_track(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(200, [100, 200, 300])
        player.preparing = track
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.skip.callback(cog, ctx)
        await cog.skip.callback(cog, FakeContext(guild, channel, author_id=300))

        assert player.drop_prepared_track is True
        assert player.current is None

    asyncio.run(run())


def test_vote_passes_while_paused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(200, [100, 200, 300])
        player.is_paused = True
        player.voice_client.paused = True
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.skip.callback(cog, ctx)
        other = FakeContext(guild, channel, author_id=300)
        await cog.skip.callback(cog, other)

        assert player.voice_client.stop_calls == 1
        assert called == [other.channel]

    asyncio.run(run())


# --- Forceskip: admin/owner command without vote --------------------------


def test_forceskip_admin_skips_from_outside_voice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        ctx.author.guild_permissions = SimpleNamespace(administrator=True)
        ctx.author.voice = None
        cog.players[guild.id] = player
        player.voice_client = FakeVoiceClient(channel)
        player.current = _track("A")
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.forceskip.callback(cog, ctx)

        assert player.voice_client.stop_calls == 1
        assert called == [ctx.channel]

    asyncio.run(run())


def test_forceskip_owner_skips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        guild.owner_id = 700
        ctx.author.id = 700
        ctx.author.guild_permissions = SimpleNamespace(administrator=False)
        cog.players[guild.id] = player
        player.voice_client = FakeVoiceClient(channel)
        player.current = _track("A")
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.forceskip.callback(cog, ctx)

        assert player.voice_client.stop_calls == 1

    asyncio.run(run())


def test_forceskip_rejects_non_admin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        ctx.author.guild_permissions = SimpleNamespace(administrator=False)
        guild.owner_id = 999
        cog.players[guild.id] = player
        player.voice_client = FakeVoiceClient(channel)
        player.current = _track("A")
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.forceskip.callback(cog, ctx)

        assert player.voice_client.stop_calls == 0
        assert any("admin atau owner" in str(msg) for msg in ctx.channel.messages)

    asyncio.run(run())


def test_forceskip_rejects_when_nothing_playing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player = _voice_setup()
        ctx.author.guild_permissions = SimpleNamespace(administrator=True)
        cog.players[guild.id] = player
        player.voice_client = FakeVoiceClient(channel)
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.forceskip.callback(cog, ctx)

        assert player.voice_client.stop_calls == 0
        assert any("Tidak ada lagu" in str(msg) for msg in ctx.channel.messages)

    asyncio.run(run())


def test_forceskip_closes_open_vote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(200, [100, 200, 300])
        admin_ctx = FakeContext(guild, channel, author_id=500)
        admin_ctx.author.guild_permissions = SimpleNamespace(administrator=True)
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.skip.callback(cog, ctx)
        assert player.skip_vote is not None

        await cog.forceskip.callback(cog, admin_ctx)

        assert player.skip_vote is None
        assert player.voice_client.stop_calls == 1

    asyncio.run(run())


# --- Vote lifecycle: cleanup during playback and voice changes ----------------


def test_play_next_closes_active_vote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(200, [100, 200, 300])
        await cog._submit_skip_vote(player, track, ctx.channel, 100)
        vote = player.skip_vote
        player.voice_client.playing = False

        async def fake_resolve(p, t):
            return t

        monkeypatch.setattr(cog, "resolve_pending", fake_resolve)

        await cog.play_next(player, ctx.channel)

        assert vote.closed is True
        assert player.skip_vote is None

    asyncio.run(run())


def test_stop_closes_active_vote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(200, [100, 200, 300])
        await cog._submit_skip_vote(player, track, ctx.channel, 100)
        vote = player.skip_vote
        called = []

        async def fake_play_next(p, c):
            called.append(c)

        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.stop.callback(cog, ctx)

        assert vote.closed is True
        assert player.skip_vote is None

    asyncio.run(run())


def test_disconnect_closes_active_vote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(200, [100, 200, 300])
        await cog._submit_skip_vote(player, track, ctx.channel, 100)
        vote = player.skip_vote

        await player.disconnect()

        assert vote.closed is True
        assert player.skip_vote is None

    asyncio.run(run())


def test_bot_move_to_other_voice_closes_vote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, track = _skip_vote_setup(200, [100, 200, 300])
        cog.client = SimpleNamespace(user=SimpleNamespace(id=99))
        await cog._submit_skip_vote(player, track, ctx.channel, 100)
        vote = player.skip_vote
        new_channel = FakeVoiceChannel(11, guild, name="Lain")
        new_channel.members = [_member(100)]

        await cog.on_voice_state_update(
            _listener_member(guild, bot_id=99),
            SimpleNamespace(channel=channel),
            SimpleNamespace(channel=new_channel),
        )

        assert vote.closed is True
        assert player.skip_vote is None
        assert player.empty_task is None

    asyncio.run(run())


def test_requester_leaving_voice_closes_vote_without_skipping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, text = _lifecycle_setup()
        track = _track("A")
        track.requester_id = 200
        player.current = track
        channel.members = [_member(100), _member(200), _member(300)]
        voice = FakeVoiceClient(channel)
        voice.playing = True
        player.voice_client = voice
        await cog._submit_skip_vote(player, track, text, 100)
        vote = player.skip_vote
        called = []

        async def fake_perform_skip(p, c, *, announce=True):
            called.append(c)

        monkeypatch.setattr(cog, "_perform_skip", fake_perform_skip)

        await cog._handle_member_voice_update(
            player,
            _member(200),
            SimpleNamespace(channel=channel),
            SimpleNamespace(channel=None),
        )

        assert vote.closed is True
        assert player.skip_vote is None
        assert called == []

    asyncio.run(run())


def test_member_leave_prunes_votes_and_recomputes_quorum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        guild, channel, ctx, cog, player, text = _lifecycle_setup()
        track = _track("A")
        track.requester_id = 200
        player.current = track
        channel.members = [
            _member(100),
            _member(200),
            _member(300),
            _member(400),
            _member(500),
        ]
        voice = FakeVoiceClient(channel)
        voice.playing = True
        player.voice_client = voice
        await cog._submit_skip_vote(player, track, text, 100)
        await cog._submit_skip_vote(player, track, text, 300)
        vote = player.skip_vote
        assert vote.vote_count == 2
        called = []

        async def fake_perform_skip(p, c, *, announce=False):
            called.append(c)

        monkeypatch.setattr(cog, "_perform_skip", fake_perform_skip)

        # Member 500 leaves (5 → 4, need 2/4)
        channel.members = [_member(100), _member(200), _member(300), _member(400)]
        await cog._handle_member_voice_update(
            player,
            _member(500),
            SimpleNamespace(channel=channel),
            SimpleNamespace(channel=None),
        )
        assert player.skip_vote is not None
        assert called == []

        # Member 400 leaves (4 → 3, need 2/3; vote already has 100, 300 so lolos)
        channel.members = [_member(100), _member(200), _member(300)]
        await cog._handle_member_voice_update(
            player,
            _member(400),
            SimpleNamespace(channel=channel),
            SimpleNamespace(channel=None),
        )

        assert player.skip_vote is None
        assert called == [vote.channel]

    asyncio.run(run())
