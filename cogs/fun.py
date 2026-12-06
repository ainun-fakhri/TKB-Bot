import asyncio
import logging
from datetime import datetime
from typing import Any

import aiohttp
from discord.ext import commands

import config
import utils

log = logging.getLogger("tkb-bot.fun")


class Fun(commands.Cog):
    """Command hiburan dan command yang mengambil data dari API eksternal."""

    def __init__(self, client: commands.Bot) -> None:
        self.client = client
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=config.API_TIMEOUT_SECONDS)
        )

    async def cog_unload(self) -> None:
        await self.session.close()

    async def fetch_json(self, url: str) -> Any:
        """Ambil response JSON dari `url` dan naikkan error bila status gagal."""
        async with self.session.get(url) as response:
            response.raise_for_status()
            return await response.json()

    @commands.command(help="Menampilkan link nhentai acak (NSFW)")
    async def nh(self, ctx: commands.Context) -> None:
        if not getattr(ctx.channel, "is_nsfw", False):
            await ctx.send("BUKAN CHANNEL NSFW!")
            return
        await ctx.send(f"https://nhentai.net/g/{utils.random_gallery_id()}")

    @commands.command(aliases=["qo"], help="Menampilkan quote random")
    @commands.cooldown(
        config.API_COOLDOWN_RATE, config.API_COOLDOWN_PER, commands.BucketType.user
    )
    async def quote(self, ctx: commands.Context) -> None:
        try:
            data = await self.fetch_json(config.QUOTE_API_URL)
            quote = f"{data[0]['q']} -{data[0]['a']}"
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            KeyError,
            IndexError,
            ValueError,
        ):
            log.exception("Gagal mengambil quote")
            await ctx.send("Maaf, layanan quote sedang tidak tersedia.")
            return
        await ctx.send(quote)

    @commands.command(help="Menampilkan fakta menarik tentang kucing")
    @commands.cooldown(
        config.API_COOLDOWN_RATE, config.API_COOLDOWN_PER, commands.BucketType.user
    )
    async def cat(self, ctx: commands.Context) -> None:
        try:
            data = await self.fetch_json(config.CAT_FACT_API_URL)
            fact = data["fact"]
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            KeyError,
            ValueError,
        ):
            log.exception("Gagal mengambil fakta kucing")
            await ctx.send("Maaf, layanan fakta kucing sedang tidak tersedia.")
            return
        await ctx.send(fact)

    @commands.command(help="Menampilkan jadwal sholat Kota Surabaya")
    @commands.cooldown(
        config.API_COOLDOWN_RATE, config.API_COOLDOWN_PER, commands.BucketType.user
    )
    async def sholat(self, ctx: commands.Context) -> None:
        current_time = datetime.now(config.TIMEZONE)
        url = config.SHOLAT_API_URL.format(
            city_id=config.SHOLAT_CITY_ID,
            year=current_time.year,
            month=current_time.month,
            day=current_time.day,
        )

        try:
            data = await self.fetch_json(url)
            jadwal = data["data"]["jadwal"]
            jadwal_sholat = utils.format_sholat_schedule(
                city=config.SHOLAT_CITY_NAME,
                date=current_time.date(),
                subuh=jadwal["subuh"],
                dzuhur=jadwal["dzuhur"],
                ashar=jadwal["ashar"],
                maghrib=jadwal["maghrib"],
                isya=jadwal["isya"],
            )
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            KeyError,
            TypeError,
            ValueError,
        ):
            log.exception("Gagal mengambil jadwal sholat")
            await ctx.send("Maaf, jadwal sholat sedang tidak tersedia.")
            return

        await ctx.send(jadwal_sholat)


async def setup(client: commands.Bot) -> None:
    await client.add_cog(Fun(client))
