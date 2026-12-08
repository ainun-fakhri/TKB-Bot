"""Test logika musik tanpa koneksi Discord atau jaringan."""

import asyncio

import pytest

import config
import utils
from cogs.music import Music, MusicPlayer, Track, first_entry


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


def test_classify_music_query_plain_text_and_non_track_spotify() -> None:
    assert utils.classify_music_query("Semua Tentang Kita").kind == "search"
    assert (
        utils.classify_music_query(
            "https://open.spotify.com/playlist/4uLU6hMCjMI75M1A2tKUQC"
        ).kind
        == "search"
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


def test_parse_spotify_track_payload_joins_artists_and_tolerates_missing_image() -> None:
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


def test_music_config_values() -> None:
    assert config.MUSIC_MAX_QUEUE == 50
    assert config.MUSIC_MAX_TRACK_SECONDS == 600
    assert config.MUSIC_IDLE_DISCONNECT_SECONDS == 300
    assert config.MUSIC_DEFAULT_VOLUME == 50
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
