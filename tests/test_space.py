"""Tests for the shared shell: one real PTY shell behind a Unix socket."""

from __future__ import annotations

import asyncio
import os
import stat
import tempfile
from pathlib import Path

import pytest

from pulse.space import (
    SpaceBroker,
    SpaceClient,
    default_shell,
    default_socket_path,
)


class _Collector:
    def __init__(self) -> None:
        self.data = bytearray()

    def __call__(self, chunk: bytes) -> None:
        self.data.extend(chunk)


async def _wait_for(predicate, *, timeout: float = 5.0, label: str = "condition") -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"timed out waiting for {label}")


async def _start_room(tmp_path: Path, shell: str = "/bin/sh"):
    path = str(tmp_path / "space.sock")
    broker = SpaceBroker(path, str(tmp_path), shell)
    task = asyncio.create_task(
        broker.serve(idle_timeout=5.0, handle_signals=False)
    )
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 5.0
    while not os.path.exists(path):
        if task.done():
            await task
        if loop.time() >= deadline:
            raise AssertionError("broker socket did not appear")
        await asyncio.sleep(0.01)
    return broker, task, path


async def _finish(broker: SpaceBroker, task: asyncio.Task, *clients: SpaceClient) -> None:
    for client in clients:
        await client.close()
    if not task.done():
        broker.request_stop()
    try:
        await asyncio.wait_for(task, timeout=6.0)
    except Exception:
        pass


