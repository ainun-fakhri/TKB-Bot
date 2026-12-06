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

client = commands.Bot(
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


@client.command(help="Menampilkan daftar command")
async def help(ctx: commands.Context) -> None:
    embed = discord.Embed(
        title="Berikut list command bot",
        description=f"Prefix: `{config.PREFIX}`",
        colour=discord.Color.from_rgb(0, 230, 64),
    )
    embed.set_thumbnail(
        url="https://cdn.discordapp.com/attachments/887546857180516359/921423025218420836/LOGO_CE_tok.png"
    )
    for command in sorted(client.commands, key=lambda c: c.name):
        if command.hidden:
            continue
        embed.add_field(
            name=f">{command.name}",
            value=command.help or "Tidak ada deskripsi",
            inline=False,
        )
    await ctx.send(embed=embed)


@client.command(help="Menampilkan ping bot")
async def ping(ctx: commands.Context) -> None:
    await ctx.send(f"Ping bot {round(client.latency * 1000)}ms")


async def load() -> None:
    cogs_dir = BASE_DIR / "cogs"
    if not cogs_dir.is_dir():
        log.error("Folder cogs tidak ditemukan: %s", cogs_dir)
        return

    for path in sorted(cogs_dir.glob("*.py")):
        if path.name.startswith("_"):
            continue
        try:
            await client.load_extension(f"cogs.{path.stem}")
            log.info("Loaded cog: %s", path.stem)
        except Exception:
            log.exception("Failed to load cog: %s", path.stem)


async def main() -> None:
    token = os.environ.get("TOKEN")
    if not token or not token.strip():
        log.error(
            "TOKEN belum diset. Isi file .env atau set environment variable TOKEN."
        )
        raise SystemExit(1)

    async with client:
        await load()
        await client.start(token)


if __name__ == "__main__":
    asyncio.run(main())
