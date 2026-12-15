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
