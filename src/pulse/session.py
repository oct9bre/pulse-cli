"""Local-network session relay and client state for Pulse.

The wire format is newline-delimited JSON over TCP. The server owns one
`Document`, orders message handling, and broadcasts every event back to both
clients. Clients apply their own edits immediately, then ignore their echoed
copy when it comes back.
"""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .document import Document, DocumentError

MAX_MESSAGE_BYTES = 256 * 1024


class ProtocolError(ValueError):
    """A malformed or unexpected message on the wire."""


def clean_name(name: str, fallback: str = "writer") -> str:
    collapsed = " ".join(str(name).split()).strip()
    if not collapsed:
        return fallback
    return collapsed[:60]


@dataclass
class Participant:
    id: str
    name: str
    cursor: str | None = None
    veil: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "name": self.name,
            "cursor": self.cursor,
            "veil": self.veil,
        }


def encode_message(message: dict[str, Any]) -> bytes:
    return (
        json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode("utf-8")


async def write_message(writer: asyncio.StreamWriter, message: dict[str, Any]) -> None:
    writer.write(encode_message(message))
    await writer.drain()


async def read_message(
    reader: asyncio.StreamReader, *, max_bytes: int = MAX_MESSAGE_BYTES
) -> dict[str, Any] | None:
    line = await reader.readline()
    if not line:
        return None
    if len(line) > max_bytes:
        raise ProtocolError("message is too large")
    try:
        message = json.loads(line)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"invalid JSON message: {exc}") from None
    if not isinstance(message, dict):
        raise ProtocolError("message must be a JSON object")
    return message


