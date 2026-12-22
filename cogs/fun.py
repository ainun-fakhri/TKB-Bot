import asyncio
import logging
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
        self.quote_cache = utils.TTLCache(config.QUOTE_CACHE_TTL_SECONDS)
        self.quote_lock = asyncio.Lock()

    async def cog_unload(self) -> None:
        await self.session.close()

    async def fetch_json(self, url: str) -> Any:
        """Ambil response JSON dari `url` dan naikkan error bila status gagal."""
        async with self.session.get(url) as response:
            response.raise_for_status()
            return await response.json()

    async def _get_quote(self) -> str:
        """Ambil quote dari cache, API, atau cache stale saat API gagal."""
        cached = self.quote_cache.get()
        if cached is not None:
            return cached

        async with self.quote_lock:
            cached = self.quote_cache.get()
            if cached is not None:
                return cached

            try:
                payload = await self.fetch_json(config.QUOTE_API_URL)
                quote_text, author = utils.parse_quote_payload(payload)
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
                log.exception("Gagal mengambil quote")
                stale = self.quote_cache.get(allow_stale=True)
                if stale is not None:
                    return stale
                return "Maaf, layanan quote sedang tidak tersedia."

            result = f"{quote_text} -{author}"
            self.quote_cache.set(result)
            return result

    @commands.hybrid_command(aliases=["qo"], help="Menampilkan quote random")
    @commands.cooldown(
        config.API_COOLDOWN_RATE, config.API_COOLDOWN_PER, commands.BucketType.user
    )
    async def quote(self, ctx: commands.Context) -> None:
        await ctx.defer()
        await ctx.send(await self._get_quote())

    @commands.hybrid_command(help="Menampilkan fakta menarik tentang kucing")
    @commands.cooldown(
        config.API_COOLDOWN_RATE, config.API_COOLDOWN_PER, commands.BucketType.user
    )
    async def cat(self, ctx: commands.Context) -> None:
        await ctx.defer()
        try:
            data = await self.fetch_json(config.CAT_FACT_API_URL)
            fact = utils.parse_cat_fact_payload(data)
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            ValueError,
        ):
            log.exception("Gagal mengambil fakta kucing")
            await ctx.send("Maaf, layanan fakta kucing sedang tidak tersedia.")
            return
        await ctx.send(fact)


async def setup(client: commands.Bot) -> None:
    await client.add_cog(Fun(client))
