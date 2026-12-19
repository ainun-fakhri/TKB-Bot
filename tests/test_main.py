"""Test offline untuk event handler di `main.py`."""

import asyncio

from discord.ext import commands

import main


class _FakeContext:
    def __init__(self) -> None:
        self.messages: list[str] = []

    async def send(self, message: str) -> None:
        self.messages.append(message)


def test_on_command_error_ignores_command_not_found() -> None:
    ctx = _FakeContext()

    asyncio.run(main.on_command_error(ctx, commands.CommandNotFound()))

    assert ctx.messages == []


def test_on_command_error_reports_cooldown() -> None:
    ctx = _FakeContext()
    error = commands.CommandOnCooldown(
        commands.Cooldown(1, 10.0),
        2.5,
        commands.BucketType.user,
    )

    asyncio.run(main.on_command_error(ctx, error))

    assert ctx.messages == ["Coba lagi dalam 2.5 detik."]


def test_on_command_error_sends_generic_fallback() -> None:
    ctx = _FakeContext()

    asyncio.run(main.on_command_error(ctx, RuntimeError("boom")))

    assert ctx.messages == ["Terjadi kesalahan saat menjalankan command."]
