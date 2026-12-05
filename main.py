import discord
import os
import asyncio
from dotenv import load_dotenv
from discord.ext import commands

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))

intents = discord.Intents.all()
intents.members = True
client = commands.Bot(command_prefix='>', intents=intents, help_command = None)


@client.event
async def on_ready():
    print("Bot Online")

async def load():
  for filename in os.listdir('./cogs'):
    if filename.endswith('.py'):
      await client.load_extension(f'cogs.{filename[:-3]}')

# help
client.remove_command('help')
@client.command()
async def help(ctx):
    embed = discord.Embed(
        title="Berikut list command bot",
        description="ketik dengan huruf kecil",
        colour=discord.Color.from_rgb(0, 230, 64)
    )
    embed.set_thumbnail(url='https://cdn.discordapp.com/attachments/887546857180516359/921423025218420836/LOGO_CE_tok.png')
    #embed.add_field(name="<tugas", value="Menampilkan list tugas kita", inline=False)
    #embed.add_field(name="<dosen", value="Menampilkan nama dosen & gelar", inline=False)
    #embed.add_field(name="<jadwal", value="Menampilkan jadwal matkul", inline=False)
    #embed.add_field(name="<pj", value="Menampilkan nama PJ Dosen", inline=False)
    #embed.add_field(name="<nrp", value="Menampilkan daftar nama kelas TKB", inline=False)
    #embed.add_field(name="<hp", value="Menampilkan daftar No. Telepon dosen", inline=False)
    embed.add_field(name=">ping", value="Menampilkan ping bot", inline=False)
    embed.add_field(name=">quote", value="Menampilkan quote random", inline=False)
    embed.add_field(name=">cat", value="Menampilkan fakta menarik tentang kucing", inline=False)
    embed.add_field(name=">sholat", value="Menampilkan jadwal sholat", inline=False)
    await ctx.send(embed=embed)

#ping
@client.command()
async def ping(ctx):
    await ctx.send(f'Ping bot {round(client.latency * 1000)}ms')

async def main():
  async with client:
    await load()
    await client.start(os.environ['TOKEN'])

asyncio.run(main())