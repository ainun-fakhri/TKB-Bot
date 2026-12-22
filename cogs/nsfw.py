"""Command NSFW yang dibatasi hanya untuk channel bertanda NSFW."""

from discord.ext import commands

import utils


class Nsfw(commands.Cog):
    """Kumpulan command yang hanya boleh dijalankan di channel NSFW."""

    def __init__(self, client: commands.Bot) -> None:
        self.client = client

    @commands.hybrid_command(help="Menampilkan link nhentai acak (NSFW)")
    async def nh(self, ctx: commands.Context) -> None:
        if not utils.is_nsfw_channel(ctx.channel):
            await ctx.send("BUKAN CHANNEL NSFW!")
            return
        await ctx.send(f"https://nhentai.net/g/{utils.random_gallery_id()}")


async def setup(client: commands.Bot) -> None:
    await client.add_cog(Nsfw(client))
