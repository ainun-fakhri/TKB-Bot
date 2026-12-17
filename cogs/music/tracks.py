"""Helper murni untuk membangun Track dari hasil yt-dlp dan metadata Spotify."""

from __future__ import annotations

from typing import Any, Optional

import discord

import config
import utils
from cogs.music.models import Track


YDL_BASE_OPTIONS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
    "socket_timeout": config.MUSIC_EXTRACT_TIMEOUT_SECONDS,
}

EMBED_COLOUR = discord.Color.from_rgb(0, 230, 64)


def first_entry(info: object) -> dict[str, Any] | None:
    """Ambil entri pertama dari hasil yt-dlp (video tunggal atau hasil search)."""
    if not isinstance(info, dict):
        return None

    entries = info.get("entries")
    if isinstance(entries, list):
        if not entries or not isinstance(entries[0], dict):
            return None
        return entries[0]

    return info


def track_from_entry(entry: dict[str, Any], source: str) -> Optional[Track]:
    """Bangun `Track` dari satu entri hasil yt-dlp.

    `url` menyimpan URL stream langsung untuk pemutaran, sedangkan
    `webpage_url` menyimpan halaman lagu yang bisa dibuka pengguna.
    """
    stream_url = entry.get("url")
    if not isinstance(stream_url, str) or not stream_url:
        return None

    webpage_url = ""
    for key in ("webpage_url", "original_url"):
        value = entry.get(key)
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            webpage_url = value
            break

    try:
        duration = int(entry.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0

    raw_headers = entry.get("http_headers")
    http_headers = (
        {
            str(key): str(value)
            for key, value in raw_headers.items()
            if isinstance(key, str) and isinstance(value, str)
        }
        if isinstance(raw_headers, dict)
        else {}
    )

    return Track(
        title=str(entry.get("title") or "Unknown"),
        url=stream_url,
        duration_seconds=duration,
        webpage_url=webpage_url,
        uploader=str(entry.get("uploader") or source),
        thumbnail=str(entry.get("thumbnail") or ""),
        http_headers=http_headers,
    )


def _entry_thumbnail(entry: dict[str, Any]) -> str:
    """Ambil thumbnail dari entri yt-dlp, termasuk daftar `thumbnails`."""
    thumbnail = entry.get("thumbnail")
    if isinstance(thumbnail, str) and thumbnail:
        return thumbnail

    thumbnails = entry.get("thumbnails")
    if isinstance(thumbnails, list):
        for item in reversed(thumbnails):
            if isinstance(item, dict):
                url = item.get("url")
                if isinstance(url, str) and url:
                    return url
    return ""


def track_from_flat_entry(
    entry: dict[str, Any],
    source: str,
) -> Optional[Track]:
    """Bangun `Track` belum resolved dari entri flat playlist yt-dlp."""
    if not isinstance(entry, dict):
        return None

    webpage_url = ""
    for key in ("webpage_url", "original_url"):
        value = entry.get(key)
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            webpage_url = value
            break

    if not webpage_url:
        video_id = entry.get("id")
        if isinstance(video_id, str) and video_id:
            webpage_url = f"https://www.youtube.com/watch?v={video_id}"

    if not webpage_url:
        raw_url = entry.get("url")
        if isinstance(raw_url, str) and raw_url.startswith(
            ("http://", "https://")
        ):
            webpage_url = raw_url

    if not webpage_url:
        return None

    try:
        duration = int(entry.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0

    return Track(
        title=str(entry.get("title") or "Unknown"),
        duration_seconds=duration,
        webpage_url=webpage_url,
        uploader=str(entry.get("uploader") or source),
        thumbnail=_entry_thumbnail(entry),
        query=utils.MusicQuery(kind="youtube", value=webpage_url),
    )


def track_from_spotify_metadata(metadata: utils.SpotifyTrackMetadata) -> Track:
    """Bangun `Track` belum resolved dari metadata Spotify."""
    webpage_url = (
        config.SPOTIFY_TRACK_PAGE_URL.format(track_id=metadata.track_id)
        if metadata.track_id
        else ""
    )
    return Track(
        title=metadata.title,
        duration_seconds=metadata.duration_seconds,
        webpage_url=webpage_url,
        uploader=metadata.artist or "Spotify",
        thumbnail=metadata.thumbnail,
        query=utils.MusicQuery(
            kind="search",
            value=metadata.search_query,
        ),
    )