class PulseServer:
    """TCP relay for one shared ephemeral document."""

    def __init__(self, *, seed: str = "", note_name: str | None = None) -> None:
        self.document = Document.from_text(seed) if seed else Document()
        self.note_name = note_name
        self.participants: dict[str, Participant] = {}
        self._writers: dict[str, asyncio.StreamWriter] = {}
        self._server: asyncio.AbstractServer | None = None
        self._lock = asyncio.Lock()
        self.host = "0.0.0.0"
        self.port = 0

    async def start(self, host: str = "0.0.0.0", port: int = 4747) -> int:
        self._server = await asyncio.start_server(
            self._handle_client, host, port, reuse_address=True
        )
        socket_info = self._server.sockets[0].getsockname()
        self.host = str(socket_info[0])
        self.port = int(socket_info[1])
        return self.port

    async def stop(self) -> None:
        server = self._server
        self._server = None
        if server is not None:
            server.close()
        # Close live connections before waiting: on recent Python versions
        # wait_closed() waits for every handler, so waiting first would hang
        # until the other writer chooses to leave.
        async with self._lock:
            writers = list(self._writers.values())
            self._writers.clear()
        for writer in writers:
            writer.close()
        for writer in writers:
            try:
                await writer.wait_closed()
            except (OSError, RuntimeError):
                pass
        if server is not None:
            try:
                await asyncio.wait_for(server.wait_closed(), timeout=2.0)
            except (OSError, RuntimeError, TimeoutError):
                pass

    async def _send(self, writer: asyncio.StreamWriter, message: dict[str, Any]) -> bool:
        try:
            await write_message(writer, message)
            return True
        except (BrokenPipeError, ConnectionError, OSError):
            return False

    async def _broadcast(
        self,
        message: dict[str, Any],
        *,
        exclude: str | None = None,
    ) -> None:
        for client_id, writer in list(self._writers.items()):
            if client_id == exclude:
                continue
            await self._send(writer, message)

    @staticmethod
    def _valid_client_id(raw: object) -> str | None:
        if not isinstance(raw, str):
            return None
        candidate = raw.strip()
        if not candidate or len(candidate) > 48:
            return None
        if not all(character.isalnum() or character in "-_" for character in candidate):
            return None
        return candidate

    def _unique_client_id(self, raw: str) -> str:
        candidate = raw
        while candidate in self.participants:
            candidate = f"{raw}-{secrets.token_hex(2)}"
        return candidate

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        client_id: str | None = None
        try:
            try:
                join = await read_message(reader)
            except ProtocolError as exc:
                await self._send(writer, {"type": "error", "message": str(exc)})
                return
            if join is None or join.get("type") != "join":
                await self._send(
                    writer,
                    {"type": "error", "message": "first message must be a join"},
                )
                return
            raw_id = self._valid_client_id(join.get("client_id")) or secrets.token_hex(4)
            name = clean_name(str(join.get("name", "")))

            async with self._lock:
                client_id = self._unique_client_id(raw_id)
                participant = Participant(id=client_id, name=name)
                self.participants[client_id] = participant
                self._writers[client_id] = writer
                snapshot = {
                    "type": "snapshot",
                    "you": client_id,
                    "nodes": self.document.snapshot(),
                    "note": self.note_name,
                    "participants": [
                        item.to_dict() for item in self.participants.values()
                    ],
                }
                await self._send(writer, snapshot)
                await self._broadcast(
                    {"type": "participant", "participant": participant.to_dict()},
                    exclude=client_id,
                )

            while True:
                try:
                    message = await read_message(reader)
                except ProtocolError as exc:
                    await self._send(
                        writer, {"type": "error", "message": str(exc)}
                    )
                    continue
                if message is None:
                    break
                await self._apply_message(client_id, message)

        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            if client_id is not None:
                async with self._lock:
                    self.participants.pop(client_id, None)
                    self._writers.pop(client_id, None)
                    await self._broadcast({"type": "leave", "id": client_id})
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, RuntimeError):
                pass

    async def _apply_message(self, client_id: str, message: dict[str, Any]) -> None:
        kind = message.get("type")
        async with self._lock:
            participant = self.participants.get(client_id)
            if participant is None:
                return
            if kind == "insert":
                node_id = message.get("id")
                after = message.get("after")
                ch = message.get("ch")
                if (
                    not isinstance(node_id, str)
                    or not (after is None or isinstance(after, str))
                    or not isinstance(ch, str)
                ):
                    await self._send(
                        self._writers[client_id],
                        {"type": "error", "message": "invalid insert message"},
                    )
                    return
                try:
                    self.document.apply_insert(node_id, after, ch)
                except DocumentError as exc:
                    await self._send(
                        self._writers[client_id],
                        {"type": "error", "message": str(exc)},
                    )
                    return
                if isinstance(message.get("cursor"), str) or message.get("cursor") is None:
                    participant.cursor = message.get("cursor")
                await self._broadcast(
                    {
                        "type": "insert",
                        "id": node_id,
                        "after": after,
                        "ch": ch,
                        "actor": client_id,
                        "cursor": participant.cursor,
                    }
                )
            elif kind == "delete":
                target = message.get("target")
                if not isinstance(target, str):
                    await self._send(
                        self._writers[client_id],
                        {"type": "error", "message": "invalid delete message"},
                    )
                    return
                self.document.apply_delete(target)
                if isinstance(message.get("cursor"), str) or message.get("cursor") is None:
                    participant.cursor = message.get("cursor")
                await self._broadcast(
                    {
                        "type": "delete",
                        "target": target,
                        "actor": client_id,
                        "cursor": participant.cursor,
                    }
                )
            elif kind == "cursor":
                cursor = message.get("cursor")
                if cursor is not None and not isinstance(cursor, str):
                    return
                participant.cursor = cursor
                await self._broadcast(
                    {
                        "type": "cursor",
                        "actor": client_id,
                        "cursor": participant.cursor,
                    }
                )
            elif kind == "veil":
                veil = message.get("veil")
                if not isinstance(veil, bool):
                    return
                participant.veil = veil
                cursor = message.get("cursor")
                if isinstance(cursor, str) or cursor is None:
                    participant.cursor = cursor
                await self._broadcast(
                    {
                        "type": "veil",
                        "actor": client_id,
                        "veil": participant.veil,
                        "cursor": participant.cursor,
                    }
                )


