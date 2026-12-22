"""End-to-end tests of the terminal app and command line."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from pulse.tui import PulseApp

ROOT = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}


def test_cli_version_and_help() -> None:
    version = subprocess.run(
        [sys.executable, "-m", "pulse.cli", "--version"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env=ENV,
    )
    assert version.returncode == 0
    from pulse import __version__

    assert version.stdout.strip() == f"pulse {__version__}"

    help_result = subprocess.run(
        [sys.executable, "-m", "pulse.cli", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env=ENV,
    )
    assert help_result.returncode == 0
    assert "host" in help_result.stdout
    assert "join" in help_result.stdout
    assert "space" in help_result.stdout

    host_help = subprocess.run(
        [sys.executable, "-m", "pulse.cli", "host", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env=ENV,
    )
    assert host_help.returncode == 0
    assert "--note" in host_help.stdout

    no_args = subprocess.run(
        [sys.executable, "-m", "pulse.cli"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env=ENV,
    )
    assert no_args.returncode == 0
    assert "host" in no_args.stdout
    assert no_args.stderr == ""


def test_cli_rejects_stdin_not_tty() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "pulse.cli", "join", "127.0.0.1"],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        env=ENV,
    )
    assert result.returncode == 1
    assert "interactive terminal" in result.stderr


def test_cli_space_rejects_stdin_not_tty() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "pulse.cli", "space", "--name", "omar"],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        env=ENV,
    )
    assert result.returncode == 1
    assert "interactive terminal" in result.stderr


def test_cli_join_reports_invalid_address() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "pulse.cli", "join", "bad:port"],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        env=ENV,
    )
    assert result.returncode == 2
    assert "HOST" in result.stderr or "port" in result.stderr


def test_tui_typing_and_veil_in_headless_pilot() -> None:
    import asyncio

    from pulse.session import PulseSession

    async def scenario() -> None:
        session = PulseSession("host", client_id="host")
        app = PulseApp(session, invite="pulse join 192.168.1.20:4747")
        async with app.run_test() as pilot:
            await pilot.press("h", "i", "enter", "y", "o")
            assert session.document.text() == "hi\nyo"
            page = app.query_one("#page").render()
            assert "hi" in str(page) and "yo" in str(page)
            status = str(app.query_one("#status").render())
            assert "host" in status
            await pilot.press("f2")
            assert session.veiled is True
            await pilot.press("f2")
            assert session.veiled is False

    asyncio.run(scenario())


def test_tui_ctrl_c_quits_cleanly() -> None:
    import asyncio

    from pulse.session import PulseSession

    async def scenario() -> None:
        session = PulseSession("host", client_id="host")
        app = PulseApp(session)
        async with app.run_test() as pilot:
            await pilot.press("ctrl+c")
            await pilot.pause()
            assert not app.is_running

    asyncio.run(scenario())
