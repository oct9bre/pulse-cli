"""Server and client session tests over a real loopback socket."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from pulse.session import PulseServer, PulseSession


async def _wait_for(predicate, *, attempts: int = 200) -> None:
    for _ in range(attempts):
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition was not reached in time")


async def _connected_pair():
    server = PulseServer()
    await server.start("127.0.0.1", 0)
    host = PulseSession("host", client_id="host")
    guest = PulseSession("guest", client_id="guest")
    await host.connect("127.0.0.1", server.port)
    await guest.connect("127.0.0.1", server.port)
    await _wait_for(lambda: "guest" in host.participants)
    return server, host, guest


def test_inserts_and_cursors_sync_both_ways() -> None:
    async def scenario() -> None:
        server, host, guest = await _connected_pair()
        try:
            host.insert_text("hi")
            await _wait_for(lambda: guest.document.text() == "hi")
            assert guest.document.text() == "hi"
            assert guest.participants["host"].cursor is not None

            # Guest types before the end of host's line.
            guest.cursor = 1
            guest.move_cursor(1)
            guest.insert_text("X")
            await _wait_for(lambda: host.document.text() == "hXi")
            assert host.document.text() == "hXi"
            assert guest.document.text() == "hXi"

            # Host deletes the 'h'; guest sees it.
            host.cursor = 0
            host.move_cursor(0)
            host.delete_forward()
            await _wait_for(lambda: guest.document.text() == "Xi")
            assert guest.document.text() == "Xi"
        finally:
            await host.close()
            await guest.close()
            await server.stop()

    asyncio.run(scenario())


def test_veil_hides_edits_until_released() -> None:
    async def scenario() -> None:
        server, host, guest = await _connected_pair()
        try:
            host.toggle_veil()
            await _wait_for(lambda: guest.participants["host"].veil is True)
            host.insert_text("secret draft")
            await asyncio.sleep(0.1)
            assert guest.document.text() == ""
            # Host still sees their own writing while veiled.
            assert host.document.text() == "secret draft"
            assert "secret" not in (host.last_error or "")

            host.toggle_veil()
            await _wait_for(lambda: guest.document.text() == "secret draft")
            assert guest.document.text() == "secret draft"
            assert guest.participants["host"].veil is False
        finally:
            await host.close()
            await guest.close()
            await server.stop()

    asyncio.run(scenario())


def test_join_snapshot_contains_existing_page() -> None:
    async def scenario() -> None:
        server = PulseServer()
        await server.start("127.0.0.1", 0)
        first = PulseSession("first", client_id="first")
        second = PulseSession("second", client_id="second")
        try:
            await first.connect("127.0.0.1", server.port)
            first.insert_text("already here")
            await _wait_for(lambda: server.document.text() == "already here")
            await second.connect("127.0.0.1", server.port)
            assert second.document.text() == "already here"
            assert {p.name for p in second.participants.values()} == {
                "first",
                "second",
            }
        finally:
            await first.close()
            await second.close()
            await server.stop()

    asyncio.run(scenario())


def test_disconnect_removes_participant() -> None:
    async def scenario() -> None:
        server, host, guest = await _connected_pair()
        try:
            await guest.close()
            await _wait_for(lambda: "guest" not in host.participants)
            assert host.participants["host"].name == "host"
        finally:
            await host.close()
            await server.stop()

    asyncio.run(scenario())


def test_invalid_protocol_line_reports_error() -> None:
    async def scenario() -> None:
        server = PulseServer()
        await server.start("127.0.0.1", 0)
        try:
            reader, writer = await asyncio.open_connection(
                "127.0.0.1", server.port
            )
            writer.write(b"not json\n")
            await writer.drain()
            line = await asyncio.wait_for(reader.readline(), timeout=2)
            assert b'"type":"error"' in line
            writer.close()
            await writer.wait_closed()
        finally:
            await server.stop()

    asyncio.run(scenario())


def test_clean_name_limits_and_fallbacks() -> None:
    from pulse.session import clean_name

    assert clean_name("  Alice   B  ") == "Alice B"
    assert clean_name("   ") == "writer"
    assert len(clean_name("x" * 200)) == 60


def test_seeded_server_snapshot_contains_note_and_name() -> None:
    async def scenario() -> None:
        server = PulseServer(seed="# Letter\n\nDear old friend", note_name="letter.md")
        await server.start("127.0.0.1", 0)
        guest = PulseSession("guest", client_id="guest")
        try:
            await guest.connect("127.0.0.1", server.port)
            assert guest.document.text() == "# Letter\n\nDear old friend"
            assert guest.note_name == "letter.md"
        finally:
            await guest.close()
            await server.stop()

    asyncio.run(scenario())


def test_host_note_is_seeded_saved_and_never_exposes_a_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pulse import cli

    note = tmp_path / "dear.md"
    original = "# Dear Old Friend\n\nI keep starting this sentence.\n"
    note.write_text(original, encoding="utf-8")

    class GuestApp:
        def __init__(self, session: PulseSession, *, invite: str | None = None) -> None:
            self.session = session
            self.invite = invite

        async def run_async(self) -> None:
            assert self.invite is not None
            host_name, port = cli.parse_address(self.invite.rsplit(" ", 1)[-1])
            guest = PulseSession("guest", client_id="guest")
            await guest.connect(host_name, port)
            try:
                await _wait_for(lambda: guest.document.text() == original)
                # The guest learns the note's display name, never its path.
                assert guest.note_name == "dear.md"
                assert str(tmp_path) not in str(guest.note_name)
                guest.insert_text("\nand I think I mean it.\n")
                await _wait_for(
                    lambda: self.session.document.text()
                    == original + "\nand I think I mean it.\n"
                )
            finally:
                await guest.close()

    monkeypatch.setattr(cli, "PulseApp", GuestApp)
    asyncio.run(cli._run_host("127.0.0.1", 0, "host", note))
    assert note.read_text(encoding="utf-8") == original + "\nand I think I mean it.\n"


def test_host_note_unchanged_on_disk_when_nothing_was_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pulse import cli

    note = tmp_path / "quiet.md"
    note.write_text("same", encoding="utf-8")
    saved: list[tuple[Path, str]] = []
    monkeypatch.setattr(cli, "save_note", lambda path, text: saved.append((path, text)))

    class IdleApp:
        def __init__(self, session: PulseSession, *, invite: str | None = None) -> None:
            pass

        async def run_async(self) -> None:
            return None

    monkeypatch.setattr(cli, "PulseApp", IdleApp)
    asyncio.run(cli._run_host("127.0.0.1", 0, "host", note))
    assert saved == []


def test_host_note_read_error_stops_before_opening_a_room(
    tmp_path: Path,
) -> None:
    from pulse import cli
    from pulse.note import NoteError

    folder = tmp_path / "a-directory"
    folder.mkdir()
    try:
        asyncio.run(cli._run_host("127.0.0.1", 0, "host", folder))
    except NoteError as exc:
        assert "cannot read note" in str(exc)
    else:
        raise AssertionError("a directory was accepted as a note")

def test_apply_text_diffs_the_whole_buffer_and_syncs() -> None:
    async def scenario() -> None:
        server, host, guest = await _connected_pair()
        try:
            host.apply_text("hello world", cursor=5)
            await _wait_for(lambda: guest.document.text() == "hello world")
            assert guest.document.text() == "hello world"
            assert host.cursor == 5

            host.apply_text("hello brave world", cursor=11)
            await _wait_for(
                lambda: guest.document.text() == "hello brave world"
            )
            assert guest.document.text() == "hello brave world"

            host.apply_text("hello world", cursor=5)
            await _wait_for(lambda: guest.document.text() == "hello world")
            assert guest.document.text() == "hello world"
            assert guest.document.text() == host.document.text()
        finally:
            await host.close()
            await guest.close()
            await server.stop()

    asyncio.run(scenario())


def test_apply_text_while_veiled_waits_until_reveal() -> None:
    async def scenario() -> None:
        server, host, guest = await _connected_pair()
        try:
            host.toggle_veil()
            await _wait_for(lambda: guest.participants["host"].veil is True)
            host.apply_text("private draft", cursor=13)
            await asyncio.sleep(0.1)
            assert guest.document.text() == ""
            assert host.document.text() == "private draft"
            host.toggle_veil()
            await _wait_for(lambda: guest.document.text() == "private draft")
            assert guest.document.text() == "private draft"
        finally:
            await host.close()
            await guest.close()
            await server.stop()

    asyncio.run(scenario())



def test_stopping_the_host_ends_a_connected_guest() -> None:
    async def scenario() -> None:
        server, host, guest = await _connected_pair()
        await host.close()
        await server.stop()
        await _wait_for(lambda: not guest.connected)
        assert not guest.connected
        await guest.close()

    asyncio.run(scenario())
