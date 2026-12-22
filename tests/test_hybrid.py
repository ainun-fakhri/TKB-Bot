"""Test offline untuk migrasi slash/hybrid commands."""

import asyncio
from types import SimpleNamespace

import pytest
from discord.ext import commands

import main
from cogs.fun import Fun
from cogs.help import Help
from cogs.music import Music, Track
from cogs.music.models import MusicPlayer
from cogs.nsfw import Nsfw
from cogs.productive import Productive
from cogs.sholat import Sholat

COG_CLASSES = (Fun, Help, Sholat, Productive, Nsfw, Music)


def _cog_commands(cog_cls: type[commands.Cog]) -> list[commands.Command]:
    cog = cog_cls.__new__(cog_cls)
    return list(cog.get_commands())


def _all_commands() -> list[commands.Command]:
    ping = main.client.get_command("ping")
    assert ping is not None
    result = [ping]
    for cog_cls in COG_CLASSES:
        result.extend(_cog_commands(cog_cls))
    return result


def _text(value: object) -> str:
    return getattr(value, "message", str(value))


def test_all_commands_are_hybrid_with_app_command() -> None:
    for command in _all_commands():
        assert isinstance(command, commands.HybridCommand), (
            f"{command.qualified_name} masih Command biasa"
        )
        assert command.app_command is not None


def test_ping_registered_in_slash_tree() -> None:
    ping = main.client.get_command("ping")
    assert isinstance(ping, commands.HybridCommand)
    assert main.client.tree.get_command("ping") is not None


def test_slash_command_metadata_is_valid() -> None:
    for command in _all_commands():
        app_command = command.app_command
        assert app_command is not None
        description = _text(app_command.description)
        assert 0 < len(description) <= 100, command.qualified_name
        for parameter in app_command._params.values():
            parameter_description = _text(parameter.description)
            assert parameter_description not in ("", "…"), (
                f"{command.qualified_name}.{parameter.name} belum punya deskripsi"
            )
            assert len(parameter_description) <= 100


def test_autoplay_slash_exposes_choices() -> None:
    music = Music.__new__(Music)
    autoplay = {cmd.name: cmd for cmd in music.get_commands()}["autoplay"]
    assert autoplay.app_command is not None
    parameter = autoplay.app_command._params["action"]
    assert [choice.value for choice in parameter.choices or []] == [
        "on",
        "off",
        "status",
    ]


def test_help_slash_uses_prefix_for_command_usage() -> None:
    class _FakeClient:
        commands = [
            SimpleNamespace(
                name="quote",
                hidden=False,
                enabled=True,
                cog_name="Fun",
                short_doc="Menampilkan quote random",
                signature="",
                aliases=["qo"],
            )
        ]

    class _Context:
        interaction = object()
        prefix = "/"
        author = SimpleNamespace(id=1)

        def __init__(self) -> None:
            self.sent: list[dict] = []

        async def send(self, *args, **kwargs):
            self.sent.append(kwargs)
            return SimpleNamespace()

    async def run() -> tuple[dict, str]:
        cog = Help(_FakeClient())
        ctx = _Context()
        try:
            await cog.help.callback(cog, ctx)
            payload = ctx.sent[0]
            select = payload["view"].children[0]
            return payload, select.prefix
        finally:
            await cog.cog_unload()

    payload, view_prefix = asyncio.run(run())
    assert view_prefix == ">"
    assert "Prefix >" in payload["embed"].footer.text


def test_sync_commands_syncs_tree(monkeypatch) -> None:
    calls = []

    class _FakeTree:
        async def sync(self):
            calls.append(True)
            return [object(), object()]

    monkeypatch.setattr(main, "client", SimpleNamespace(tree=_FakeTree()))

    assert asyncio.run(main.sync_commands()) == 2
    assert calls == [True]


def test_sync_commands_does_not_crash_bot_on_failure(monkeypatch) -> None:
    class _BrokenTree:
        async def sync(self):
            raise RuntimeError("sync gagal")

    monkeypatch.setattr(main, "client", SimpleNamespace(tree=_BrokenTree()))

    assert asyncio.run(main.sync_commands()) == 0


def test_setup_hook_loads_and_syncs_commands(monkeypatch) -> None:
    calls = []

    async def fake_load() -> None:
        calls.append("load")

    async def fake_sync() -> int:
        calls.append("sync")
        return 1

    monkeypatch.setattr(main, "load", fake_load)
    monkeypatch.setattr(main, "sync_commands", fake_sync)
    monkeypatch.setattr(main.client, "_cogs_loaded", False)

    asyncio.run(main.client.setup_hook())

    assert calls == ["load", "sync"]