class PulseSession:
    """One writer's local document, cursor, and connection to the relay."""

    def __init__(self, name: str, *, client_id: str | None = None) -> None:
        self.name = clean_name(name)
        self.client_id = client_id or secrets.token_hex(4)
        self.document = Document()
        self.participants: dict[str, Participant] = {}
        self.note_name: str | None = None
        self.cursor = 0
        self.veiled = False
        self.pending: list[dict[str, Any]] = []
        self.connected = False
        self.last_error: str | None = None
        self.on_change: Callable[[], None] = lambda: None
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._queue: asyncio.Queue[dict[str, Any] | None] | None = None
        self._tasks: list[asyncio.Task[Any]] = []
        self._closed = False

    async def connect(
        self, host: str, port: int, *, timeout: float = 5.0
    ) -> None:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout=timeout
        )
        self._reader = reader
        self._writer = writer
        try:
            await write_message(
                writer,
                {"type": "join", "name": self.name, "client_id": self.client_id},
            )
            snapshot = await asyncio.wait_for(read_message(reader), timeout=timeout)
        except Exception:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, RuntimeError):
                pass
            raise
        if snapshot is None or snapshot.get("type") != "snapshot":
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, RuntimeError):
                pass
            message = (
                snapshot.get("message")
                if isinstance(snapshot, dict)
                else "no snapshot from server"
            )
            raise ConnectionError(str(message))

        self._apply_snapshot(snapshot)
        self._queue = asyncio.Queue()
        self.connected = True
        self._tasks = [
            asyncio.create_task(self._reader_loop()),
            asyncio.create_task(self._writer_loop()),
        ]
        self._notify()

    async def close(self) -> None:
        if self._closed and not self._tasks:
            return
        self._closed = True
        self.connected = False
        if self._queue is not None:
            self._queue.put_nowait(None)
        tasks = self._tasks
        self._tasks = []
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._writer is not None:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except (OSError, RuntimeError):
                pass
            self._writer = None
        self._reader = None
        self._queue = None
        self._notify()

    def _notify(self) -> None:
        callback = self.on_change
        if callback is not None:
            with contextlib.suppress(Exception):
                callback()

    def _apply_snapshot(self, snapshot: dict[str, Any]) -> None:
        raw_nodes = snapshot.get("nodes", [])
        if not isinstance(raw_nodes, list):
            raw_nodes = []
        self.document = Document.from_snapshot(raw_nodes)
        participants = snapshot.get("participants", [])
        if not isinstance(participants, list):
            participants = []
        self.participants = {}
        for item in participants:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                continue
            self.participants[item["id"]] = Participant(
                id=item["id"],
                name=clean_name(str(item.get("name", ""))),
                cursor=item.get("cursor")
                if isinstance(item.get("cursor"), str)
                else None,
                veil=bool(item.get("veil", False)),
            )
        raw_note = snapshot.get("note")
        self.note_name = (
            clean_name(raw_note, fallback="")
            if isinstance(raw_note, str)
            else None
        ) or None
        if isinstance(snapshot.get("you"), str):
            self.client_id = snapshot["you"]
        self.cursor = len(self.document.visible())
        self.veiled = False
        self.pending = []
        self._sync_self_participant()

    def _sync_self_participant(self) -> None:
        participant = self.participants.get(self.client_id)
        if participant is None:
            participant = Participant(id=self.client_id, name=self.name)
            self.participants[self.client_id] = participant
        else:
            participant.name = self.name
        participant.cursor = self.document.anchor_at(self.cursor)
        participant.veil = self.veiled

    def _update_participant(
        self,
        actor: object,
        *,
        cursor: object = ...,
        veil: object = ...,
    ) -> None:
        if not isinstance(actor, str):
            return
        participant = self.participants.get(actor)
        if participant is None:
            participant = Participant(id=actor, name=actor)
            self.participants[actor] = participant
        if cursor is not ...:
            participant.cursor = cursor if isinstance(cursor, str) else None
        if veil is not ... and isinstance(veil, bool):
            participant.veil = veil

    def _enqueue(self, message: dict[str, Any]) -> None:
        if self._queue is not None and self.connected:
            self._queue.put_nowait(message)

    def _record_local(self, message: dict[str, Any]) -> None:
        if self.veiled:
            self.pending.append(message)
        else:
            self._enqueue(message)

    def _after_edit(self) -> None:
        visible = self.document.visible()
        self.cursor = max(0, min(self.cursor, len(visible)))
        self._sync_self_participant()
        self._notify()

    def insert_text(self, text: str) -> None:
        if not text:
            return
        for ch in text:
            visible = self.document.visible()
            self.cursor = max(0, min(self.cursor, len(visible)))
            anchor = self.document.anchor_at(self.cursor)
            node_id = self.document.next_id(self.client_id)
            self.document.apply_insert(node_id, anchor, ch)
            self.cursor += 1
            self._record_local(
                {
                    "type": "insert",
                    "id": node_id,
                    "after": anchor,
                    "ch": ch,
                    "cursor": node_id,
                }
            )
        self._after_edit()

    def backspace(self) -> None:
        visible = self.document.visible()
        if self.cursor <= 0 or not visible:
            return
        target = visible[min(self.cursor - 1, len(visible) - 1)][0]
        if not self.document.apply_delete(target):
            return
        self.cursor = max(0, self.cursor - 1)
        anchor = self.document.anchor_at(self.cursor)
        self._record_local({"type": "delete", "target": target, "cursor": anchor})
        self._after_edit()

    def delete_forward(self) -> None:
        visible = self.document.visible()
        if self.cursor >= len(visible):
            return
        target = visible[self.cursor][0]
        if not self.document.apply_delete(target):
            return
        anchor = self.document.anchor_at(self.cursor)
        self._record_local({"type": "delete", "target": target, "cursor": anchor})
        self._after_edit()

    def apply_text(self, new_text: str, *, cursor: int | None = None) -> None:
        """Make the local document match ``new_text`` and sync the difference.

        Editors usually know the whole buffer after a keystroke rather than
        which character changed. Diffing here keeps the wire protocol the
        same (individual insert/delete messages) while letting any editor use
        Pulse without duplicating the character-tree bookkeeping.
        """
        old_text = self.document.text()
        if old_text == new_text:
            if cursor is not None:
                self.move_cursor(cursor)
            return

        matcher = difflib.SequenceMatcher(a=old_text, b=new_text, autojunk=False)
        # Offsets refer to the old text; applying rightmost changes first keeps
        # every earlier offset valid as the buffer grows or shrinks.
        for tag, i1, i2, j1, j2 in reversed(matcher.get_opcodes()):
            if tag == "equal":
                continue
            if tag in ("delete", "replace"):
                for _ in range(i2 - i1):
                    visible = self.document.visible()
                    if i1 >= len(visible):
                        break
                    target = visible[i1][0]
                    if not self.document.apply_delete(target):
                        continue
                    anchor = self.document.anchor_at(i1)
                    self._record_local(
                        {"type": "delete", "target": target, "cursor": anchor}
                    )
            if tag in ("insert", "replace"):
                added = new_text[j1:j2]
                anchor = self.document.anchor_at(i1)
                for ch in added:
                    node_id = self.document.next_id(self.client_id)
                    self.document.apply_insert(node_id, anchor, ch)
                    self._record_local(
                        {
                            "type": "insert",
                            "id": node_id,
                            "after": anchor,
                            "ch": ch,
                            "cursor": node_id,
                        }
                    )
                    anchor = node_id

        final_length = len(self.document.text())
        if cursor is None:
            self.cursor = final_length
        else:
            self.cursor = max(0, min(cursor, final_length))
        self._after_edit()
        if not self.veiled:
            self._enqueue(
                {"type": "cursor", "cursor": self.document.anchor_at(self.cursor)}
            )

    def move_cursor(self, index: int) -> None:
        visible = self.document.visible()
        new_index = max(0, min(index, len(visible)))
        if new_index == self.cursor:
            return
        self.cursor = new_index
        self._send_cursor()
        self._notify()

    def _send_cursor(self) -> None:
        anchor = self.document.anchor_at(self.cursor)
        self._sync_self_participant()
        if not self.veiled:
            self._enqueue({"type": "cursor", "cursor": anchor})

    def move_left(self) -> None:
        self.move_cursor(self.cursor - 1)

    def move_right(self) -> None:
        self.move_cursor(self.cursor + 1)

    def move_home(self) -> None:
        text = self.document.text()
        start = text.rfind("\n", 0, self.cursor) + 1
        self.move_cursor(start)

    def move_end(self) -> None:
        text = self.document.text()
        end = text.find("\n", self.cursor)
        if end == -1:
            end = len(text)
        self.move_cursor(end)

    def move_vertical(self, delta: int) -> None:
        text = self.document.text()
        line = text.count("\n", 0, self.cursor)
        line_start = text.rfind("\n", 0, self.cursor) + 1
        column = self.cursor - line_start
        lines = text.split("\n")
        target = line + delta
        if target < 0 or target >= len(lines):
            return
        target_start = sum(len(item) + 1 for item in lines[:target])
        target_column = min(column, len(lines[target]))
        self.move_cursor(target_start + target_column)

    def toggle_veil(self) -> None:
        if not self.veiled:
            self.veiled = True
            anchor = self.document.anchor_at(self.cursor)
            self._sync_self_participant()
            self._enqueue({"type": "veil", "veil": True, "cursor": anchor})
        else:
            pending = self.pending
            self.pending = []
            for message in pending:
                self._enqueue(message)
            self.veiled = False
            anchor = self.document.anchor_at(self.cursor)
            self._sync_self_participant()
            self._enqueue({"type": "veil", "veil": False, "cursor": anchor})
            self._enqueue({"type": "cursor", "cursor": anchor})
        self._notify()

    async def _writer_loop(self) -> None:
        queue = self._queue
        writer = self._writer
        if queue is None or writer is None:
            return
        while True:
            message = await queue.get()
            if message is None:
                return
            try:
                await write_message(writer, message)
            except (BrokenPipeError, ConnectionError, OSError):
                self._mark_disconnected()
                return

    async def _reader_loop(self) -> None:
        reader = self._reader
        if reader is None:
            return
        try:
            while True:
                message = await read_message(reader)
                if message is None:
                    break
                self._handle_message(message)
        except (ProtocolError, ConnectionError, OSError, asyncio.CancelledError):
            pass
        finally:
            self._mark_disconnected()

    def _mark_disconnected(self) -> None:
        if not self.connected:
            self.connected = False
            return
        self.connected = False
        self._notify()

    def _handle_message(self, message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "insert":
            node_id = message.get("id")
            after = message.get("after")
            ch = message.get("ch")
            if not isinstance(node_id, str) or not isinstance(ch, str):
                return
            if not self.document.contains(node_id):
                try:
                    self.document.apply_insert(
                        node_id,
                        after if isinstance(after, str) else None,
                        ch,
                    )
                except DocumentError as exc:
                    self.last_error = str(exc)
                    return
                visible = self.document.visible()
                position = next(
                    (
                        index
                        for index, (item_id, _char) in enumerate(visible)
                        if item_id == node_id
                    ),
                    None,
                )
                if position is not None and position < self.cursor:
                    self.cursor += 1
            self._update_participant(
                message.get("actor"), cursor=message.get("cursor")
            )
            self._after_edit()
        elif kind == "delete":
            target = message.get("target")
            if not isinstance(target, str):
                return
            visible = self.document.visible()
            position = next(
                (
                    index
                    for index, (item_id, _char) in enumerate(visible)
                    if item_id == target
                ),
                None,
            )
            if (
                self.document.apply_delete(target)
                and position is not None
                and position < self.cursor
            ):
                self.cursor -= 1
            self._update_participant(
                message.get("actor"), cursor=message.get("cursor")
            )
            self._after_edit()
        elif kind == "cursor":
            self._update_participant(
                message.get("actor"), cursor=message.get("cursor")
            )
            self._notify()
        elif kind == "veil":
            self._update_participant(
                message.get("actor"),
                cursor=message.get("cursor"),
                veil=message.get("veil"),
            )
            self._notify()
        elif kind == "participant":
            item = message.get("participant")
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                self.participants[item["id"]] = Participant(
                    id=item["id"],
                    name=clean_name(str(item.get("name", ""))),
                    cursor=item.get("cursor")
                    if isinstance(item.get("cursor"), str)
                    else None,
                    veil=bool(item.get("veil", False)),
                )
                self._notify()
        elif kind == "leave":
            participant_id = message.get("id")
            if isinstance(participant_id, str):
                self.participants.pop(participant_id, None)
                self._notify()
        elif kind == "error":
            error = message.get("message")
            if isinstance(error, str):
                self.last_error = error
                self._notify()
