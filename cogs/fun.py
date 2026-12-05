import asyncio
import logging
import random
from datetime import datetime

import aiohttp
import pytz
from discord.ext import commands

log = logging.getLogger("tkb-bot.fun")


class fun(commands.Cog):
    def __init__(self, client):
        self.client = client
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=10)
        )

    async def cog_unload(self):
        await self.session.close()

    async def fetch_json(self, url):
        async with self.session.get(url) as response:
            response.raise_for_status()
            return await response.json()

    # nh
    @commands.command(help="Menampilkan link nhentai acak (NSFW)")
    async def nh(self, ctx):
        if getattr(ctx.channel, "is_nsfw", False):
            angka = ""
            kondisi = True
            while kondisi:
                for _ in range(6):
                    angka += str(random.randrange(0, 10))
                if int(angka) < 600000 and angka[0] != "0":
                    kondisi = False
                else:
                    angka = ""
            await ctx.send(f"https://nhentai.net/g/{angka}")
        else:
            await ctx.send("BUKAN CHANNEL NSFW!")

    # quotes
    @commands.command(aliases=["qo"], help="Menampilkan quote random")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def quote(self, ctx):
        try:
            data = await self.fetch_json("https://zenquotes.io/api/random")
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

    # cat
    @commands.command(help="Menampilkan fakta menarik tentang kucing")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def cat(self, ctx):
        try:
            data = await self.fetch_json("https://catfact.ninja/fact")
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

    # jadwal sholat
    @commands.command(help="Menampilkan jadwal sholat Kota Surabaya")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def sholat(self, ctx):
        current_time = datetime.now(pytz.timezone("Asia/Jakarta"))
        tahun = str(current_time.year)
        bulan = str(current_time.month)
        hari = str(current_time.day)
        url = (
            f"https://api.myquran.com/v1/sholat/jadwal/1638/"
            f"{tahun}/{bulan}/{hari}"
        )

        try:
            data = await self.fetch_json(url)
            jadwal = data["data"]["jadwal"]
            subuh = jadwal["subuh"]
            dzuhur = jadwal["dzuhur"]
            ashar = jadwal["ashar"]
            maghrib = jadwal["maghrib"]
            isya = jadwal["isya"]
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

        jadwal_sholat = "Berikut Jadwal Sholat Kota Surabaya\n"
        jadwal_sholat += f"Tanggal: {hari}/{bulan}/{tahun}\n"
        jadwal_sholat += f"Subuh: {subuh} WIB\n"
        jadwal_sholat += f"Dzuhur: {dzuhur} WIB\n"
        jadwal_sholat += f"Ashar: {ashar} WIB\n"
        jadwal_sholat += f"Maghrib: {maghrib} WIB\n"
        jadwal_sholat += f"Isya: {isya} WIB\n"
        await ctx.send(jadwal_sholat)


async def setup(client):
    await client.add_cog(fun(client))
