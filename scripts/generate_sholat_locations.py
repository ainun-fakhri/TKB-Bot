"""Buat ulang data lokasi jadwal sholat dari API myQuran v3.

Script ini hanya alat bantu pengembangan dan tidak dipakai saat bot berjalan.
Jalankan setelah data kabupaten/kota di API berubah:

    python3 scripts/generate_sholat_locations.py

Sumber:
- https://api.myquran.com/v3/sholat/kabkota/semua
- https://github.com/yusufsyaifudin/wilayah-indonesia
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_PATH = ROOT / "data" / "sholat_locations.json"

CITIES_URL = "https://api.myquran.com/v3/sholat/kabkota/semua"
REGENCIES_URL = (
    "https://raw.githubusercontent.com/yusufsyaifudin/wilayah-indonesia/"
    "master/data/list_of_area/regencies.json"
)
PROVINCES_URL = (
    "https://raw.githubusercontent.com/yusufsyaifudin/wilayah-indonesia/"
    "master/data/list_of_area/provinces.json"
)

# Nama di myQuran yang tidak sama dengan dataset wilayah.
PROVINCE_OVERRIDES = {
    "PULAU TAMBELAN KAB. BINTAN": "KEPULAUAN RIAU",
    "PEKAJANG KAB. LINGGA": "KEPULAUAN RIAU",
    "PULAU SERASAN KAB. NATUNA": "KEPULAUAN RIAU",
    "PULAU MIDAI KAB. NATUNA": "KEPULAUAN RIAU",
    "PULAU LAUT KAB. NATUNA": "KEPULAUAN RIAU",
    "KOTA JAKARTA": "DKI JAKARTA",
    "KAB. BANJAR": "KALIMANTAN SELATAN",
    "KOTA BANJAR": "JAWA BARAT",
    "KAB. KOTABARU": "KALIMANTAN SELATAN",
    "KAB. MAHAKAM ULU": "KALIMANTAN TIMUR",
    "KAB. PAHUWATO": "GORONTALO",
    "KAB. KEPULAUAN SIAU TAGULANDANG BIARO": "SULAWESI UTARA",
    "KOTA SOFIFI": "MALUKU UTARA",
    "KAB. YAPEN WAROPEN": "PAPUA",
}

# Provinsi baru hasil pemekaran yang belum ada di dataset lama.
PAPUA_SELATAN = {
    "KAB. ASMAT",
    "KAB. BOVEN DIGOEL",
    "KAB. MAPPI",
    "KAB. MERAUKE",
}
PAPUA_TENGAH = {
    "KAB. DEIYAI",
    "KAB. DOGIYAI",
    "KAB. INTAN JAYA",
    "KAB. MIMIKA",
    "KAB. NABIRE",
    "KAB. PANIAI",
    "KAB. PUNCAK",
    "KAB. PUNCAK JAYA",
}
PAPUA_PEGUNUNGAN = {
    "KAB. JAYAWIJAYA",
    "KAB. LANNY JAYA",
    "KAB. MAMBERAMO TENGAH",
    "KAB. NDUGA",
    "KAB. PEGUNUNGAN BINTANG",
    "KAB. TOLIKARA",
    "KAB. YAHUKIMO",
    "KAB. YALIMO",
}
PAPUA_BARAT_DAYA = {
    "KAB. MAYBRAT",
    "KAB. RAJA AMPAT",
    "KAB. SORONG",
    "KAB. SORONG SELATAN",
    "KAB. TAMBRAUW",
    "KOTA SORONG",
}


def fetch_json(url: str) -> object:
    request = Request(url, headers={"User-Agent": "TKB-Bot location generator"})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def normalize_name(value: str) -> str:
    value = value.upper().strip()
    value = re.sub(r"\bKABUPATEN\b", "", value)
    value = re.sub(r"\bKAB\.?\b", "", value)
    value = re.sub(r"\bKOTA ADMINISTRASI\b", "", value)
    value = re.sub(r"\bKOTA\b", "", value)
    return re.sub(r"[^A-Z]", "", value)


def build_province_index(provinces: list[dict], regencies: list[dict]) -> dict[str, str]:
    province_names = {
        province["id"]: province["name"] for province in provinces
    }
    index: dict[str, set[str]] = {}
    for regency in regencies:
        province = province_names.get(regency["province_id"])
        if province:
            index.setdefault(normalize_name(regency["name"]), set()).add(province)
    return {
        name: next(iter(values))
        for name, values in index.items()
        if len(values) == 1
    }


def resolve_province(
    city_name: str,
    province_index: dict[str, str],
) -> str:
    province = PROVINCE_OVERRIDES.get(city_name)
    if province is None:
        province = province_index.get(normalize_name(city_name))

    if province == "PAPUA":
        if city_name in PAPUA_SELATAN:
            return "PAPUA SELATAN"
        if city_name in PAPUA_TENGAH:
            return "PAPUA TENGAH"
        if city_name in PAPUA_PEGUNUNGAN:
            return "PAPUA PEGUNUNGAN"
    if province == "PAPUA BARAT" and city_name in PAPUA_BARAT_DAYA:
        return "PAPUA BARAT DAYA"
    return province


def main() -> None:
    cities_payload = fetch_json(CITIES_URL)
    if not isinstance(cities_payload, dict) or cities_payload.get("status") is not True:
        raise SystemExit("response daftar kota tidak valid")

    regencies = fetch_json(REGENCIES_URL)
    provinces = fetch_json(PROVINCES_URL)
    if not isinstance(regencies, list) or not isinstance(provinces, list):
        raise SystemExit("response dataset wilayah tidak valid")

    province_index = build_province_index(provinces, regencies)
    grouped: dict[str, list[dict[str, str]]] = {}
    unresolved: list[str] = []

    for city in cities_payload["data"]:
        city_name = city["lokasi"]
        province = resolve_province(city_name, province_index)
        if province is None:
            unresolved.append(city_name)
            continue
        grouped.setdefault(province, []).append(
            {"id": city["id"], "name": city_name},
        )

    if unresolved:
        raise SystemExit(
            "kota tanpa provinsi:\n" + "\n".join(sorted(unresolved)),
        )

    total_cities = sum(len(items) for items in grouped.values())
    if len(grouped) != 38 or total_cities != 517:
        raise SystemExit(
            f"hasil tidak sesuai: {len(grouped)} provinsi, {total_cities} kota"
        )

    output = {
        "source": CITIES_URL,
        "generated_at": date.today().isoformat(),
        "provinces": [
            {
                "name": province,
                "cities": sorted(cities, key=lambda item: item["name"]),
            }
            for province, cities in sorted(grouped.items())
        ],
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(output, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Ditulis: {OUTPUT_PATH}")
    print(f"{len(grouped)} provinsi, {total_cities} kota")


if __name__ == "__main__":
    main()
