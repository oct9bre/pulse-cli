"""One real shell shared by two terminal attachments.

The broker owns a single shell process running on a pseudo-terminal. Every
attachment writes raw keystrokes into that PTY and receives its raw output, so
both people see the same prompt, scrollback, working directory, environment
and jobs. Clients reach the broker over a per-account Unix socket.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import errno
import fcntl
import os
import pty
import pwd
import secrets
import signal
import stat
import struct
import tempfile
import termios
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .session import (
    ProtocolError,
    clean_name,
    encode_message,
    read_message,
    write_message,
)

SPACE_MAX_MESSAGE_BYTES = 4 * 1024 * 1024
MAX_OUTPUT_HISTORY_BYTES = 2 * 1024 * 1024
MAX_BROKER_WRITE_BUFFER_BYTES = 4 * 1024 * 1024
MAX_CLIENT_WRITE_BUFFER_BYTES = 4 * 1024 * 1024
MAX_PENDING_INPUT_BYTES = 1024 * 1024

# Sent to a joining terminal before replaying recent output, so the newcomer
# starts from a clean shared screen instead of whatever their local shell left.
JOIN_CLEAR = b"\x1b[0m\x1b[2J\x1b[3J\x1b[H"


def default_socket_path() -> str:
    """Return the per-user Unix socket path for the shared space broker."""
    override = os.environ.get("PULSE_SPACE_SOCKET")
    if override:
        return override
    uid = os.getuid()
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return str(Path(runtime) / f"pulse-space-{uid}.sock")
    directory = Path(tempfile.gettempdir()) / f"pulse-space-{uid}"
    try:
        directory.mkdir(mode=0o700, exist_ok=True)
        info = os.lstat(directory)
    except OSError as exc:
        raise RuntimeError(f"cannot prepare runtime directory: {exc}") from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid:
        raise RuntimeError(
            f"runtime path {directory} is not a private directory owned by you"
        )
    try:
        if info.st_mode & 0o077:
            os.chmod(directory, 0o700)
    except OSError:
        pass
    return str(directory / "space.sock")


def _usable_shell(path: object) -> str | None:
    if not isinstance(path, str) or not path or not os.path.isabs(path):
        return None
    if not os.path.isfile(path) or not os.access(path, os.X_OK):
        return None
    return path


def default_shell() -> str:
    """Choose the shared account's login shell (or PULSE_SPACE_SHELL)."""
    override = _usable_shell(os.environ.get("PULSE_SPACE_SHELL"))
    if override:
        return override
    try:
        login_shell = _usable_shell(pwd.getpwuid(os.getuid()).pw_shell)
    except KeyError:
        login_shell = None
    if login_shell:
        return login_shell
    for candidate in ("/bin/bash", "/bin/sh"):
        usable = _usable_shell(candidate)
        if usable:
            return usable
    return "/bin/sh"


