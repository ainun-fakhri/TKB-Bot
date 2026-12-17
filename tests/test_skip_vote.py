"""Test logika vote skip tanpa koneksi Discord."""

import pytest

import config
from utils import required_skip_votes


@pytest.mark.parametrize(
    ("human_count", "expected"),
    [(1, 1), (2, 2), (3, 2), (4, 3), (5, 3)],
)
def test_required_skip_votes_uses_strict_majority(human_count, expected) -> None:
    assert required_skip_votes(human_count) == expected


def test_required_skip_votes_never_returns_zero() -> None:
    assert required_skip_votes(0) == 1


def test_skip_vote_timeout_is_two_minutes() -> None:
    assert config.MUSIC_SKIP_VOTE_TIMEOUT_SECONDS == 120

import asyncio
from types import SimpleNamespace

from cogs.music.skip_vote import SkipVoteView
from cogs.music import MusicPlayer, Track


def _skip_vote(member_ids):
    player = MusicPlayer(guild_id=1, cog=None)  # type: ignore[arg-type]
    player.voice_client = SimpleNamespace(
        channel=SimpleNamespace(
            members=[SimpleNamespace(id=i, bot=False) for i in member_ids]
        )
    )
    track = Track(
        title="Lagu",
        webpage_url="https://example.com/lagu",
    )
    return SkipVoteView(
        cog=SimpleNamespace(),
        player=player,
        track=track,
        channel=None,
        initial_voter_id=1,
    )


def test_toggle_vote_adds_and_removes_vote() -> None:
    view = _skip_vote([1, 2, 3])
    assert view.vote_count == 1
    assert view.toggle_vote(1) is False
    assert view.vote_count == 0
    assert view.toggle_vote(1) is True
    assert view.vote_count == 1


def test_add_vote_is_idempotent() -> None:
    view = _skip_vote([1, 2, 3])
    assert view.add_vote(1) is False
    assert view.add_vote(2) is True
    assert view.vote_count == 2


def test_prune_removes_votes_from_members_who_left() -> None:
    view = _skip_vote([1, 2, 3])
    view.add_vote(3)
    view.prune({1, 2})
    assert view.votes == {1}


def test_is_passed_uses_strict_majority_of_humans() -> None:
    view = _skip_vote([1, 2, 3])
    assert view.required_votes() == 2
    assert view.is_passed() is False
    view.add_vote(2)
    assert view.is_passed() is True


def test_build_embed_shows_vote_and_quorum() -> None:
    fields = {f.name: f.value for f in _skip_vote([1, 2, 3]).build_embed().fields}
    assert fields["Vote"] == "1/2"
    assert fields["Anggota voice"] == "3 manusia"


def test_timeout_closes_view_and_clears_player_vote() -> None:
    view = _skip_vote([1, 2, 3])
    view.player.skip_vote = view
    asyncio.run(view.on_timeout())
    assert view.closed is True
    assert view.player.skip_vote is None


def test_interaction_check_rejects_bot_with_ephemeral_message() -> None:
    view = _skip_vote([1, 2, 3])
    calls = []

    async def fake_send_message(content, *, ephemeral=False):
        calls.append((content, ephemeral))

    interaction = SimpleNamespace(
        user=SimpleNamespace(id=999, bot=True),
        response=SimpleNamespace(send_message=fake_send_message),
    )

    result = asyncio.run(view.interaction_check(interaction))
    assert result is False
    assert calls == [
        (
            "Kamu harus berada di voice channel yang sama untuk ikut vote skip.",
            True,
        )
    ]