def _isolate_home(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("ENV", raising=False)
    monkeypatch.delenv("BASH_ENV", raising=False)


def test_space_shares_one_real_shell_with_late_replay(monkeypatch, tmp_path) -> None:
    _isolate_home(monkeypatch, tmp_path)
    sub = tmp_path / "sub"
    sub.mkdir()

    async def scenario() -> None:
        broker, task, path = await _start_room(tmp_path)
        omar_out = _Collector()
        zineb_out = _Collector()
        omar = SpaceClient("omar", on_output=omar_out)
        zineb = SpaceClient("zineb", on_output=zineb_out)
        try:
            await omar.connect(path, cols=100, rows=30, term="xterm-256color")
            omar.send_input(b"echo FIRST_$((5+5))\n")
            await _wait_for(
                lambda: b"FIRST_10" in omar_out.data, label="first command"
            )

            # A late attachment sees recent output from the same shell.
            await zineb.connect(path, cols=80, rows=24, term="xterm-256color")
            await _wait_for(
                lambda: b"FIRST_10" in zineb_out.data, label="late replay"
            )

            zineb.send_input(b"echo SECOND_$((6+6))\n")
            await _wait_for(
                lambda: b"SECOND_12" in omar_out.data
                and b"SECOND_12" in zineb_out.data,
                label="both clients see output",
            )

            # cwd, environment and stdin all belong to the one shell process.
            omar.send_input(b"cd sub && echo CD_$((7+7))\n")
            await _wait_for(
                lambda: b"CD_14" in omar_out.data and b"CD_14" in zineb_out.data,
                label="shared cd",
            )
            zineb.send_input(b'printf "CWD=%s\\n" "$PWD"\n')
            await _wait_for(
                lambda: str(sub).encode() in omar_out.data
                and str(sub).encode() in zineb_out.data,
                label="shared pwd",
            )

            omar.send_input(b"export SPACE_ENV=shared123; echo ENV_SET\n")
            await _wait_for(
                lambda: b"ENV_SET" in omar_out.data
                and b"ENV_SET" in zineb_out.data,
                label="shared export",
            )
            zineb.send_input(b"echo ENV_VALUE=$SPACE_ENV\n")
            await _wait_for(
                lambda: b"ENV_VALUE=shared123" in omar_out.data
                and b"ENV_VALUE=shared123" in zineb_out.data,
                label="environment persisted",
            )

            zineb.send_input(b'printf "ASK: "; read ANSWER; echo "ANSWER=$ANSWER"\n')
            await _wait_for(
                lambda: b"ASK: " in omar_out.data and b"ASK: " in zineb_out.data,
                label="interactive prompt",
            )
            omar.send_input(b"typed-through-stdin\n")
            await _wait_for(
                lambda: b"ANSWER=typed-through-stdin" in omar_out.data
                and b"ANSWER=typed-through-stdin" in zineb_out.data,
                label="shared stdin",
            )

            # One person leaving does not end the room for the other.
            await omar.close()
            zineb.send_input(b"echo STILL_$((20+3))\n")
            await _wait_for(
                lambda: b"STILL_23" in zineb_out.data, label="shell after leave"
            )
            assert not task.done()

            await zineb.close()
            await asyncio.wait_for(task, timeout=6.0)
            assert not os.path.exists(path)
            assert not os.path.exists(path + ".lock")
            assert broker._shell_reaped is True
            assert broker._master_fd is None
        finally:
            await _finish(broker, task, omar, zineb)

    asyncio.run(scenario())


def test_space_terminal_size_is_the_smallest_attachment(monkeypatch, tmp_path) -> None:
    _isolate_home(monkeypatch, tmp_path)

    async def scenario() -> None:
        broker, task, path = await _start_room(tmp_path)
        wide_out = _Collector()
        narrow_out = _Collector()
        wide = SpaceClient("omar", on_output=wide_out)
        narrow = SpaceClient("zineb", on_output=narrow_out)
        try:
            await wide.connect(path, cols=110, rows=35, term="xterm-256color")
            await narrow.connect(path, cols=90, rows=25, term="xterm-256color")
            await _wait_for(
                lambda: broker._winsize == (90, 25), label="minimum size"
            )
            wide.send_input(b"stty size\n")
            await _wait_for(
                lambda: b"25 90" in wide_out.data
                and b"25 90" in narrow_out.data,
                label="shell sees minimum size",
            )

            narrow.resize(70, 20)
            await _wait_for(
                lambda: broker._winsize == (70, 20), label="smaller resize"
            )
            await narrow.close()
            await _wait_for(
                lambda: broker._winsize == (110, 35), label="size after leave"
            )
            wide.send_input(b"stty size\n")
            await _wait_for(
                lambda: b"35 110" in wide_out.data,
                label="remaining shell resized",
            )
        finally:
            await _finish(broker, task, wide, narrow)

    asyncio.run(scenario())


def test_space_duplicate_name_is_rejected(monkeypatch, tmp_path) -> None:
    _isolate_home(monkeypatch, tmp_path)

    async def scenario() -> None:
        broker, task, path = await _start_room(tmp_path)
        omar_out = _Collector()
        omar = SpaceClient("omar", on_output=omar_out)
        duplicate = SpaceClient("omar")
        zineb = SpaceClient("zineb", on_output=_Collector())
        try:
            await omar.connect(path, cols=90, rows=25, term="xterm-256color")
            with pytest.raises(ConnectionError, match="already in use"):
                await duplicate.connect(path)
            omar.send_input(b"echo ALIVE_$((1+1))\n")
            await _wait_for(
                lambda: b"ALIVE_2" in omar_out.data,
                label="original attachment survives refusal",
            )
            await zineb.connect(path, cols=90, rows=25, term="xterm-256color")
            assert not task.done()
        finally:
            await _finish(broker, task, omar, duplicate, zineb)

    asyncio.run(scenario())


def test_space_ctrl_c_interrupts_the_shared_foreground_job(monkeypatch, tmp_path) -> None:
    _isolate_home(monkeypatch, tmp_path)

    async def scenario() -> None:
        broker, task, path = await _start_room(tmp_path)
        output = _Collector()
        client = SpaceClient("omar", on_output=output)
        try:
            await client.connect(path, cols=90, rows=25, term="xterm-256color")
            client.send_input(b"sleep 10\n")
            await _wait_for(lambda: b"sleep 10" in output.data, label="sleep echo")
            await asyncio.sleep(0.2)
            client.send_input(b"\x03")
            await asyncio.sleep(0.15)
            client.send_input(b'echo AFTER_$((40+2))\n')
            await _wait_for(
                lambda: b"AFTER_42" in output.data,
                timeout=3.0,
                label="Ctrl+C interrupt",
            )
        finally:
            await _finish(broker, task, client)

    asyncio.run(scenario())


def test_space_shell_exit_ends_room_and_returns_status(monkeypatch, tmp_path) -> None:
    _isolate_home(monkeypatch, tmp_path)

    async def scenario() -> None:
        broker, task, path = await _start_room(tmp_path)
        output = _Collector()
        client = SpaceClient("omar", on_output=output)
        try:
            await client.connect(path, cols=90, rows=25, term="xterm-256color")
            client.send_input(b"echo BYE_MARKER; exit 7\n")
            code = await asyncio.wait_for(client.wait_closed(), timeout=5.0)
            assert code == 7
            assert b"BYE_MARKER" in output.data
            await asyncio.wait_for(task, timeout=6.0)
            assert not os.path.exists(path)
            assert not os.path.exists(path + ".lock")
            assert broker._shell_reaped is True
        finally:
            await _finish(broker, task, client)

    asyncio.run(scenario())


def test_space_shell_exit_ends_room_with_background_job(
    monkeypatch, tmp_path
) -> None:
    _isolate_home(monkeypatch, tmp_path)
    pid_file = tmp_path / "bg.pid"

    def alive(pid: int) -> bool:
        try:
            with open(f"/proc/{pid}/stat", "r", encoding="ascii", errors="replace") as f:
                text = f.read()
        except OSError:
            return False
        closing = text.rfind(")")
        if closing != -1 and text[closing + 2 : closing + 3] == "Z":
            return False
        return True

    async def scenario() -> None:
        broker, task, path = await _start_room(tmp_path)
        output = _Collector()
        client = SpaceClient("omar", on_output=output)
        pid: int | None = None
        try:
            await client.connect(path, cols=90, rows=25, term="xterm-256color")
            client.send_input(
                f"sleep 30 & echo $! > {pid_file}; exit 4\n".encode()
            )
            code = await asyncio.wait_for(client.wait_closed(), timeout=5.0)
            assert code == 4
            await asyncio.wait_for(task, timeout=6.0)
            assert not os.path.exists(path)
            assert not os.path.exists(path + ".lock")
            assert broker._shell_reaped is True
            assert broker._master_fd is None
            pid = int(pid_file.read_text().strip())
            await _wait_for(
                lambda: not alive(pid), timeout=3.0, label="background job ends"
            )
        finally:
            if pid is not None and alive(pid):
                try:
                    os.kill(pid, 9)
                except OSError:
                    pass
            await _finish(broker, task, client)

    asyncio.run(scenario())


def test_space_idle_room_cleans_up(tmp_path) -> None:
    async def scenario() -> None:
        path = str(tmp_path / "space.sock")
        broker = SpaceBroker(path, str(tmp_path), "/bin/sh")
        task = asyncio.create_task(
            broker.serve(idle_timeout=0.15, handle_signals=False)
        )
        await asyncio.wait_for(task, timeout=3.0)
        assert not os.path.exists(path)
        assert not os.path.exists(path + ".lock")
        assert broker._shell_pgid is None
        assert broker._master_fd is None

    asyncio.run(scenario())


def test_space_socket_paths_and_shell_choice(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("PULSE_SPACE_SOCKET", "/tmp/custom-pulse.sock")
    assert default_socket_path() == "/tmp/custom-pulse.sock"
    monkeypatch.delenv("PULSE_SPACE_SOCKET")

    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1234")
    assert default_socket_path().endswith(f"pulse-space-{os.getuid()}.sock")

    monkeypatch.delenv("XDG_RUNTIME_DIR")
    import pulse.space as space_module

    monkeypatch.setattr(
        space_module.tempfile, "gettempdir", lambda: str(tmp_path)
    )
    fallback = default_socket_path()
    directory = tmp_path / f"pulse-space-{os.getuid()}"
    assert fallback == str(directory / "space.sock")
    info = os.stat(directory)
    assert stat.S_ISDIR(info.st_mode)
    assert stat.S_IMODE(info.st_mode) & 0o077 == 0

    monkeypatch.setenv("PULSE_SPACE_SHELL", "/bin/sh")
    assert default_shell() == "/bin/sh"
    monkeypatch.setenv("PULSE_SPACE_SHELL", "/does/not/exist")
    chosen = default_shell()
    assert os.path.isabs(chosen)
    assert os.access(chosen, os.X_OK)
