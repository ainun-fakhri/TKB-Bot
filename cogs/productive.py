"""Command akademik TKB.

Saat ini hanya command `nrp` yang tersedia.
"""

import discord
from discord.ext import commands


class Productive(commands.Cog):
    """Wadah command akademik; saat ini hanya command `nrp` yang aktif."""

    def __init__(self, client: commands.Bot) -> None:
        self.client = client

    # nrp
    @commands.hybrid_command(help="Menampilkan daftar NRP dan nama mahasiswa")
    async def nrp(self, ctx: commands.Context) -> None:
        nrp_nama = "3221600032:\tTeddy Koes Endra Bakti\n"
        nrp_nama += "3221600033:\tAulia Ahda Ihsana\n"
        nrp_nama += "3221600034:\tCatur Budi Kurnia Prasetyo\n"
        nrp_nama += "3221600035:\tUtbah Ghazwan\n"
        nrp_nama += "3221600037:\tRaditya Andhika Pratama\n"
        nrp_nama += "3221600039:\tSeptian Bagus Jumantoro\n"
        nrp_nama += "3221600040:\tMuchammad Ainun Fakhri Sholakhudin\n"
        nrp_nama += "3221600041:\tHendian Akmalisar\n"
        nrp_nama += "3221600042:\tMohammad Haycal Elmo Ikhsani Mongan\n"
        nrp_nama += "3221600043:\tMuhammad Thoyyib Asshiddiqy\n"
        nrp_nama += "3221600044:\tMoch Rizky Ardiansyah\n"
        nrp_nama += "3221600045:\tFaisal Alief Hermawan\n"
        nrp_nama += "3221600046:\tRohman Aditiya\n"
        nrp_nama += "3221600047:\tRama Syafrizal\n"
        nrp_nama += "3221600048:\tI Made Arya Wirawan Wardhana\n"
        nrp_nama += "3221600049:\tYoga Ananda Teguh Pratama\n"
        nrp_nama += "3221600050:\tFebrian Tirto Wicaksono\n"
        nrp_nama += "3221600051:\tHamid Hamdani\n"
        nrp_nama += "3221600052:\tRony Affandi\n"
        nrp_nama += "3221600053:\tMuham'mad Ady Saputra\n"
        nrp_nama += "3221600054:\tMuhammad Faishal Maulana Insani\n"
        nrp_nama += "3221600055:\tWahyu Setyawan\n"
        nrp_nama += "3221600056:\tMochammad Syuja Ramadhan\n"
        nrp_nama += "3221600057:\tTenin Adelia Putri Vianda\n"
        nrp_nama += "3221600058:\tAhmad Alfa Riqi\n"
        nrp_nama += "3221600059:\tUlfa Dwi Yanti\n"
        nrp_nama += "3221600060:\tMohamad Rizky Setiawan\n"
        embed = discord.Embed(
            title="Berikut list NRP",
            colour=discord.Color.from_rgb(0, 230, 64),
        )
        embed.add_field(
            name="\u200b",
            value=nrp_nama,
            inline=False,
        )
        await ctx.send(embed=embed)


async def setup(client: commands.Bot) -> None:
    await client.add_cog(Productive(client))
