"""Server and client session tests over a real loopback socket."""

from __future__ import annotations

import asyncio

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
