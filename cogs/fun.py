import discord
from discord.ext import commands
import random
import json
import requests
import pytz
from datetime import datetime

class fun(commands.Cog):

  def __init__(self, client):
    self.client = client

#nh
  @commands.command()
  async def nh(self, ctx):
    if ctx.channel.is_nsfw():
      angka = ""
      kondisi = True
      while(kondisi):
        for i in range(6):
          acak=str(random.randrange(0,9))
          angka+=acak
        if (int(angka)<600000) and (angka[0] != '0'):
          kondisi = False
        else:
          angka = ""
      await ctx.send(f'https://nhentai.net/g/{angka}')
    else:
      await ctx.send("BUKAN CHANNEL NSFW!")

#quotes
  @commands.command(aliases=['qo'])
  async def quote(self, ctx):
    response1 = requests.get("https://zenquotes.io/api/random")
    data1 = json.loads(response1.text)
    quote = data1[0]['q'] + " -" + data1[0]['a']
    await ctx.send(quote)

#cat
  @commands.command()
  async def cat(self, ctx):
    response2 = requests.get("https://catfact.ninja/fact")
    data2 = json.loads(response2.text)
    fact = data2['fact']
    await ctx.send(fact)

#jadwal sholat
  @commands.command()
  async def sholat(self, ctx):
    current_time = datetime.now(pytz.timezone("Asia/Jakarta"))
    tahun = str(current_time.year)
    bulan = str(current_time.month)
    hari = str(current_time.day)
    url3 = f"https://api.myquran.com/v1/sholat/jadwal/1638/{tahun}/{bulan}/{hari}"
    response3 = requests.get(url3)
    data3 = json.loads(response3.text)
    subuh = data3["data"]["jadwal"]["subuh"]
    dzuhur = data3["data"]["jadwal"]["dzuhur"]
    ashar = data3["data"]["jadwal"]["ashar"]
    maghrib = data3["data"]["jadwal"]["maghrib"]
    isya = data3["data"]["jadwal"]["isya"]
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
  