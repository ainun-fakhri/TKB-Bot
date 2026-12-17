"""Koneksi, pemulihan, dan listener voice musik."""

from __future__ import annotations

import asyncio
import logging
import shlex
from typing import Optional

import discord
from discord.ext import commands

import config
from cogs.music.models import MusicPlayer, Track, has_human_members

log = logging.getLogger("tkb-bot.music")


class VoiceMixin:
    """Koneksi voice, listener perubahan channel, serta command join/leave."""

    @staticmethod
    def ffmpeg_before_options(track: Track) -> str:
        """Ops ffmpeg sebelum input, termasuk User-Agent dari yt-dlp."""
        options = (
            "-nostdin -reconnect 1 -reconnect_streamed 1 "
            "-reconnect_delay_max 5"
        )
        user_agent = track.http_headers.get("User-Agent")
        if user_agent:
            options += f" -user_agent {shlex.quote(user_agent)}"
        return options

    @staticmethod
    def _voice_state_name(voice: discord.VoiceClient) -> str:
        """Nama state internal VoiceConnectionState ('' bila tidak diketahui)."""
        connection = getattr(voice, "_connection", None)
        state = getattr(connection, "state", None)
        return str(getattr(state, "name", "")).lower()

    async def _force_disconnect(self, voice: discord.VoiceClient) -> None:
        """Paksa putus voice client yang basi/macet agar bisa konek ulang."""
        try:
            await voice.disconnect(force=True)
        except Exception:
            log.debug("Gagal memaksa putus voice client basi", exc_info=True)

    async def _acquire_voice(
        self,
        guild: discord.Guild,
        player: MusicPlayer,
        channel: discord.VoiceChannel,
    ) -> discord.VoiceClient:
        """Dapatkan voice client terhubung ke `channel`.

        `guild.voice_client` adalah sumber kebenaran: discord.py mendaftarkannya
        sebelum handshake selesai. Pemanggil wajib memegang `connect_lock`.
        """
        voice = guild.voice_client

        if voice is not None and not voice.is_connected():
            if self._voice_state_name(voice) == "disconnected":
                log.warning(
                    "Membuang voice client basi di guild %d", player.guild_id
                )
                await self._force_disconnect(voice)
                voice = None
            else:
                connected = await asyncio.to_thread(
                    voice.wait_until_connected,
                    config.MUSIC_VOICE_ATTACH_TIMEOUT_SECONDS,
                )
                if not connected:
                    log.warning(
                        "Voice client guild %d tidak selesai menyambung; dibuang",
                        player.guild_id,
                    )
                    await self._force_disconnect(voice)
                    voice = None

        if voice is None:
            try:
                voice = await channel.connect(
                    timeout=config.MUSIC_VOICE_CONNECT_TIMEOUT_SECONDS
                )
                log.info(
                    "Terhubung ke voice '%s' di guild %d",
                    channel.name,
                    player.guild_id,
                )
            except discord.ClientException as exc:
                if "already connected" not in str(exc).lower():
                    raise
                voice = guild.voice_client
                if voice is None:
                    raise
                if not voice.is_connected():
                    connected = await asyncio.to_thread(
                        voice.wait_until_connected,
                        config.MUSIC_VOICE_ATTACH_TIMEOUT_SECONDS,
                    )
                    if not connected:
                        raise
                log.info(
                    "Mengadopsi voice client guild %d yang sudah ada",
                    player.guild_id,
                )

        if voice.is_connected() and (
            voice.channel is None or voice.channel.id != channel.id
        ):
            await voice.move_to(
                channel,
                timeout=config.MUSIC_VOICE_CONNECT_TIMEOUT_SECONDS,
            )
            log.info(
                "Pindah voice ke '%s' di guild %d",
                channel.name,
                player.guild_id,
            )

        player.voice_client = voice
        return voice

    async def _ensure_voice_client(
        self,
        guild: discord.Guild,
        player: MusicPlayer,
        channel: discord.VoiceChannel,
    ) -> discord.VoiceClient:
        """Serialisasi join/move per guild agar tidak ada connect ganda."""
        async with player.connect_lock:
            player.manual_disconnect = False
            return await self._acquire_voice(guild, player, channel)

    async def ensure_voice(
        self,
        ctx: commands.Context,
        player: MusicPlayer,
    ) -> Optional[discord.VoiceChannel]:
        """Pastikan bot terhubung ke voice channel pengguna."""
        if ctx.guild is None:
            await ctx.send("\u274c Command musik hanya bisa dipakai di server.")
            return None

        if not ctx.author.voice or not ctx.author.voice.channel:
            await ctx.send("\u274c Anda harus berada di voice channel.")
            return None

        channel = ctx.author.voice.channel
        permissions = channel.permissions_for(ctx.guild.me)
        if not permissions.speak:
            await ctx.send(
                f"\u274c Bot tidak punya izin **Speak** di **{channel.name}**."
            )
            return None

        try:
            await self._ensure_voice_client(ctx.guild, player, channel)
        except asyncio.TimeoutError:
            log.exception("Waktu habis join voice channel '%s'", channel.name)
            await ctx.send(
                "\u274c Waktu habis saat menyambung ke voice channel. "
                "Cek koneksi jaringan host lalu coba lagi."
            )
            return None
        except discord.Forbidden:
            log.exception("Izin ditolak saat join voice '%s'", channel.name)
            await ctx.send(
                f"\u274c Bot tidak punya izin bergabung ke **{channel.name}**."
            )
            return None
        except Exception as e:
            log.exception("Gagal join voice channel '%s'", channel.name)
            await ctx.send(f"\u274c Gagal join voice channel: {str(e)[:100]}")
            return None

        return channel

    @staticmethod
    def _has_human_members(channel: discord.VoiceChannel) -> bool:
        """True bila channel berisi minimal satu member non-bot."""
        return has_human_members(channel)

    async def _notify(
        self,
        target: Optional[discord.abc.Messageable],
        content: str,
    ) -> None:
        """Kirim pesan status musik tanpa menggagalkan alur bila channel hilang."""
        if target is None:
            return
        try:
            await target.send(content)
        except Exception:
            log.debug("Gagal mengirim notifikasi musik", exc_info=True)

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        """Catat perubahan voice bot dan tangani koneksi yang benar-benar putus."""
        bot_user = self.client.user
        if bot_user is None:
            return

        guild = member.guild
        if guild is None:
            return

        player = self.players.get(guild.id)
        if player is None:
            return

        if member.id != bot_user.id:
            await self._handle_member_voice_update(player, member, before, after)
            return

        if after.channel is not None:
            if before.channel is None:
                log.info(
                    "Bot masuk voice '%s' di guild %d",
                    after.channel.name,
                    guild.id,
                )
            elif before.channel.id != after.channel.id:
                log.info(
                    "Bot pindah voice '%s' -> '%s' di guild %d",
                    before.channel.name,
                    after.channel.name,
                    guild.id,
                )
            if before.channel is not None and before.channel.id != after.channel.id:
                await self._close_skip_vote(
                    player, "Vote berakhir karena bot pindah voice channel."
                )
            if self._has_human_members(after.channel):
                player.cancel_empty_disconnect()
            else:
                player.schedule_empty_disconnect(after.channel.id)
            return

        if before.channel is None:
            return

        if player.manual_disconnect:
            player.manual_disconnect = False
            player.handle_disconnect()
            log.info(
                "Bot keluar dari voice '%s' di guild %d",
                before.channel.name,
                guild.id,
            )
            return

        log.warning(
            "Bot terputus dari voice '%s' di guild %d",
            before.channel.name,
            guild.id,
        )
        await self._close_skip_vote(
            player, "Vote berakhir karena koneksi voice terputus."
        )
        interrupted = player.handle_disconnect()
        target = player.last_text_channel

        if (
            interrupted is None
            and not player.queue
            and player.preparing is None
        ):
            player.reset_autoplay()
            await self._notify(target, "\u26a0\ufe0f Koneksi voice terputus.")
            return

        await self._notify(
            target,
            "\u26a0\ufe0f Koneksi voice terputus. Mencoba memulihkan...",
        )
        player.cancel_reconnect()
        player.reconnect_task = asyncio.create_task(
            self._recover_voice(player, guild, before.channel)
        )

    async def _handle_member_voice_update(
        self,
        player: MusicPlayer,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        """Atur timer kosong saat human masuk/keluar channel bot."""
        voice = player.voice_client
        if voice is None or not voice.is_connected():
            return
        bot_channel = voice.channel
        if bot_channel is None:
            return

        if not getattr(member, "bot", False):
            if (
                after.channel is not None
                and after.channel.id == bot_channel.id
            ):
                player.cancel_empty_disconnect()

        if (
            before.channel is not None
            and before.channel.id == bot_channel.id
            and not self._has_human_members(bot_channel)
        ):
            player.schedule_empty_disconnect(bot_channel.id)

        # Handle vote lifecycle
        vote = player.skip_vote
        if vote is None or getattr(member, "bot", False):
            return

        # Compute channel transitions
        left_bot_channel = (
            before.channel is not None
            and before.channel.id == bot_channel.id
            and (after.channel is None or after.channel.id != bot_channel.id)
        )
        joined_bot_channel = (
            after.channel is not None
            and after.channel.id == bot_channel.id
            and (before.channel is None or before.channel.id != bot_channel.id)
        )

        # Requester left: close vote without skipping
        if left_bot_channel and member.id == vote.track.requester_id:
            await self._close_skip_vote(
                player, "Pemutar keluar dari voice; skip sekarang bisa langsung."
            )
            return

        # Prune and check quorum
        vote.prune(vote.human_member_ids())
        if vote.is_passed():
            await vote.close("\u2705 Vote lolos. Lagu dilewati.")
            await self._perform_skip(player, vote.channel, announce=False)
        elif vote.message is not None:
            try:
                await vote.message.edit(embed=vote.build_embed(), view=vote)
            except discord.HTTPException:
                log.exception("Gagal memperbarui embed vote skip")

    async def _recover_voice(
        self,
        player: MusicPlayer,
        guild: discord.Guild,
        channel: discord.VoiceChannel,
    ) -> None:
        """Tunggu reconnect internal discord.py, lalu coba pulihkan sendiri."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + config.MUSIC_VOICE_RECOVERY_GRACE_SECONDS

        while True:
            voice = guild.voice_client
            if voice is not None and voice.is_connected():
                player.voice_client = voice
                log.info(
                    "discord.py memulihkan voice di guild %d",
                    player.guild_id,
                )
                target = player.last_text_channel
                if target is not None and (
                    player.queue or player.preparing is not None
                ):
                    await self.play_next(player, target)
                return
            if voice is None or loop.time() >= deadline:
                break
            await asyncio.sleep(config.MUSIC_VOICE_RECOVERY_POLL_SECONDS)

        target = player.last_text_channel
        for attempt in range(1, config.MUSIC_VOICE_RECONNECT_ATTEMPTS + 1):
            if not player.queue and player.preparing is None:
                return
            await asyncio.sleep(
                config.MUSIC_VOICE_RECONNECT_BACKOFF_SECONDS * attempt
            )
            try:
                await self._ensure_voice_client(guild, player, channel)
            except Exception:
                log.warning(
                    "Percobaan reconnect voice %d/%d gagal",
                    attempt,
                    config.MUSIC_VOICE_RECONNECT_ATTEMPTS,
                    exc_info=True,
                )
                continue

            log.info(
                "Voice tersambung kembali di guild %d", player.guild_id
            )
            await self._notify(target, "\U0001f50a Koneksi voice tersambung kembali.")
            if target is not None:
                await self.play_next(player, target)
            return

        log.error(
            "Gagal memulihkan voice di guild %d setelah %d percobaan",
            player.guild_id,
            config.MUSIC_VOICE_RECONNECT_ATTEMPTS,
        )
        player.reset_autoplay()
        await self._notify(
            target,
            "\u274c Gagal memulihkan koneksi voice. "
            "Gunakan `>play` atau `>join` untuk mencoba lagi.",
        )

    @commands.command(help="Bot bergabung ke voice channel Anda")
    async def join(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await ctx.send("\u274c Command musik hanya bisa dipakai di server.")
            return
        player = self.get_player(ctx.guild)
        player.last_text_channel = ctx.channel
        player.refresh_state()
        before = player.voice_client
        channel = await self.ensure_voice(ctx, player)
        if channel is None:
            return

        player.schedule_idle_disconnect_if_idle()

        if before and before is player.voice_client:
            if before.channel.id == channel.id:
                await ctx.send(f"\u2705 Bot sudah berada di **{channel.name}**.")
            else:
                await ctx.send(f"\U0001f50a Bot pindah ke **{channel.name}**.")
            return

        await ctx.send(f"\U0001f50a Bot bergabung ke **{channel.name}**.")

    @commands.command(help="Bot keluar dari voice channel")
    async def leave(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await ctx.send("\u274c Command musik hanya bisa dipakai di server.")
            return
        player = self.get_player(ctx.guild)
        player.refresh_state()
        if not player.voice_client:
            await ctx.send("\u274c Bot tidak ada di voice channel.")
            return
        if not await self._require_same_voice(ctx, player):
            return
        await player.disconnect()
        await ctx.send("\U0001f44b Bot keluar dari voice channel.")