@pytest.mark.parametrize(
    "command_name",
    [
        "nowplaying",
        "queue",
        "shuffle",
        "volume",
        "pause",
        "resume",
        "stop",
        "skip",
    ],
)
def test_music_commands_require_guild_with_friendly_message(
    command_name: str,
) -> None:
    class _Context:
        guild = None
        channel = SimpleNamespace()
        author = SimpleNamespace(id=1)

        def __init__(self) -> None:
            self.sent: list[object] = []

        async def send(self, content=None, **kwargs) -> None:
            self.sent.append(content)

    async def run() -> list[object]:
        cog = Music(client=None)  # type: ignore[arg-type]
        ctx = _Context()
        command = getattr(cog, command_name)
        await command.callback(cog, ctx)
        return ctx.sent

    sent = asyncio.run(run())
    assert sent == ["\u274c Command musik hanya bisa dipakai di server."]


def test_join_defers_interaction_before_connecting_voice(monkeypatch) -> None:
    async def run() -> bool:
        cog = Music(client=None)  # type: ignore[arg-type]

        class _Context:
            guild = SimpleNamespace(id=1)
            channel = SimpleNamespace()
            author = SimpleNamespace(id=1)

            def __init__(self) -> None:
                self.deferred = False

            async def defer(self) -> None:
                self.deferred = True

            async def send(self, *args, **kwargs) -> None:
                pass

        async def fake_ensure_voice(ctx, player):
            return None

        monkeypatch.setattr(cog, "ensure_voice", fake_ensure_voice)
        ctx = _Context()
        await cog.join.callback(cog, ctx)
        return ctx.deferred

    assert asyncio.run(run()) is True


def test_skip_command_routes_responses_through_context(monkeypatch) -> None:
    async def run() -> tuple[list[object], list[object], object]:
        cog = Music(client=None)  # type: ignore[arg-type]
        voice_channel = SimpleNamespace(id=10, members=[])
        voice = SimpleNamespace(
            channel=voice_channel,
            is_connected=lambda: True,
            is_playing=lambda: True,
            is_paused=lambda: False,
            stop=lambda: None,
        )
        player = MusicPlayer(guild_id=1, cog=cog)
        player.voice_client = voice
        player.is_playing = True
        track = Track(title="A", requester_id=1)
        player.current = track
        cog.players[1] = player

        class _Context:
            guild = SimpleNamespace(id=1)
            channel = SimpleNamespace()
            author = SimpleNamespace(
                id=1,
                voice=SimpleNamespace(channel=voice_channel),
            )

            def __init__(self) -> None:
                self.sent: list[object] = []

            async def send(self, content=None, *, embed=None, view=None) -> None:
                self.sent.append(content if content is not None else embed)

        ctx = _Context()
        responders: list[object] = []

        async def fake_play_next(p, responder) -> None:
            responders.append(responder)

        monkeypatch.setattr(cog, "play_next", fake_play_next)
        await cog.skip.callback(cog, ctx)
        return ctx.sent, responders, ctx

    sent, responders, ctx = asyncio.run(run())
    assert any("Lagu dilewati" in str(message) for message in sent)
    assert responders == [ctx]


def test_play_command_routes_playback_through_context(monkeypatch) -> None:
    async def run() -> tuple[list[object], object]:
        cog = Music(client=None)  # type: ignore[arg-type]
        voice_channel = SimpleNamespace(id=10)
        track = Track(
            title="Lagu",
            url="https://example.com/audio",
            duration_seconds=60,
        )

        class _Context:
            guild = SimpleNamespace(id=1)
            channel = SimpleNamespace()
            author = SimpleNamespace(
                id=1,
                voice=SimpleNamespace(channel=voice_channel),
            )
            interaction = object()

            def __init__(self) -> None:
                self.deferred = False

            async def defer(self) -> None:
                self.deferred = True

            async def send(self, *args, **kwargs) -> None:
                pass

        ctx = _Context()
        responders: list[object] = []

        async def fake_ensure_voice(context, player):
            return voice_channel

        async def fake_resolve(query):
            return track

        async def fake_play_next(player, responder) -> None:
            responders.append(responder)

        monkeypatch.setattr(cog, "ensure_voice", fake_ensure_voice)
        monkeypatch.setattr(cog, "resolve_track", fake_resolve)
        monkeypatch.setattr(cog, "play_next", fake_play_next)

        await cog.play.callback(cog, ctx, query="lagu")
        return responders, ctx

    responders, ctx = asyncio.run(run())
    # Pastikan responder adalah context, bukan channel mentah, agar slash terjawab.
    assert responders == [ctx]
