"""Test regresi package cogs.music dan loader package cog di main.py."""

import asyncio

import config
from cogs.music import Music
import main


def test_main_load_supports_modules_packages_and_skips_private(
    tmp_path, monkeypatch
) -> None:
    cogs_dir = tmp_path / "cogs"
    cogs_dir.mkdir()
    (cogs_dir / "alpha.py").write_text("")
    (cogs_dir / "beta").mkdir()
    (cogs_dir / "beta" / "__init__.py").write_text("")
    (cogs_dir / "_hidden.py").write_text("")
    (cogs_dir / "_hidden_pkg").mkdir()
    (cogs_dir / "_hidden_pkg" / "__init__.py").write_text("")
    (cogs_dir / "no_init").mkdir()
    (cogs_dir / "notes.txt").write_text("")

    loaded: list[str] = []

    class _FakeClient:
        async def load_extension(self, name: str) -> None:
            loaded.append(name)

    monkeypatch.setattr(main, "BASE_DIR", tmp_path)
    monkeypatch.setattr(main, "client", _FakeClient())

    asyncio.run(main.load())

    assert loaded == ["cogs.alpha", "cogs.beta"]


def test_music_cog_registers_commands_aliases_and_listener() -> None:
    cog = Music(client=None)  # type: ignore[arg-type]

    commands = {
        command.name: sorted(command.aliases)
        for command in cog.get_commands()
    }
    assert commands == {
        "autoplay": ["ap"],
        "forceskip": ["fs"],
        "join": [],
        "leave": [],
        "nowplaying": ["np"],
        "pause": [],
        "play": ["p"],
        "queue": ["q"],
        "remove": [],
        "resume": [],
        "shuffle": [],
        "skip": [],
        "stop": [],
        "volume": ["vol"],
    }
    assert "on_voice_state_update" in {
        name for name, _ in cog.__cog_listeners__
    }
    assert Music.__cog_name__ == "Music"
    assert config.HELP_CATEGORY_NAMES[Music.__cog_name__] == "Musik"
