"""Test untuk helper command `help` di `utils.py` dan `cogs/help.py`."""

from types import SimpleNamespace

import pytest

import config
import utils
from cogs.help import Help


def _entry(name: str, **overrides) -> utils.HelpEntry:
    data = {
        "name": name,
        "description": f"Deskripsi {name}",
        "usage": f">{name}",
        "aliases": (),
        "category": "Umum",
        "is_nsfw": False,
    }
    data.update(overrides)
    return utils.HelpEntry(**data)


def _command(**overrides) -> SimpleNamespace:
    data = {
        "name": "quote",
        "hidden": False,
        "enabled": True,
        "cog_name": "Fun",
        "short_doc": "Menampilkan quote random",
        "signature": "",
        "aliases": ["qo"],
    }
    data.update(overrides)
    return SimpleNamespace(**data)


class _FakeClient:
    def __init__(self, commands) -> None:
        self.commands = commands


def test_group_help_entries_orders_categories_and_names() -> None:
    entries = (
        _entry("sholat", category="Jadwal Sholat"),
        _entry("cat", category="Hiburan"),
        _entry("quote", category="Hiburan"),
        _entry("ping", category="Umum"),
    )

    groups = utils.group_help_entries(entries, config.HELP_CATEGORY_ORDER)

    assert [group.category for group in groups] == [
        "Umum",
        "Hiburan",
        "Jadwal Sholat",
    ]
    assert [entry.name for entry in groups[1].entries] == ["cat", "quote"]
    assert [entry.name for entry in groups[2].entries] == ["sholat"]


def test_group_help_entries_appends_unknown_category() -> None:
    entries = (_entry("game", category="Lain"), _entry("ping", category="Umum"))

    groups = utils.group_help_entries(entries, ("Umum",))

    assert [group.category for group in groups] == ["Umum", "Lain"]


def test_build_help_pages_splits_categories_at_page_size() -> None:
    entries = tuple(_entry(f"cmd{index}") for index in range(30))
    groups = (utils.HelpGroup(category="Umum", entries=entries),)

    pages = utils.build_help_pages(groups, page_size=25)

    assert len(pages) == 2
    assert [len(page.entries) for page in pages] == [25, 5]
    assert [(page.part, page.parts) for page in pages] == [(1, 2), (2, 2)]


def test_build_help_pages_keeps_categories_separate() -> None:
    groups = (
        utils.HelpGroup("Umum", (_entry("ping"),)),
        utils.HelpGroup("Hiburan", (_entry("cat"),)),
    )

    pages = utils.build_help_pages(groups, page_size=25)

    assert [page.category for page in pages] == ["Umum", "Hiburan"]
    assert all(page.parts == 1 for page in pages)


def test_build_help_pages_rejects_non_positive_size() -> None:
    with pytest.raises(ValueError):
        utils.build_help_pages((), page_size=0)


def test_build_help_pages_never_exceeds_discord_field_limit() -> None:
    entries = tuple(_entry(f"cmd{index}") for index in range(60))
    groups = (utils.HelpGroup(category="Umum", entries=entries),)

    pages = utils.build_help_pages(groups, page_size=config.HELP_PAGE_SIZE)

    assert all(0 < len(page.entries) <= 25 for page in pages)
    assert sum(len(page.entries) for page in pages) == 60


def test_resolve_help_entry_matches_name_alias_and_prefix() -> None:
    entries = (_entry("quote", aliases=("qo",)), _entry("cat"))

    assert utils.resolve_help_entry("quote", entries)[0] == entries[0]
    assert utils.resolve_help_entry("QO", entries)[0] == entries[0]
    assert (
        utils.resolve_help_entry(">quote", entries, prefixes=(">",))[0]
        == entries[0]
    )
    assert utils.resolve_help_entry(" Qo ", entries)[0] == entries[0]


def test_resolve_help_entry_suggests_close_match() -> None:
    entries = (_entry("quote"), _entry("cat"), _entry("sholat"))

    entry, suggestions = utils.resolve_help_entry("qoute", entries)

    assert entry is None
    assert suggestions == ("quote",)


def test_resolve_help_entry_returns_no_suggestion_for_unknown() -> None:
    entry, suggestions = utils.resolve_help_entry("zzzzzz", (_entry("quote"),))

    assert entry is None
    assert suggestions == ()


def test_resolve_help_entry_handles_empty_query() -> None:
    assert utils.resolve_help_entry("   ", (_entry("quote"),)) == (None, ())


def test_truncate_text_respects_limit() -> None:
    assert utils.truncate_text("abc", 3) == "abc"
    assert utils.truncate_text("abcdef", 4) == "abc…"

    with pytest.raises(ValueError):
        utils.truncate_text("abc", 0)


def test_format_aliases_and_usage() -> None:
    assert utils.format_aliases(">", ("qo", "q")) == "`>qo`, `>q`"
    assert utils.format_aliases(">", ()) == "—"
    assert utils.format_command_usage(">", "quote") == ">quote"
    assert utils.format_command_usage(">", "help", "[name]") == ">help [name]"


def test_build_entries_maps_categories_aliases_and_nsfw() -> None:
    cog = Help(
        _FakeClient(
            [
                _command(),
                _command(
                    name="nh",
                    cog_name="Nsfw",
                    aliases=[],
                    short_doc="Link NSFW",
                ),
                _command(name="ping", cog_name=None, aliases=[]),
                _command(name="hidden", hidden=True),
                _command(name="off", enabled=False),
            ]
        )
    )

    entries = {entry.name: entry for entry in cog.build_entries(">")}

    assert set(entries) == {"quote", "nh", "ping"}
    assert entries["quote"].category == "Hiburan"
    assert entries["quote"].aliases == ("qo",)
    assert entries["quote"].usage == ">quote"
    assert entries["nh"].is_nsfw is True
    assert entries["nh"].label == ">nh (NSFW)"
    assert entries["ping"].category == "Umum"


def test_build_entries_falls_back_to_default_description() -> None:
    cog = Help(_FakeClient([_command(short_doc="")]))

    assert cog.build_entries(">")[0].description == "Tidak ada deskripsi"


def test_config_help_page_size_fits_discord_field_limit() -> None:
    assert 1 <= config.HELP_PAGE_SIZE <= 25
    assert config.HELP_CATEGORY_ORDER[-1] == "Musik"
    assert config.HELP_CATEGORY_NAMES["Fun"] == "Hiburan"
    assert config.HELP_CATEGORY_NAMES["Music"] == "Musik"
