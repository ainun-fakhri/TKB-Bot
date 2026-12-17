"""Command jadwal sholat dengan dropdown provinsi dan kabupaten/kota."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, datetime
from typing import Any

import aiohttp
import discord
from discord.ext import commands

import config
import utils

log = logging.getLogger("tkb-bot.sholat")


class SholatRateLimited(Exception):
    """API membatasi permintaan jadwal sholat."""

    def __init__(self, retry_after: str | None) -> None:
        super().__init__("rate limited")
        self.retry_after = retry_after


class SholatUnavailable(Exception):
    """Jadwal sholat tidak bisa diambil dan tidak ada cache pengganti."""


class Sholat(commands.Cog):
    """Command jadwal sholat berdasarkan provinsi dan kota."""

    def __init__(self, client: commands.Bot) -> None:
        self.client = client
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=config.API_TIMEOUT_SECONDS)
        )
        self.cache = utils.KeyedTTLCache(config.SHOLAT_CACHE_TTL_SECONDS)
        self.provinces = self._load_locations()
        self.fetch_lock = asyncio.Lock()
        self.views: set[SholatView] = set()

    def _load_locations(self) -> tuple[utils.SholatProvince, ...]:
        try:
            payload = json.loads(
                config.SHOLAT_LOCATIONS_PATH.read_text(encoding="utf-8")
            )
            return utils.parse_sholat_locations_payload(payload)
        except (OSError, json.JSONDecodeError, ValueError):
            log.exception(
                "Gagal memuat data lokasi sholat, memakai fallback Surabaya"
            )
            return (
                utils.SholatProvince(
                    name=config.SHOLAT_FALLBACK_PROVINCE_NAME,
                    cities=(
                        utils.SholatCity(
                            id=config.SHOLAT_FALLBACK_CITY_ID,
                            name=config.SHOLAT_FALLBACK_CITY_NAME,
                        ),
                    ),
                ),
            )

    async def cog_unload(self) -> None:
        for view in list(self.views):
            view.stop()
        self.views.clear()
        await self.session.close()

    def register_view(self, view: SholatView) -> None:
        self.views.add(view)

    def forget_view(self, view: SholatView) -> None:
        self.views.discard(view)

    @staticmethod
    def today() -> date:
        return datetime.now(config.TIMEZONE).date()

    async def fetch_json(self, url: str) -> Any:
        async with self.session.get(url) as response:
            response.raise_for_status()
            return await response.json()

    async def get_schedule(
        self,
        city: utils.SholatCity,
        day: date,
    ) -> utils.SholatSchedule:
        """Ambil jadwal satu kota; pakai cache dan fallback stale hari yang sama."""
        key = (city.id, day.isoformat())
        cached = self.cache.get(key)
        if cached is not None:
            return cached

        async with self.fetch_lock:
            cached = self.cache.get(key)
            if cached is not None:
                return cached

            url = config.SHOLAT_API_URL.format(
                city_id=city.id,
                period=day.isoformat(),
            )
            try:
                payload = await self.fetch_json(url)
                schedule = utils.parse_sholat_payload(
                    payload,
                    expected_date=day,
                )
            except aiohttp.ClientResponseError as exc:
                if exc.status == 429:
                    retry_after = exc.headers.get("Retry-After")
                    raise SholatRateLimited(retry_after) from exc

                log.exception(
                    "Gagal mengambil jadwal sholat %s (HTTP %s)",
                    city.name,
                    exc.status,
                )
                stale = self.cache.get(key, allow_stale=True)
                if stale is not None:
                    return stale
                raise SholatUnavailable(city.name) from exc
            except (
                aiohttp.ClientError,
                asyncio.TimeoutError,
                ValueError,
            ) as exc:
                log.exception("Gagal mengambil jadwal sholat %s", city.name)
                stale = self.cache.get(key, allow_stale=True)
                if stale is not None:
                    return stale
                raise SholatUnavailable(city.name) from exc

            self.cache.set(key, schedule)
            return schedule

    @staticmethod
    def build_schedule_embed(
        schedule: utils.SholatSchedule,
        day: date,
    ) -> discord.Embed:
        """Susun embed jadwal sholat yang ringkas dan mudah dibaca."""
        city = utils.format_location_name(schedule.city)
        embed = discord.Embed(
            title=f"\U0001f54c Jadwal Sholat {city}",
            description=utils.format_sholat_date(day),
            colour=discord.Color.from_rgb(0, 230, 64),
        )
        prayers = (
            ("\U0001f304", "Subuh", schedule.subuh),
            ("\u2600\ufe0f", "Dzuhur", schedule.dzuhur),
            ("\U0001f324\ufe0f", "Ashar", schedule.ashar),
            ("\U0001f307", "Maghrib", schedule.maghrib),
            ("\U0001f319", "Isya", schedule.isya),
        )
        for emoji, name, time in prayers:
            embed.add_field(
                name=f"{emoji} {name}",
                value=f"**{time}** WIB",
                inline=True,
            )
        embed.set_footer(text="Sumber: myQuran · Kemenag RI")
        return embed

    @commands.command(
        help="Menampilkan jadwal sholat berdasarkan provinsi dan kota",
    )
    @commands.cooldown(
        config.API_COOLDOWN_RATE,
        config.API_COOLDOWN_PER,
        commands.BucketType.user,
    )
    async def sholat(self, ctx: commands.Context) -> None:
        view = SholatProvinceView(cog=self, author_id=ctx.author.id)
        self.register_view(view)
        message = await ctx.send(
            "Pilih provinsi untuk melihat jadwal sholat:",
            view=view,
        )
        view.attach_message(message)


class SholatView(discord.ui.View):
    """Base view: batasi interaksi ke pemilik command dan bersihkan saat timeout."""

    def __init__(self, *, cog: Sholat, author_id: int) -> None:
        super().__init__(timeout=config.SHOLAT_VIEW_TIMEOUT_SECONDS)
        self.cog = cog
        self.author_id = author_id
        self.message: discord.Message | None = None

    def attach_message(self, message: discord.Message) -> None:
        self.message = message

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Command ini bukan milik Anda. Jalankan `>sholat` sendiri.",
                ephemeral=True,
            )
            return False
        return True

    async def on_timeout(self) -> None:
        self.cog.forget_view(self)
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass

    async def switch_to(
        self,
        interaction: discord.Interaction,
        new_view: SholatView,
        *,
        content: str,
    ) -> None:
        """Ganti view pada pesan yang sama dan hentikan view lama."""
        self.stop()
        self.cog.forget_view(self)
        self.cog.register_view(new_view)
        new_view.attach_message(interaction.message or self.message)
        await interaction.response.edit_message(
            content=content,
            embed=None,
            view=new_view,
        )


class SholatProvinceView(SholatView):
    """Pilih provinsi, dengan pagination karena Discord membatasi 25 opsi."""

    def __init__(
        self,
        *,
        cog: Sholat,
        author_id: int,
        page: int = 0,
    ) -> None:
        super().__init__(cog=cog, author_id=author_id)
        self.provinces = cog.provinces
        self.page = page
        self.total_pages = 1

        options = self._build_options()
        self.select = discord.ui.Select(
            placeholder=self._placeholder(),
            min_values=1,
            max_values=1,
            options=options,
        )
        self.select.callback = self._on_select
        self.add_item(self.select)

        self.prev_button = discord.ui.Button(
            label="Sebelumnya",
            style=discord.ButtonStyle.secondary,
        )
        self.prev_button.callback = self._on_prev
        self.add_item(self.prev_button)

        self.next_button = discord.ui.Button(
            label="Berikutnya",
            style=discord.ButtonStyle.secondary,
        )
        self.next_button.callback = self._on_next
        self.add_item(self.next_button)
        self._sync_buttons()

    def _build_options(self) -> list[discord.SelectOption]:
        items, total_pages, self.page = utils.paginate(
            self.provinces,
            self.page,
            config.SHOLAT_PAGE_SIZE,
        )
        self.total_pages = total_pages
        return [
            discord.SelectOption(
                label=utils.format_location_name(province.name)[:100],
                value=province.name,
            )
            for province in items
        ]

    def _placeholder(self) -> str:
        return f"Pilih provinsi ({self.page + 1}/{self.total_pages})"

    def _sync_buttons(self) -> None:
        self.prev_button.disabled = self.page <= 0
        self.next_button.disabled = self.page >= self.total_pages - 1

    async def _on_select(self, interaction: discord.Interaction) -> None:
        province_name = self.select.values[0]
        province = next(
            (item for item in self.provinces if item.name == province_name),
            None,
        )
        if province is None:
            await interaction.response.send_message(
                "Provinsi tidak ditemukan.",
                ephemeral=True,
            )
            return

        new_view = SholatCityView(
            cog=self.cog,
            author_id=self.author_id,
            province=province,
            province_page=self.page,
        )
        await self.switch_to(
            interaction,
            new_view,
            content=(
                "Pilih kabupaten/kota di "
                f"{utils.format_location_name(province.name)}:"
            ),
        )

    async def _refresh(self, interaction: discord.Interaction) -> None:
        self.select.options = self._build_options()
        self.select.placeholder = self._placeholder()
        self._sync_buttons()
        await interaction.response.edit_message(view=self)

    async def _on_prev(self, interaction: discord.Interaction) -> None:
        self.page = max(0, self.page - 1)
        await self._refresh(interaction)

    async def _on_next(self, interaction: discord.Interaction) -> None:
        self.page = min(self.total_pages - 1, self.page + 1)
        await self._refresh(interaction)


class SholatCityView(SholatView):
    """Pilih kabupaten/kota dalam provinsi terpilih."""

    def __init__(
        self,
        *,
        cog: Sholat,
        author_id: int,
        province: utils.SholatProvince,
        page: int = 0,
        province_page: int = 0,
    ) -> None:
        super().__init__(cog=cog, author_id=author_id)
        self.province = province
        self.page = page
        self.province_page = province_page
        self.total_pages = 1
        self.cities_by_id = {city.id: city for city in province.cities}

        options = self._build_options()
        self.select = discord.ui.Select(
            placeholder=self._placeholder(),
            min_values=1,
            max_values=1,
            options=options,
        )
        self.select.callback = self._on_select
        self.add_item(self.select)

        self.prev_button = discord.ui.Button(
            label="Sebelumnya",
            style=discord.ButtonStyle.secondary,
        )
        self.prev_button.callback = self._on_prev
        self.add_item(self.prev_button)

        self.next_button = discord.ui.Button(
            label="Berikutnya",
            style=discord.ButtonStyle.secondary,
        )
        self.next_button.callback = self._on_next
        self.add_item(self.next_button)

        self.back_button = discord.ui.Button(
            label="Kembali ke provinsi",
            style=discord.ButtonStyle.secondary,
        )
        self.back_button.callback = self._on_back
        self.add_item(self.back_button)
        self._sync_buttons()

    def _build_options(self) -> list[discord.SelectOption]:
        items, total_pages, self.page = utils.paginate(
            self.province.cities,
            self.page,
            config.SHOLAT_PAGE_SIZE,
        )
        self.total_pages = total_pages
        return [
            discord.SelectOption(
                label=utils.format_location_name(city.name)[:100],
                value=city.id,
            )
            for city in items
        ]

    def _placeholder(self) -> str:
        province_name = utils.format_location_name(self.province.name)
        return f"Pilih kota di {province_name} ({self.page + 1}/{self.total_pages})"

    def _sync_buttons(self) -> None:
        self.prev_button.disabled = self.page <= 0
        self.next_button.disabled = self.page >= self.total_pages - 1

    async def _on_select(self, interaction: discord.Interaction) -> None:
        city = self.cities_by_id.get(self.select.values[0])
        if city is None:
            await interaction.response.send_message(
                "Kota tidak ditemukan.",
                ephemeral=True,
            )
            return

        if not interaction.response.is_done():
            await interaction.response.defer()

        day = self.cog.today()
        try:
            schedule = await self.cog.get_schedule(city, day)
        except SholatRateLimited as exc:
            retry = (
                f" dalam {exc.retry_after} detik"
                if exc.retry_after
                else ""
            )
            error = (
                "API jadwal sholat sedang membatasi permintaan"
                f"{retry}. Coba lagi nanti."
            )
        except SholatUnavailable:
            error = (
                "Maaf, jadwal sholat untuk "
                f"{utils.format_location_name(city.name)} "
                "sedang tidak tersedia."
            )
        except Exception:
            log.exception(
                "Kesalahan tak terduga saat mengambil jadwal sholat %s",
                city.name,
            )
            error = "Maaf, terjadi kesalahan saat mengambil jadwal sholat."
        else:
            embed = self.cog.build_schedule_embed(schedule, day)
            self.select.placeholder = (
                "Pilih kota lain di "
                f"{utils.format_location_name(self.province.name)}"
            )
            await interaction.edit_original_response(
                content=None,
                embed=embed,
                view=self,
            )
            return

        await interaction.edit_original_response(
            content=error,
            embed=None,
            view=self,
        )

    async def _refresh(self, interaction: discord.Interaction) -> None:
        self.select.options = self._build_options()
        self.select.placeholder = self._placeholder()
        self._sync_buttons()
        await interaction.response.edit_message(view=self)

    async def _on_prev(self, interaction: discord.Interaction) -> None:
        self.page = max(0, self.page - 1)
        await self._refresh(interaction)

    async def _on_next(self, interaction: discord.Interaction) -> None:
        self.page = min(self.total_pages - 1, self.page + 1)
        await self._refresh(interaction)

    async def _on_back(self, interaction: discord.Interaction) -> None:
        new_view = SholatProvinceView(
            cog=self.cog,
            author_id=self.author_id,
            page=self.province_page,
        )
        await self.switch_to(
            interaction,
            new_view,
            content="Pilih provinsi untuk melihat jadwal sholat:",
        )


async def setup(client: commands.Bot) -> None:
    await client.add_cog(Sholat(client))