def _clean_dimension(value: object, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    if value <= 0:
        return default
    return min(value, 1000)


def _clean_term(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > 64:
        return None
    if any(ord(character) < 33 or ord(character) > 126 for character in value):
        return None
    return value


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _decode_b64(value: object) -> bytes | None:
    if not isinstance(value, str):
        return None
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return None


@dataclass
class _Peer:
    peer_id: str
    name: str
    writer: asyncio.StreamWriter
    cols: int = 80
    rows: int = 24
    closed: bool = False


class SpaceBroker:
    """Owns one real shell process and multiplexes its PTY to attachments."""

    def __init__(self, socket_path: str, cwd: str, shell: str | None = None) -> None:
        self.socket_path = Path(socket_path)
        self.cwd = os.path.abspath(cwd)
        self.shell = shell or default_shell()
        self.peers: dict[str, _Peer] = {}
        self._server: asyncio.AbstractServer | None = None
        self._lock_fd: int | None = None
        self._lock_path = self.socket_path.with_name(self.socket_path.name + ".lock")
        self._sequence = 0
        self._used = False
        self._started = False
        self._stopping = False
        self._stopped = False
        self._first_join_event = asyncio.Event()
        self._shutdown_event = asyncio.Event()
        self._master_fd: int | None = None
        self._shell_pid: int | None = None
        self._shell_pgid: int | None = None
        self._shell_session: int | None = None
        self._shell_reaped = False
        self._shell_exit_code: int | None = None
        self._exit_task: asyncio.Task[Any] | None = None
        self._watch_task: asyncio.Task[Any] | None = None
        self._winsize: tuple[int, int] | None = None  # (cols, rows)
        self._history = bytearray()
        self._input_buffer = bytearray()
        self._master_write_registered = False

    # -- lifecycle ---------------------------------------------------------

    async def start(self) -> None:
        if self._started:
            return
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            lock_fd = os.open(self._lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError as exc:
            raise RuntimeError(f"cannot open broker lock: {exc}") from None
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(lock_fd)
            raise RuntimeError("another Pulse space broker is already running") from None
        except OSError as exc:
            os.close(lock_fd)
            raise RuntimeError(f"cannot lock broker socket: {exc}") from None
        self._lock_fd = lock_fd
        old_umask = os.umask(0o077)
        try:
            try:
                self.socket_path.unlink()
            except FileNotFoundError:
                pass
            self._server = await asyncio.start_unix_server(
                self._handle_client,
                path=str(self.socket_path),
                limit=SPACE_MAX_MESSAGE_BYTES,
            )
            try:
                os.chmod(self.socket_path, 0o600)
            except OSError:
                pass
        except BaseException as exc:
            if self._server is not None:
                self._server.close()
                try:
                    await self._server.wait_closed()
                except (OSError, RuntimeError):
                    pass
                self._server = None
            self._release_lock(remove_file=True)
            if isinstance(exc, OSError):
                raise RuntimeError(  # noqa: TRY004 - an OS failure, not a type error
                    f"cannot open broker socket: {exc}"
                ) from None
            raise
        finally:
            os.umask(old_umask)
        self._started = True

    def request_stop(self) -> None:
        self._shutdown_event.set()

    def _release_lock(self, *, remove_file: bool) -> None:
        fd = self._lock_fd
        self._lock_fd = None
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass
        if remove_file:
            try:
                self._lock_path.unlink()
            except OSError:
                pass

    async def serve(
        self, *, idle_timeout: float = 15.0, handle_signals: bool = True
    ) -> None:
        """Run until the room ends, or no one ever joins within idle_timeout."""
        await self.start()
        loop = asyncio.get_running_loop()
        registered: list[int] = []
        if handle_signals:
            for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
                try:
                    loop.add_signal_handler(sig, self._shutdown_event.set)
                    registered.append(sig)
                except (NotImplementedError, RuntimeError, OSError):
                    pass
        try:
            first_task = asyncio.create_task(self._first_join_event.wait())
            stop_task = asyncio.create_task(self._shutdown_event.wait())
            _done, pending = await asyncio.wait(
                {first_task, stop_task},
                timeout=idle_timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            if self._shutdown_event.is_set():
                return
            if not self._first_join_event.is_set():
                return
            await self._shutdown_event.wait()
        finally:
            for sig in registered:
                try:
                    loop.remove_signal_handler(sig)
                except (ValueError, RuntimeError, OSError):
                    pass
            await self.stop()

    async def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        self._stopping = True
        self._shutdown_event.set()
        exit_task = self._exit_task
        self._exit_task = None
        tasks = [
            task
            for task in (exit_task, self._watch_task)
            if task is not None and not task.done()
        ]
        self._watch_task = None
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        server = self._server
        self._server = None
        if server is not None:
            server.close()
            try:
                await server.wait_closed()
            except (OSError, RuntimeError):
                pass
        await self._terminate_shell()
        peers = list(self.peers.values())
        self.peers.clear()
        for peer in peers:
            try:
                await asyncio.wait_for(peer.writer.drain(), timeout=0.2)
            except (OSError, RuntimeError, TimeoutError):
                pass
        for peer in peers:
            peer.closed = True
        for peer in peers:
            try:
                peer.writer.close()
            except (OSError, RuntimeError):
                pass
        for peer in peers:
            try:
                await asyncio.wait_for(peer.writer.wait_closed(), timeout=0.2)
            except (OSError, RuntimeError, TimeoutError):
                pass
        try:
            self.socket_path.unlink()
        except OSError:
            pass
        self._release_lock(remove_file=True)
        self._history.clear()
        self._started = False

    # -- shared shell process ----------------------------------------------

    def _effective_winsize(self) -> tuple[int, int]:
        if not self.peers:
            return (80, 24)
        cols = min(max(1, peer.cols) for peer in self.peers.values())
        rows = min(max(1, peer.rows) for peer in self.peers.values())
        return (cols, rows)

    def _update_winsize(self, *, force: bool = False) -> None:
        size = self._effective_winsize()
        if not force and size == self._winsize:
            return
        self._winsize = size
        fd = self._master_fd
        if fd is None:
            return
        cols, rows = size
        try:
            fcntl.ioctl(
                fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0)
            )
        except OSError:
            pass

    def _spawn_shell(self, term: str | None) -> None:
        shell = self.shell
        cwd = self.cwd
        env = os.environ.copy()
        env["PULSE_SPACE"] = "1"
        env["SHELL"] = shell
        env["TERM"] = term or env.get("TERM") or "xterm-256color"
        cols, rows = self._effective_winsize()
        try:
            master_fd, slave_fd = pty.openpty()
            fcntl.ioctl(
                slave_fd,
                termios.TIOCSWINSZ,
                struct.pack("HHHH", rows, cols, 0, 0),
            )
        except OSError as exc:
            self._fail_shell_start(f"pulse: cannot create terminal: {exc}\n")
            return
        try:
            pid = os.fork()
        except OSError as exc:
            os.close(master_fd)
            os.close(slave_fd)
            self._fail_shell_start(f"pulse: cannot start shell: {exc}\n")
            return
        if pid == 0:
            try:
                os.close(master_fd)
                os.setsid()
                fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)
                os.dup2(slave_fd, 0)
                os.dup2(slave_fd, 1)
                os.dup2(slave_fd, 2)
                if slave_fd > 2:
                    os.close(slave_fd)
                for sig in (
                    signal.SIGPIPE,
                    signal.SIGXFSZ,
                    signal.SIGINT,
                    signal.SIGTERM,
                    signal.SIGHUP,
                    signal.SIGQUIT,
                    signal.SIGCHLD,
                    signal.SIGTSTP,
                    signal.SIGTTIN,
                    signal.SIGTTOU,
                ):
                    try:
                        signal.signal(sig, signal.SIG_DFL)
                    except (OSError, ValueError, AttributeError):
                        pass
                os.chdir(cwd)
                os.execvpe(shell, [shell], env)
            except BaseException as exc:  # noqa: BLE001 - report any failure, then exit 127
                try:
                    message = f"pulse: cannot start shell: {exc}\n"
                    os.write(2, message.encode("utf-8", "replace"))
                except OSError:
                    pass
            os._exit(127)
        os.close(slave_fd)
        try:
            os.set_blocking(master_fd, False)
        except OSError:
            pass
        self._shell_pid = pid
        self._shell_pgid = pid
        self._shell_session = pid
        self._shell_reaped = False
        self._shell_exit_code = None
        self._master_fd = master_fd
        self._winsize = (cols, rows)
        loop = asyncio.get_running_loop()
        loop.add_reader(master_fd, self._on_master_readable)
        self._watch_task = asyncio.create_task(self._watch_shell_exit())

    def _fail_shell_start(self, message: str) -> None:
        self._shell_reaped = True
        self._shell_exit_code = 1
        self._broadcast({"type": "output", "data": _b64(message.encode())})
        self._broadcast({"type": "shell_exit", "exit": 1})
        self._shutdown_event.set()

    def _close_master(self) -> None:
        fd = self._master_fd
        if fd is None:
            return
        self._master_fd = None
        self._input_buffer.clear()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            try:
                loop.remove_reader(fd)
            except (RuntimeError, ValueError, OSError):
                pass
            if self._master_write_registered:
                try:
                    loop.remove_writer(fd)
                except (RuntimeError, ValueError, OSError):
                    pass
        self._master_write_registered = False
        try:
            os.close(fd)
        except OSError:
            pass

    def _try_reap(self) -> bool:
        if self._shell_reaped:
            return True
        pid = self._shell_pid
        if pid is None:
            self._shell_reaped = True
            return True
        try:
            reaped, status = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            self._shell_reaped = True
            self._shell_pid = None
            return True
        if reaped == 0:
            return False
        self._shell_exit_code = os.waitstatus_to_exitcode(status)
        self._shell_reaped = True
        self._shell_pid = None
        return True

    def _session_pids(self, session_id: int) -> list[int]:
        """Best-effort list of processes in the shell's session (Linux /proc)."""
        pids: list[int] = []
        try:
            entries = os.listdir("/proc")
        except OSError:
            return pids
        own = os.getpid()
        for entry in entries:
            if not entry.isdigit():
                continue
            pid = int(entry)
            if pid == own:
                continue
            try:
                with open(f"/proc/{pid}/stat", "r", encoding="ascii", errors="replace") as handle:
                    stat_text = handle.read()
            except OSError:
                continue
            closing = stat_text.rfind(")")
            if closing == -1:
                continue
            fields = stat_text[closing + 2 :].split()
            if len(fields) < 4:
                continue
            try:
                if int(fields[3]) == session_id:
                    pids.append(pid)
            except ValueError:
                continue
        return pids

    def _signal_group(self, group_id: int, sig: int) -> None:
        try:
            os.killpg(group_id, sig)
            return
        except OSError:
            pass
        try:
            os.kill(group_id, sig)
        except OSError:
            pass

    def _signal_session(self, session_id: int, sig: int) -> None:
        for pid in self._session_pids(session_id):
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        self._signal_group(session_id, sig)

    async def _wait_reaped(self, seconds: float) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + seconds
        while True:
            if self._try_reap():
                return True
            if loop.time() >= deadline:
                return False
            await asyncio.sleep(0.01)

    async def _terminate_shell(self) -> None:
        # Closing the PTY master hangs up the shared session (and lets an
        # interactive shell pass the hangup on to its jobs).
        self._close_master()
        group_id = self._shell_pgid
        session_id = self._shell_session
        if group_id is not None and not self._shell_reaped:
            if not await self._wait_reaped(0.05):
                self._signal_session(session_id or group_id, signal.SIGHUP)
                if not await self._wait_reaped(0.25):
                    self._signal_session(session_id or group_id, signal.SIGKILL)
                    await self._wait_reaped(0.5)
        elif session_id is not None:
            # The shell exited on its own but background jobs may still hold
            # the PTY slave open or outlive the room. End its whole session.
            leftovers = self._session_pids(session_id)
            if leftovers:
                for pid in leftovers:
                    try:
                        os.kill(pid, signal.SIGHUP)
                    except OSError:
                        pass
                await asyncio.sleep(0.05)
                remaining = self._session_pids(session_id)
                for pid in remaining:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass
        self._shell_pgid = None
        self._shell_pid = None
        self._shell_session = None

    def _handle_master_eof(self) -> None:
        self._close_master()
        self._schedule_shell_exit()

    def _schedule_shell_exit(self) -> None:
        if self._exit_task is None:
            self._exit_task = asyncio.create_task(self._finish_shell_exit())

    async def _watch_shell_exit(self) -> None:
        # A background job can keep the PTY master open after the shell exits,
        # so master EOF alone is not enough to notice the shell is gone.
        while not self._stopping:
            if self._try_reap():
                self._schedule_shell_exit()
                return
            await asyncio.sleep(0.05)

    async def _finish_shell_exit(self) -> None:
        loop = asyncio.get_running_loop()
        if not self._try_reap():
            deadline = loop.time() + 0.25
            while loop.time() < deadline and not self._try_reap():
                await asyncio.sleep(0.01)
        self._drain_master(limit=256 * 1024)
        self._close_master()
        code = self._shell_exit_code if self._shell_reaped else None
        self._broadcast({"type": "shell_exit", "exit": code})
        self._shutdown_event.set()

    def _record_output(self, chunk: bytes) -> None:
        self._history.extend(chunk)
        excess = len(self._history) - MAX_OUTPUT_HISTORY_BYTES
        if excess > 0:
            del self._history[:excess]
        self._broadcast({"type": "output", "data": _b64(chunk)})

    def _drain_master(self, *, limit: int | None = None) -> None:
        drained = 0
        while True:
            fd = self._master_fd
            if fd is None:
                return
            if limit is not None and drained >= limit:
                return
            try:
                chunk = os.read(fd, 65536)
            except BlockingIOError:
                return
            except OSError as exc:
                if exc.errno in (errno.EIO, errno.EBADF):
                    self._close_master()
                return
            if not chunk:
                self._close_master()
                return
            self._record_output(chunk)
            drained += len(chunk)

    def _on_master_readable(self) -> None:
        fd = self._master_fd
        if fd is None:
            return
        try:
            chunk = os.read(fd, 65536)
        except BlockingIOError:
            return
        except OSError as exc:
            if exc.errno in (errno.EIO, errno.EBADF):
                self._handle_master_eof()
            return
        if not chunk:
            self._handle_master_eof()
            return
        self._record_output(chunk)

    def _flush_input(self) -> None:
        fd = self._master_fd
        if fd is None:
            self._input_buffer.clear()
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        while self._input_buffer:
            try:
                written = os.write(fd, self._input_buffer[:65536])
            except BlockingIOError:
                if loop is not None and not self._master_write_registered:
                    try:
                        loop.add_writer(fd, self._flush_input)
                        self._master_write_registered = True
                    except (RuntimeError, OSError):
                        self._input_buffer.clear()
                return
            except OSError:
                self._input_buffer.clear()
                break
            if written <= 0:
                self._input_buffer.clear()
                break
            del self._input_buffer[:written]
        if self._master_write_registered and loop is not None:
            try:
                loop.remove_writer(fd)
            except (RuntimeError, ValueError, OSError):
                pass
            self._master_write_registered = False

    def _queue_input(self, data: bytes) -> None:
        if not data or self._master_fd is None:
            return
        remaining = MAX_PENDING_INPUT_BYTES - len(self._input_buffer)
        if remaining <= 0:
            return
        if len(data) > remaining:
            data = data[:remaining]
        self._input_buffer.extend(data)
        self._flush_input()

    # -- attachments -------------------------------------------------------

    def _send_peer(self, peer: _Peer, message: dict[str, Any]) -> bool:
        if peer.closed:
            return False
        encoded = encode_message(message)
        try:
            peer.writer.write(encoded)
        except (ConnectionError, OSError, RuntimeError):
            self._drop_peer(peer)
            return False
        transport = peer.writer.transport
        if (
            transport is not None
            and transport.get_write_buffer_size() > MAX_BROKER_WRITE_BUFFER_BYTES
        ):
            self._drop_peer(peer)
            return False
        return True

    def _broadcast(self, message: dict[str, Any]) -> None:
        if not self.peers:
            return
        encoded = encode_message(message)
        for peer in list(self.peers.values()):
            if peer.closed:
                continue
            try:
                peer.writer.write(encoded)
            except (ConnectionError, OSError, RuntimeError):
                self._drop_peer(peer)
                continue
            transport = peer.writer.transport
            if (
                transport is not None
                and transport.get_write_buffer_size()
                > MAX_BROKER_WRITE_BUFFER_BYTES
            ):
                self._drop_peer(peer)

    def _drop_peer(self, peer: _Peer) -> None:
        if peer.closed:
            return
        peer.closed = True
        self.peers.pop(peer.peer_id, None)
        try:
            peer.writer.close()
        except (OSError, RuntimeError):
            pass
        if not self._stopping:
            self._update_winsize()
            if not self.peers and self._used:
                self._shutdown_event.set()

    def _name_in_use(self, name: str) -> bool:
        wanted = name.casefold()
        return any(
            peer.name.casefold() == wanted for peer in self.peers.values()
        )

    async def _send_handshake(
        self, writer: asyncio.StreamWriter, message: dict[str, Any]
    ) -> None:
        try:
            writer.write(encode_message(message))
            await asyncio.wait_for(writer.drain(), timeout=1.0)
        except (OSError, RuntimeError, TimeoutError):
            pass

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        peer: _Peer | None = None
        try:
            try:
                join = await asyncio.wait_for(
                    read_message(reader, max_bytes=SPACE_MAX_MESSAGE_BYTES),
                    timeout=10.0,
                )
            except TimeoutError:
                await self._send_handshake(
                    writer, {"type": "error", "message": "timed out waiting for join"}
                )
                return
            except ProtocolError as exc:
                await self._send_handshake(
                    writer, {"type": "error", "message": str(exc)}
                )
                return
            if join is None:
                return
            if join.get("type") != "join":
                await self._send_handshake(
                    writer,
                    {"type": "error", "message": "first message must be a join"},
                )
                return
            name = clean_name(str(join.get("name", "")))
            if self._name_in_use(name):
                await self._send_handshake(
                    writer,
                    {
                        "type": "error",
                        "message": (
                            f"name {name!r} is already in use; "
                            "pass --name with a different name"
                        ),
                    },
                )
                return
            cols = _clean_dimension(join.get("cols"), 80)
            rows = _clean_dimension(join.get("rows"), 24)
            term = _clean_term(join.get("term"))
            self._sequence += 1
            peer_id = f"p{self._sequence}-{secrets.token_hex(2)}"
            peer = _Peer(peer_id, name, writer, cols, rows)
            self.peers[peer_id] = peer
            self._used = True
            self._first_join_event.set()

            # The handshake must be the client's first message. Clear the
            # newcomer's screen and replay recent output so late joiners see
            # the shared session rather than an empty terminal.
            replay = JOIN_CLEAR + bytes(self._history)
            if not self._send_peer(peer, {"type": "ready"}):
                return
            if not self._send_peer(
                peer, {"type": "output", "data": _b64(replay)}
            ):
                return
            self._update_winsize()
            if self._master_fd is None and self._shell_pgid is None:
                self._spawn_shell(term)

            while not peer.closed:
                try:
                    message = await read_message(
                        reader, max_bytes=SPACE_MAX_MESSAGE_BYTES
                    )
                except ProtocolError as exc:
                    self._send_peer(peer, {"type": "error", "message": str(exc)})
                    continue
                if message is None:
                    break
                self._apply_message(peer, message)
        except (ConnectionError, OSError, asyncio.CancelledError):
            pass
        finally:
            if peer is not None:
                was_registered = self.peers.pop(peer.peer_id, None) is not None
                peer.closed = True
                if not self._stopping and was_registered:
                    self._update_winsize()
                    if not self.peers and self._used:
                        self._shutdown_event.set()
            try:
                writer.close()
                await writer.wait_closed()
            except (OSError, RuntimeError):
                pass

    def _apply_message(self, peer: _Peer, message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "input":
            data = _decode_b64(message.get("data"))
            if data:
                self._queue_input(data)
        elif kind == "resize":
            cols = _clean_dimension(message.get("cols"), peer.cols)
            rows = _clean_dimension(message.get("rows"), peer.rows)
            if cols != peer.cols or rows != peer.rows:
                peer.cols = cols
                peer.rows = rows
                self._update_winsize()


class SpaceClient:
    """One terminal's raw attachment to the shared shell broker."""

    def __init__(
        self,
        name: str,
        *,
        on_output: Callable[[bytes], None] | None = None,
    ) -> None:
        self.name = clean_name(name)
        self.on_output = on_output
        self.connected = False
        self.exit_code: int | None = None
        self.last_error: str | None = None
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._reader_task: asyncio.Task[Any] | None = None
        self._closed_event: asyncio.Event | None = None
        self._last_size: tuple[int, int] | None = None
        self._pending_output = bytearray()

    @property
    def closed(self) -> bool:
        event = self._closed_event
        return event is not None and event.is_set()

    def set_on_output(
        self, callback: Callable[[bytes], None] | None
    ) -> None:
        self.on_output = callback
        if callback is not None and self._pending_output:
            data = bytes(self._pending_output)
            self._pending_output.clear()
            with contextlib.suppress(Exception):
                callback(data)

    def _deliver_output(self, data: bytes) -> None:
        if not data:
            return
        callback = self.on_output
        if callback is None:
            limit = 1024 * 1024
            excess = len(self._pending_output) + len(data) - limit
            if excess > 0:
                del self._pending_output[: min(excess, len(self._pending_output))]
            self._pending_output.extend(data)
            return
        with contextlib.suppress(Exception):
            callback(data)

    async def connect(
        self,
        socket_path: str,
        *,
        cols: int = 80,
        rows: int = 24,
        term: str | None = None,
        timeout: float = 5.0,
    ) -> None:
        if self.connected:
            return
        cols = _clean_dimension(cols, 80)
        rows = _clean_dimension(rows, 24)
        clean_term = _clean_term(term if term is not None else os.environ.get("TERM"))
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_unix_connection(
                    socket_path, limit=SPACE_MAX_MESSAGE_BYTES + 1024
                ),
                timeout=timeout,
            )
        except TimeoutError:
            raise ConnectionError("timed out connecting to shared shell broker") from None
        self._reader = reader
        self._writer = writer
        self._closed_event = asyncio.Event()
        self.exit_code = None
        self.last_error = None
        join: dict[str, Any] = {
            "type": "join",
            "name": self.name,
            "cols": cols,
            "rows": rows,
        }
        if clean_term is not None:
            join["term"] = clean_term
        try:
            await asyncio.wait_for(write_message(writer, join), timeout=timeout)
            first = await asyncio.wait_for(
                read_message(reader, max_bytes=SPACE_MAX_MESSAGE_BYTES),
                timeout=timeout,
            )
        except Exception:
            await self._close_transport()
            raise
        if first is None:
            await self._close_transport()
            raise ConnectionError("shared shell broker closed the connection")
        if first.get("type") == "error":
            message = str(first.get("message", "broker refused join"))
            await self._close_transport()
            raise ConnectionError(message)
        if first.get("type") != "ready":
            await self._close_transport()
            raise ConnectionError("unexpected reply from shared shell broker")
        self.connected = True
        self._last_size = (cols, rows)
        self._reader_task = asyncio.create_task(self._reader_loop())

    async def _close_transport(self) -> None:
        writer = self._writer
        self._writer = None
        self._reader = None
        if writer is not None:
            try:
                writer.close()
            except (OSError, RuntimeError):
                pass
            try:
                await writer.wait_closed()
            except (OSError, RuntimeError):
                pass

    def _finish_closed(self) -> None:
        self.connected = False
        event = self._closed_event
        if event is not None:
            event.set()

    async def _reader_loop(self) -> None:
        reader = self._reader
        if reader is None:
            self._finish_closed()
            return
        try:
            while True:
                try:
                    message = await read_message(
                        reader, max_bytes=SPACE_MAX_MESSAGE_BYTES
                    )
                except ProtocolError as exc:
                    self.last_error = str(exc)
                    break
                if message is None:
                    break
                kind = message.get("type")
                if kind == "output":
                    data = _decode_b64(message.get("data"))
                    if data:
                        self._deliver_output(data)
                elif kind == "shell_exit":
                    value = message.get("exit")
                    if isinstance(value, int) and not isinstance(value, bool):
                        self.exit_code = value
                    else:
                        self.exit_code = 0
                    break
                elif kind == "error":
                    self.last_error = str(
                        message.get("message", "shared shell error")
                    )
        except (ConnectionError, OSError, asyncio.CancelledError):
            pass
        finally:
            self.connected = False
            await self._close_transport()
            self._finish_closed()

    def _send_message(self, message: dict[str, Any]) -> bool:
        writer = self._writer
        if not self.connected or writer is None:
            return False
        try:
            writer.write(encode_message(message))
        except (ConnectionError, OSError, RuntimeError):
            return False
        transport = writer.transport
        return transport is None or (
            transport.get_write_buffer_size() <= MAX_CLIENT_WRITE_BUFFER_BYTES
        )

    def send_input(self, data: bytes) -> None:
        if not data or not self.connected:
            return
        self._send_message({"type": "input", "data": _b64(bytes(data))})

    def resize(self, cols: int, rows: int) -> None:
        cols = _clean_dimension(cols, 80)
        rows = _clean_dimension(rows, 24)
        if self._last_size == (cols, rows):
            return
        self._last_size = (cols, rows)
        self._send_message({"type": "resize", "cols": cols, "rows": rows})

    async def close(self) -> None:
        self.connected = False
        task = self._reader_task
        self._reader_task = None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await self._close_transport()
        self._finish_closed()

    async def wait_closed(self) -> int | None:
        event = self._closed_event
        if event is None:
            return self.exit_code
        await event.wait()
        return self.exit_code
