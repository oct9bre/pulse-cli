"""Command line entry point for pulse-cli."""

from __future__ import annotations

import asyncio
import contextlib
import getpass
import os
import signal
import socket
import subprocess
import sys
import termios
import time
import tty
from pathlib import Path

import typer
from rich.console import Console

from . import __version__
from .note import NoteError, load_note, save_note
from .session import PulseServer, PulseSession, clean_name
from .space import SpaceClient, default_shell, default_socket_path
from .tui import PulseApp

DEFAULT_PORT = 4747
HELP = {"help_option_names": ["-h", "--help"]}
error_console = Console(stderr=True, highlight=False, soft_wrap=True)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"pulse {__version__}")
        raise typer.Exit()


def _default_name() -> str:
    try:
        name = getpass.getuser()
    except (KeyError, OSError, ImportError):
        name = "writer"
    return name or "writer"


def _lan_ip() -> str:
    """Best-effort LAN address to print on the host's invite line."""
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = str(info[4][0])
            if not address.startswith("127."):
                return address
    except OSError:
        pass
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))
        address = str(probe.getsockname()[0])
        if not address.startswith("127."):
            return address
    except OSError:
        pass
    finally:
        probe.close()
    return "127.0.0.1"


def parse_address(address: str) -> tuple[str, int]:
    """Parse HOST or HOST:PORT."""
    text = address.strip()
    if not text:
        raise ValueError("address is empty")
    if any(character.isspace() for character in text):
        raise ValueError("address cannot contain spaces")
    if ":" in text:
        host, raw_port = text.rsplit(":", 1)
        if not host or not raw_port.isdigit():
            raise ValueError("use HOST or HOST:PORT, for example 192.168.1.20:4747")
        port = int(raw_port)
        if not 1 <= port <= 65535:
            raise ValueError("port must be between 1 and 65535")
        return host, port
    return text, DEFAULT_PORT


def _require_tty(what: str = "shared terminal page") -> None:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        error_console.print(
            f"pulse: error: pulse opens a {what} and needs an "
            "interactive terminal",
            style="red",
        )
        raise typer.Exit(1)


def _socket_alive(path: str) -> bool:
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    probe.settimeout(0.2)
    try:
        probe.connect(path)
        return True
    except OSError:
        return False
    finally:
        probe.close()


def _ensure_broker_sync(socket_path: str, cwd: str, shell: str | None = None) -> None:
    """Start the detached shared-shell broker if none is already listening."""
    if _socket_alive(socket_path):
        return
    chosen_shell = shell or default_shell()
    try:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "pulse.broker",
                socket_path,
                cwd,
                chosen_shell,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
            env=dict(os.environ),
        )
    except OSError:
        return
    deadline = time.monotonic() + 2.5
    while time.monotonic() < deadline:
        if _socket_alive(socket_path):
            return
        if proc.poll() is not None:
            break
        time.sleep(0.03)
    if proc.poll() is not None:
        # Another starter may have won the lock and still be creating its
        # socket; give it a brief look before handing back to the retry loop.
        grace = time.monotonic() + 0.5
        while time.monotonic() < grace:
            if _socket_alive(socket_path):
                return
            time.sleep(0.03)


def _terminal_size(fd: int | None = None) -> tuple[int, int]:
    try:
        size = os.get_terminal_size(
            sys.stdout.fileno() if fd is None else fd
        )
    except OSError:
        size = os.terminal_size((80, 24))
    return max(1, int(size.columns)), max(1, int(size.lines))


def _write_all(fd: int, data: bytes) -> bool:
    view = memoryview(data)
    while view:
        try:
            written = os.write(fd, view)
        except InterruptedError:
            continue
        except OSError:
            return False
        if written <= 0:
            return False
        view = view[written:]
    return True


DETACH_BYTE = b"\x1d"  # Ctrl+]
TERMINAL_RESTORE = (
    b"\x1b[0m\x1b[?1l\x1b[?25h\x1b[?1049l\x1b[?2004l"
    b"\x1b[?1000l\x1b[?1002l\x1b[?1006l"
)


