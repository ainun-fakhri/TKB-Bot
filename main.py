import asyncio
import logging
import os
from pathlib import Path

import discord
from discord.ext import commands
from dotenv import load_dotenv

import config

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("tkb-bot")

intents = discord.Intents.default()
intents.message_content = True


class TkbBot(commands.Bot):
    """Bot dengan setup hook untuk memuat cog dan sinkronisasi slash command."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._cogs_loaded = False

    async def setup_hook(self) -> None:
        if not self._cogs_loaded:
            await load()
            self._cogs_loaded = True
        await sync_commands()


client = TkbBot(
    command_prefix=config.PREFIX,
    intents=intents,
    help_command=None,
)


@client.event
async def on_ready() -> None:
    log.info(
        "Bot online as %s in %d guild(s)",
        client.user,
        len(client.guilds),
    )


@client.event
async def on_command_error(ctx: commands.Context, error: Exception) -> None:
    if isinstance(error, commands.CommandNotFound):
        return
    if isinstance(error, commands.CommandOnCooldown):
        await ctx.send(f"Coba lagi dalam {error.retry_after:.1f} detik.")
        return

    log.error("Command error: %s", error, exc_info=error)
    await ctx.send("Terjadi kesalahan saat menjalankan command.")


@client.hybrid_command(help="Menampilkan ping bot")
async def ping(ctx: commands.Context) -> None:
    await ctx.send(f"Ping bot {round(client.latency * 1000)}ms")


async def sync_commands() -> int:
    """Sinkronkan slash command global; error dicatat tanpa menghentikan bot."""
    try:
        synced = await client.tree.sync()
    except Exception:
        log.exception("Gagal sinkronisasi slash command")
        return 0
    log.info("Synced %d slash command(s)", len(synced))
    return len(synced)


async def load() -> None:
    cogs_dir = BASE_DIR / "cogs"
    if not cogs_dir.is_dir():
        log.error("Folder cogs tidak ditemukan: %s", cogs_dir)
        return

    for path in sorted(cogs_dir.iterdir()):
        if path.name.startswith("_"):
            continue
        if path.is_file() and path.suffix == ".py":
            name = path.stem
        elif path.is_dir() and (path / "__init__.py").is_file():
            name = path.name
        else:
            continue
        try:
            await client.load_extension(f"cogs.{name}")
            log.info("Loaded cog: %s", name)
        except Exception:
            log.exception("Failed to load cog: %s", name)


async def main() -> None:
    token = os.environ.get("TOKEN")
    if not token or not token.strip():
        log.error(
            "TOKEN belum diset. Isi file .env atau set environment variable TOKEN."
        )
        raise SystemExit(1)

    async with client:
        # Retry logic untuk handle transient DNS/network errors saat startup
        max_retries = 3
        for attempt in range(1, max_retries + 1):
            try:
                await client.start(token)
                return
            except Exception as e:
                # Cek DNS error berdasarkan exception type atau message
                is_dns_error = (
                    "ClientConnectorDNSError" in type(e).__name__
                    or "gaierror" in str(type(e))
                    or any(
                        msg in str(e)
                        for msg in [
                            "No address associated with hostname",
                            "Name or service not known",
                            "Temporary failure in name resolution",
                            "nodename nor servname provided",
                        ]
                    )
                )
                if not is_dns_error:
                    raise
                if attempt >= max_retries:
                    log.error("Gagal connect setelah %d percobaan: %s", max_retries, e)
                    raise
                wait_seconds = 2**attempt  # 2, 4, 8 detik
                log.warning(
                    "DNS/network error saat startup (attempt %d/%d), tunggu %d detik: %s",
                    attempt,
                    max_retries,
                    wait_seconds,
                    e,
                )
                await asyncio.sleep(wait_seconds)


if __name__ == "__main__":
    asyncio.run(main())
