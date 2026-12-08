"""Cek ekstraksi musik tanpa menjalankan bot Discord.

Script ini hanya alat bantu pengembangan dan operasional. Jalankan setelah
update dependency atau ketika `>play` gagal mengekstrak lagu:

    poetry run python scripts/check_music.py
    poetry run python scripts/check_music.py --source youtube "judul lagu"
    poetry run python scripts/check_music.py --source soundcloud "judul lagu"
    poetry run python scripts/check_music.py --spotify https://open.spotify.com/track/...

Exit code 1 bila ada sumber yang gagal diekstrak.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import aiohttp

import config
import utils
from cogs.music import Music, Track

DEFAULT_QUERY = "Never Gonna Give You Up Rick Astley"
DEFAULT_SOURCES = ("youtube", "soundcloud")


def format_track(track: Track | None) -> str:
    """Format hasil ekstraksi untuk ditampilkan di terminal."""
    if track is None:
        return "GAGAL"
    return f"{track.title} ({track.duration_text}) — {track.uploader}"


async def check_sources(sources: tuple[str, ...], query: str) -> bool:
    """Ekstrak `query` dari setiap sumber dan kembalikan status keseluruhan."""
    cog = Music(client=None)  # type: ignore[arg-type]
    success = True

    print(f'Query: "{query}"')
    for source in sources:
        if source == "youtube":
            track = await cog.extract_youtube(query)
        else:
            track = await cog.extract_soundcloud(query)

        print(f"  {source:10}: {format_track(track)}")
        success = success and track is not None

    return success


async def check_spotify(url_or_id: str) -> bool:
    """Ambil metadata Spotify untuk memastikan credential/oEmbed berfungsi."""
    try:
        query = utils.classify_music_query(url_or_id)
    except ValueError:
        print("Spotify   : GAGAL (input kosong)")
        return False

    if query.kind == "spotify":
        track_id = query.track_id
    elif re.fullmatch(r"[A-Za-z0-9]{22}", url_or_id.strip()):
        track_id = url_or_id.strip()
    else:
        print("Spotify   : GAGAL (bukan link track atau track id yang valid)")
        return False

    cog = Music(client=None)  # type: ignore[arg-type]
    cog.session = aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=config.API_TIMEOUT_SECONDS)
    )
    try:
        metadata = await cog.fetch_spotify_metadata(track_id)
    finally:
        await cog.session.close()

    if metadata is None:
        print("Spotify   : GAGAL (cek credential atau koneksi)")
        return False

    artist = metadata.artist or "(artis tidak tersedia via oEmbed)"
    print(f"Spotify   : {metadata.title} — {artist}")
    return True


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Cek ekstraksi musik TKB-Bot tanpa koneksi Discord.",
    )
    parser.add_argument(
        "query",
        nargs="*",
        help=f'kata kunci lagu (default: "{DEFAULT_QUERY}")',
    )
    parser.add_argument(
        "--source",
        action="append",
        choices=DEFAULT_SOURCES,
        help="sumber yang dicek; boleh diulang (default: youtube dan soundcloud)",
    )
    parser.add_argument(
        "--spotify",
        metavar="URL_ATAU_ID",
        help="cek metadata Spotify dari link atau track id",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    query = " ".join(args.query).strip() or DEFAULT_QUERY
    sources = tuple(dict.fromkeys(args.source or DEFAULT_SOURCES))

    success = asyncio.run(check_sources(sources, query))
    if args.spotify:
        success = asyncio.run(check_spotify(args.spotify)) and success

    print("\nHasil:", "OK" if success else "ADA YANG GAGAL")
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
