"""Model data musik: Track dan state MusicPlayer per guild."""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional

import config
import utils

if TYPE_CHECKING:
    import discord

    from cogs.music.cog import Music
    from cogs.music.skip_vote import SkipVoteView

log = logging.getLogger("tkb-bot.music")


@dataclass
class Track:
    """Satu lagu dalam antrean.

    `url` kosong berarti stream belum di-resolve; `query` menyimpan cara
    mendapatkannya saat giliran diputar.
    """

    title: str
    url: str = ""
    duration_seconds: int = 0
    webpage_url: str = ""
    uploader: str = "Unknown"
    thumbnail: str = ""
    http_headers: dict[str, str] = field(default_factory=dict)
    query: Optional[utils.MusicQuery] = None
    resolve_failed: bool = False
    requester_id: int = 0
    source: str = "user"
    stream_retried: bool = False

    @property
    def duration_text(self) -> str:
        return utils.format_duration(self.duration_seconds)

    @property
    def display_url(self) -> str:
        """URL halaman lagu untuk ditampilkan; fallback ke URL stream."""
        return self.webpage_url or self.url

    @property
    def is_resolved(self) -> bool:
        """True bila stream URL sudah tersedia untuk pemutaran."""
        return bool(self.url)


@dataclass
class MusicPlayer:
    """State musik per guild."""

    guild_id: int
    cog: Music
    queue: list[Track] = field(default_factory=list)
    current: Optional[Track] = None
    voice_client: Optional[discord.VoiceClient] = None
    is_playing: bool = False
    is_paused: bool = False
    volume: int = config.MUSIC_DEFAULT_VOLUME
    idle_task: Optional[asyncio.Task] = None
    empty_task: Optional[asyncio.Task] = None
    reconnect_task: Optional[asyncio.Task] = None
    playback_token: int = 0
    manual_disconnect: bool = False
    last_text_channel: Optional[discord.abc.Messageable] = None
    connect_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    playback_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    prefetch_task: Optional[asyncio.Task] = field(default=None, repr=False)
    resolve_tasks: dict[int, asyncio.Task] = field(default_factory=dict, repr=False)
    preparing: Optional[Track] = None
    drop_prepared_track: bool = False
    skip_vote: Optional[SkipVoteView] = None
    autoplay: bool = False
    last_played: Optional[Track] = None
    played_ids: list[str] = field(default_factory=list)

    def _ensure_queue_space(self) -> None:
        """Lempar `ValueError` bila antrean sudah penuh."""
        if len(self.queue) >= config.MUSIC_MAX_QUEUE:
            raise ValueError(
                f"Antrean penuh ({config.MUSIC_MAX_QUEUE} track). "
                "Tunggu track selesai atau gunakan `>skip`."
            )

    def visible_queue(self) -> list[Track]:
        """Track antrean yang ditampilkan ke pengguna (tanpa autoplay)."""
        return [track for track in self.queue if track.source != "autoplay"]

    def clear_autoplay_tracks(self) -> int:
        """Hapus rekomendasi autoplay yang belum diputar; kembalikan jumlahnya."""
        before = len(self.queue)
        self.queue[:] = [track for track in self.queue if track.source != "autoplay"]
        return before - len(self.queue)

    def add_to_queue(self, track: Track) -> int:
        """Tambah track ke ujung antrean, kembalikan posisi."""
        self._ensure_queue_space()
        self.queue.append(track)
        return len(self.queue)

    def insert_request(self, track: Track) -> int:
        """Sisipkan permintaan pengguna dan buang rekomendasi autoplay lama."""
        self.clear_autoplay_tracks()
        self._ensure_queue_space()
        self.queue.append(track)
        return len(self.queue)

    def shuffle_queue(self) -> int:
        """Acak antrean lagu pengguna; track autoplay tetap di belakang."""
        visible = self.visible_queue()
        if len(visible) < 2:
            return 0
        hidden = [track for track in self.queue if track.source == "autoplay"]
        random.shuffle(visible)
        self.queue[:] = visible + hidden
        return len(visible)

    def remember_played(self, video_id: str) -> None:
        """Catat ID video yang sudah diputar, batasi riwayat secara FIFO."""
        if not video_id:
            return
        self.played_ids.append(video_id)
        limit = config.MUSIC_AUTOPLAY_HISTORY_LIMIT
        if len(self.played_ids) > limit:
            del self.played_ids[: len(self.played_ids) - limit]

    def reset_autoplay(self) -> None:
        """Matikan autoplay dan bersihkan seed serta riwayat sesi."""
        self.autoplay = False
        self.last_played = None
        self.played_ids.clear()

    def next_playback_token(self) -> int:
        """Tandai playback baru dan batalkan callback playback lama."""
        self.playback_token += 1
        return self.playback_token

    def cancel_prefetch(self) -> None:
        """Batalkan penjadwal prefetch tanpa membatalkan resolve berjalan."""
        if self.prefetch_task and not self.prefetch_task.done():
            self.prefetch_task.cancel()
        self.prefetch_task = None

    async def disconnect(self) -> None:
        """Putuskan voice dan bersihkan state.

        `manual_disconnect` membuat listener `on_voice_state_update` tidak
        menganggap ini sebagai koneksi terputus tak terduga.
        """
        vote = self.skip_vote
        self.skip_vote = None
        if vote:
            await vote.close("Vote berakhir karena bot keluar dari voice.")

        self.manual_disconnect = True
        self.drop_prepared_track = self.preparing is not None
        self.next_playback_token()
        self.cancel_prefetch()
        self.cancel_idle_disconnect()
        self.cancel_empty_disconnect()
        self.cancel_reconnect()
        voice = self.voice_client
        if voice and voice.is_connected():
            try:
                await voice.disconnect()
            except Exception:
                log.exception("Gagal memutus voice di guild %d", self.guild_id)
        self.voice_client = None
        self.current = None
        self.is_playing = False
        self.is_paused = False
        self.queue.clear()
        self.reset_autoplay()

    def refresh_state(self) -> None:
        """Sinkronkan flag player dengan kondisi voice client sebenarnya."""
        voice = self.voice_client
        if voice is not None and not voice.is_connected():
            self.voice_client = None
            voice = None

        if voice is None:
            self.is_playing = False
            self.is_paused = False
            self.current = None
            return

        self.is_playing = voice.is_playing() or voice.is_paused()
        self.is_paused = voice.is_paused()

    def handle_disconnect(self) -> Optional[Track]:
        """Bersihkan state setelah voice benar-benar putus.

        Track yang terhenti dikembalikan ke depan antrean agar bisa dilanjutkan.
        Kembalikan track yang terhenti, atau `None`.
        """
        self.cancel_idle_disconnect()
        self.cancel_empty_disconnect()
        self.cancel_reconnect()
        self.cancel_prefetch()
        self.skip_vote = None
        self.next_playback_token()
        interrupted = None if self.preparing is not None else self.current
        self.voice_client = None
        self.current = None
        self.is_playing = False
        self.is_paused = False
        if interrupted is not None and len(self.queue) < config.MUSIC_MAX_QUEUE:
            self.queue.insert(0, interrupted)
        return interrupted

    def cancel_reconnect(self) -> None:
        """Batalkan proses pemulihan voice yang sedang berjalan."""
        if self.reconnect_task and not self.reconnect_task.done():
            self.reconnect_task.cancel()
        self.reconnect_task = None

    def cancel_idle_disconnect(self) -> None:
        """Batalkan jadwal idle disconnect yang sedang berjalan."""
        if self.idle_task and not self.idle_task.done():
            self.idle_task.cancel()
        self.idle_task = None

    def cancel_empty_disconnect(self) -> None:
        """Batalkan jadwal disconnect karena channel hanya berisi bot."""
        if self.empty_task and not self.empty_task.done():
            self.empty_task.cancel()
        self.empty_task = None

    def schedule_idle_disconnect(self) -> None:
        """Jadwalkan disconnect otomatis jika tidak ada yang bermain."""
        self.cancel_idle_disconnect()
        self.idle_task = asyncio.create_task(self._idle_disconnect_countdown())

    def schedule_idle_disconnect_if_idle(self) -> None:
        """Jadwalkan idle disconnect bila terhubung tanpa lagu/antrean."""
        if (
            self.voice_client is not None
            and self.voice_client.is_connected()
            and not self.is_playing
            and not self.is_paused
            and self.current is None
            and not self.queue
        ):
            self.schedule_idle_disconnect()

    def schedule_empty_disconnect(self, channel_id: int) -> None:
        """Jadwalkan disconnect bila tidak ada human di voice channel bot."""
        self.cancel_empty_disconnect()
        self.empty_task = asyncio.create_task(
            self._empty_disconnect_countdown(channel_id)
        )

    async def _idle_disconnect_countdown(self) -> None:
        try:
            await asyncio.sleep(config.MUSIC_IDLE_DISCONNECT_SECONDS)
            if (
                self.voice_client
                and self.voice_client.is_connected()
                and not self.is_playing
            ):
                log.info(
                    "Idle disconnect guild %d setelah %d detik",
                    self.guild_id,
                    config.MUSIC_IDLE_DISCONNECT_SECONDS,
                )
                self.idle_task = None
                if self.last_text_channel is not None:
                    try:
                        await self.last_text_channel.send(
                            "\u23f0 Bot keluar dari voice channel karena tidak ada aktivitas."
                        )
                    except Exception:
                        log.exception(
                            "Gagal mengirim notifikasi idle disconnect di guild %d",
                            self.guild_id,
                        )
                await self.disconnect()
        except asyncio.CancelledError:
            pass

    async def _empty_disconnect_countdown(self, channel_id: int) -> None:
        try:
            await asyncio.sleep(config.MUSIC_EMPTY_CHANNEL_DISCONNECT_SECONDS)
            voice = self.voice_client
            if voice is None or not voice.is_connected():
                return
            channel = voice.channel
            if channel is None or channel.id != channel_id:
                return
            if has_human_members(channel):
                return
            log.info(
                "Disconnect guild %d: voice channel '%s' hanya berisi bot",
                self.guild_id,
                getattr(channel, "name", channel_id),
            )
            self.empty_task = None
            await self.disconnect()
        except asyncio.CancelledError:
            pass


def has_human_members(channel: object) -> bool:
    """True bila channel berisi minimal satu member non-bot."""
    members = getattr(channel, "members", [])
    return any(not getattr(member, "bot", False) for member in members)
