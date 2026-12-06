"""Command akademik TKB.

Command `nrp` sudah aktif; command lain masih dikomentari sampai ada
keputusan eksplisit untuk mengaktifkan atau menghapusnya.
"""

import discord
from discord.ext import commands


class Productive(commands.Cog):
    """Wadah command akademik; saat ini hanya command `nrp` yang aktif."""

    def __init__(self, client: commands.Bot) -> None:
        self.client = client

#telepon
    # @commands.command()
    # async def hp(self, ctx):
    #     telp = "Berikut list No Telepon Dosen:\n"
    #     telp += "- BAAK (Pak Ari): https://wa.me/6282229880364\n"
    #     telp += "- Bu Dias: https://wa.me/6282245242488\n"
    #     telp += "- Pak Iwan: https://wa.me/62816538187\n"
    #     telp += "- Pak Bayu: https://wa.me/6285731417432\n"
    #     telp += "- Pak Riyanto: https://wa.me/6281235943632\n"
    #     telp += "- Pak Dadet: https://wa.me/62811310330\n"
    #     await ctx.send(telp)

#pj
    # @commands.command()
    # async def pj(self, ctx):
    #     embed = discord.Embed(title="Berikut list PJ",
    #                           colour=discord.Color.from_rgb(0, 230, 64))
    #     embed.add_field(
    #         name="Pak Iwan",
    #         value="Febrian Tirto Wicaksono",
    #         inline=False)
    #     embed.add_field(
    #         name="Pak Dadet",
    #         value="Septian Bagus Jumantoro",
    #         inline=False)
    #     embed.add_field(
    #         name="Pak Bayu",
    #         value="Aulia Ahda Ihsana",
    #         inline=False)
    #     embed.add_field(
    #         name="Pak Riyanto",
    #         value="Hendian Akmalisar",
    #         inline=False)
    #     embed.add_field(
    #         name="Bu Dias",
    #         value="Rohman Aditiya",
    #         inline=False)
    #     await ctx.send(embed=embed)

    # nrp
    @commands.command(help="Menampilkan daftar NRP dan nama mahasiswa")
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

#dosen
    # @commands.command(aliases=['d'])
    # async def dosen(self, ctx):
    #     embed = discord.Embed(title="Berikut nama dosen & gelarnya :",
    #                           colour=discord.Color.from_rgb(0, 230, 64))
    #     embed.add_field(
    #         name="Bahasa Inggris Teknik :",
    #         value="Dias Agata S.S., M.Pd.",
    #         inline=False)
    #     embed.add_field(
    #         name="Sistem Embedded :",
    #         value="Iwan Kurnianto Wibowo S.ST, MT.",
    #         inline=False)
    #     embed.add_field(
    #         name="Sistem Pengaturan Komputer :",
    #         value="Bayu Sandi Marta S.ST, MT.",
    #         inline=False)
    #     embed.add_field(
    #         name="Robotika dan Otomatisasi :",
    #         value="Bayu Sandi Marta S.ST, MT.",
    #         inline=False)
    #     embed.add_field(
    #         name="Rekayasa Perangkat Lunak :",
    #         value="Riyanto Sigit ST, M.Kom, Ph.D",
    #         inline=False)
    #     embed.add_field(
    #         name="Sistem Operasi Waktu Nyata :",
    #         value="Prof. Ir Dadet Pramadihanto M.Eng,Ph.D",
    #         inline=False)
    #     await ctx.send(embed=embed)

#jadwal
    # @commands.command(aliases=['j'])
    # async def jadwal(self, ctx):
    #     senin = "Sistem Embedded (B-302) (08:00 - 09:40)\n"
    #     senin += "Praktikum Sistem Operasi Waktu Nyata (HI-202) (09:40 - 13:00)\n"
    #     senin += "Praktikum Sistem Pengaturan Komputer (HI-301) (13:50 - 16:20)\n"
    #     selasa = "Sistem Pengaturan Komputer (HI-301) (08:50 - 10:30)\n"
    #     selasa += "Praktikum Rekayasa Perangkat Lunak (HI-204) (10:30 - 13:50)\n"
    #     selasa += "Sistem Operasi Waktu Nyata (PS-07) (15:30 - 18:00)\n"
    #     rabu = "Robotika dan Otomatisasi (HI-301) (08:00 - 09:40)\n"
    #     rabu += "Praktikum Sistem Embedded (HI-304) (09:40 - 13:00)\n"
    #     rabu += "Praktikum Robotika dan Otomatisasi (HI-301) (13:50 - 16:20)\n"
    #     kamis = "Bahasa Inggris Teknik (B-303) (08:50 - 10:30)\n"
    #     jumat = "Rekayasa Perangkat Lunak (B-205) (08:00 - 09:40)\n"
    #     embed = discord.Embed(title="Berikut list jadwal kuliah",
    #                           colour=discord.Color.from_rgb(0, 230, 64))
    #     embed.add_field(name="Senin:", value= senin, inline=False)
    #     embed.add_field(name="Selasa:", value= selasa, inline=False)
    #     embed.add_field(name="Rabu:", value= rabu, inline=False)
    #     embed.add_field(name="Kamis:", value= kamis, inline=False)
    #     embed.add_field(name="Jumat:", value= jumat, inline=False)
    #     embed.add_field(name="Istirahat:", value= "12.10 - 13.00", inline=False)
    #     await ctx.send(embed=embed)

#tugas
    # @commands.command(aliases=['t'])
    # async def tugas(self, ctx):
    #     tugas = "Berikut list tugas yang ada:\n"
    #     #tugas += "- Praktikum Rekayasa Perangkat Lunak:\n Projek <t:1701910800:F>\n"
    #     await ctx.send(tugas)


async def setup(client: commands.Bot) -> None:
    await client.add_cog(Productive(client))