async def _pump_terminal(client: SpaceClient) -> int:
    """Put the local terminal in raw mode and relay bytes to and from the shell."""
    loop = asyncio.get_running_loop()
    stdin_fd = sys.stdin.fileno()
    stdout_fd = sys.stdout.fileno()
    old_attrs = termios.tcgetattr(stdin_fd)
    detach_event = asyncio.Event()
    detached = False
    has_winch = False
    message: str | None = None
    exit_code = 0

    def on_stdin() -> None:
        nonlocal detached
        try:
            data = os.read(stdin_fd, 65536)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            detach_event.set()
            return
        index = data.find(DETACH_BYTE)
        if index != -1:
            before = data[:index]
            if before:
                client.send_input(before)
            detached = True
            detach_event.set()
            return
        client.send_input(data)

    def on_winch() -> None:
        cols, rows = _terminal_size(stdout_fd)
        client.resize(cols, rows)

    try:
        tty.setraw(stdin_fd)
        loop.add_reader(stdin_fd, on_stdin)
        try:
            loop.add_signal_handler(signal.SIGWINCH, on_winch)
            has_winch = True
        except (NotImplementedError, RuntimeError):
            has_winch = False
        on_winch()
        closed_task = asyncio.create_task(client.wait_closed())
        detach_task = asyncio.create_task(detach_event.wait())
        try:
            await asyncio.wait(
                {closed_task, detach_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            for task in (closed_task, detach_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(
                closed_task, detach_task, return_exceptions=True
            )
        if detached:
            message = "pulse: left shared shell\r\n"
        elif client.exit_code is not None:
            exit_code = _normalize_exit_code(client.exit_code)
            if exit_code == 0:
                message = "pulse: shared shell ended\r\n"
            else:
                message = (
                    f"pulse: shared shell exited with status {exit_code}\r\n"
                )
        else:
            exit_code = 1
            reason = f": {client.last_error}" if client.last_error else ""
            message = f"pulse: shared shell connection closed{reason}\r\n"
    finally:
        loop.remove_reader(stdin_fd)
        if has_winch:
            try:
                loop.remove_signal_handler(signal.SIGWINCH)
            except (ValueError, RuntimeError, OSError):
                pass
        try:
            termios.tcsetattr(stdin_fd, termios.TCSADRAIN, old_attrs)
        except (OSError, termios.error):
            pass
        with contextlib.suppress(OSError):
            if message is None:
                _write_all(stdout_fd, TERMINAL_RESTORE)
            else:
                _write_all(
                    stdout_fd,
                    TERMINAL_RESTORE + b"\r\n" + message.encode("utf-8", "replace"),
                )
    return exit_code


def _normalize_exit_code(code: int) -> int:
    if code < 0:
        return 128 + (-code)
    return code & 0xFF


async def _run_space(socket_path: str, name: str) -> int:
    stdout_fd = sys.stdout.fileno()
    client = SpaceClient(
        name,
        on_output=lambda data: _write_all(stdout_fd, data),
    )
    cols, rows = _terminal_size(stdout_fd)
    deadline = time.monotonic() + 5.0
    while True:
        if not _socket_alive(socket_path):
            _ensure_broker_sync(socket_path, os.getcwd())
        try:
            remaining = max(0.2, min(2.0, deadline - time.monotonic()))
            await client.connect(
                socket_path,
                cols=cols,
                rows=rows,
                term=os.environ.get("TERM"),
                timeout=remaining,
            )
            break
        except ConnectionError as exc:
            reason = str(exc)
            if "already in use" in reason:
                raise
            if time.monotonic() >= deadline:
                raise
            await asyncio.sleep(0.08)
        except (OSError, TimeoutError):
            if time.monotonic() >= deadline:
                raise
            await asyncio.sleep(0.08)
    try:
        return await _pump_terminal(client)
    finally:
        await client.close()


async def _run_host(
    bind: str,
    port: int,
    name: str,
    note: Path | None = None,
) -> None:
    original = load_note(note) if note is not None else ""
    server = PulseServer(
        seed=original,
        note_name=note.name if note is not None else None,
    )
    await server.start(bind, port)
    advertise = bind
    if bind in ("0.0.0.0", "::", ""):
        advertise = _lan_ip()
    invite = f"pulse join {advertise}:{server.port}"
    local_host = "127.0.0.1" if bind in ("0.0.0.0", "::", "") else bind
    session = PulseSession(name=name)
    try:
        await session.connect(local_host, server.port)
        app = PulseApp(session, invite=invite)
        await app.run_async()
    finally:
        try:
            await session.close()
        finally:
            await server.stop()
    if note is not None:
        final = server.document.text()
        if final != original:
            save_note(note, final)


async def _run_join(host: str, port: int, name: str) -> None:
    session = PulseSession(name=name)
    try:
        await session.connect(host, port)
        app = PulseApp(session)
        await app.run_async()
    finally:
        await session.close()


app = typer.Typer(
    add_completion=False,
    context_settings=HELP,
    help="Share a terminal page or one real shell with another person.",
)


@app.callback(invoke_without_command=True)
def root(
    ctx: typer.Context,
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the version and exit.",
    ),
) -> None:
    """Pulse: an ephemeral shared page or shared shell for two people."""
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


@app.command(context_settings=HELP)
def host(
    port: int = typer.Option(
        DEFAULT_PORT,
        "--port",
        "-p",
        min=1,
        max=65535,
        help="Port to listen on (default 4747).",
    ),
    bind: str = typer.Option(
        "0.0.0.0",
        "--bind",
        help="Address to listen on (default 0.0.0.0, your local network).",
    ),
    name: str = typer.Option(
        None,
        "--name",
        "-n",
        help="Name shown beside your cursor (defaults to your OS username).",
    ),
    note: Path | None = typer.Option(
        None,
        "--note",
        metavar="FILE.md",
        help=(
            "Open this Markdown note, and save it back atomically when you "
            "quit. Only the host touches the file."
        ),
    ),
) -> None:
    """Open the page and print the command your partner runs to join."""
    _require_tty()
    chosen_note = note.expanduser() if note is not None else None
    try:
        asyncio.run(_run_host(bind, port, name or _default_name(), chosen_note))
    except NoteError as exc:
        error_console.print(f"pulse: error: {exc}", style="red")
        raise typer.Exit(1) from None
    except OSError as exc:
        reason = exc.strerror or str(exc)
        error_console.print(
            f"pulse: error: cannot open port {port}: {reason}", style="red"
        )
        raise typer.Exit(1) from None
    except KeyboardInterrupt:
        raise typer.Exit(130) from None


@app.command(context_settings=HELP)
def join(
    address: str = typer.Argument(
        ..., metavar="HOST[:PORT]", help="The address from the host's invite line."
    ),
    name: str = typer.Option(
        None,
        "--name",
        "-n",
        help="Name shown beside your cursor (defaults to your OS username).",
    ),
) -> None:
    """Join a partner's page on the same local network."""
    try:
        host_name, port = parse_address(address)
    except ValueError as exc:
        error_console.print(f"pulse: error: {exc}", style="red")
        raise typer.Exit(2) from None
    _require_tty()
    try:
        asyncio.run(_run_join(host_name, port, name or _default_name()))
    except (OSError, TimeoutError, ConnectionError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
        error_console.print(
            f"pulse: error: cannot reach {host_name}:{port}: {reason}",
            style="red",
        )
        raise typer.Exit(1) from None
    except KeyboardInterrupt:
        raise typer.Exit(130) from None


@app.command(context_settings=HELP)
def space(
    name: str | None = typer.Option(
        None,
        "--name",
        "-n",
        help=(
            "Name for this attachment (must be unique; defaults to your OS "
            "username)."
        ),
    ),
    socket_path: str | None = typer.Option(
        None,
        "--socket",
        help="Broker socket path (default: per-user runtime socket).",
    ),
) -> None:
    """Attach to the shared account's one real shell."""
    _require_tty("shared shell space")
    chosen_name = clean_name(name or _default_name())
    try:
        chosen_socket = socket_path or default_socket_path()
        exit_code = asyncio.run(_run_space(chosen_socket, chosen_name))
    except RuntimeError as exc:
        error_console.print(f"pulse: error: {exc}", style="red")
        raise typer.Exit(1) from None
    except ConnectionError as exc:
        error_console.print(
            f"pulse: error: {exc or 'cannot open shared shell space'}",
            style="red",
        )
        raise typer.Exit(1) from None
    except (TimeoutError, OSError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
        error_console.print(
            f"pulse: error: cannot open shared shell space: {reason}",
            style="red",
        )
        raise typer.Exit(1) from None
    except KeyboardInterrupt:
        raise typer.Exit(130) from None
    if exit_code:
        raise typer.Exit(exit_code)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
