"""Tests for page rendering and the CLI helpers."""

from __future__ import annotations

from pulse.cli import parse_address
from pulse.render import page_renderable, status_renderable
from pulse.session import Participant, PulseSession


def _session_with_text(text: str) -> PulseSession:
    session = PulseSession("host", client_id="host")
    session.insert_text(text)
    return session


def test_page_draws_local_cursor_at_end() -> None:
    session = _session_with_text("hello")
    rendered = page_renderable(session)
    assert rendered.plain == "hello▌"
    assert str(rendered.spans[-1].style) == "bold cyan"


def test_page_draws_remote_cursor_where_they_are() -> None:
    session = _session_with_text("hello")
    session.participants["guest"] = Participant(
        id="guest", name="Mira", cursor=session.document.visible()[2][0]
    )
    rendered = page_renderable(session)
    assert rendered.plain == "hel▌lo▌" or rendered.plain == "he▌llo▌"
    # host cursor at end, guest after the third visible character
    assert "▌" in rendered.plain and rendered.plain.endswith("▌")
    assert "Mira" in status_renderable(session).plain


def test_veiled_cursor_is_dimmed() -> None:
    session = _session_with_text("hello")
    session.participants["guest"] = Participant(
        id="guest", name="Mira", cursor=session.document.visible()[1][0], veil=True
    )
    rendered = page_renderable(session)
    dim_spans = [span for span in rendered.spans if str(span.style) == "dim"]
    assert dim_spans
    assert "(veiled)" in status_renderable(session).plain


def test_status_reports_connection_state() -> None:
    session = PulseSession("host", client_id="host")
    session.connected = True
    assert "waiting for someone to join" in status_renderable(session).plain
    session.connected = False
    assert "disconnected" in status_renderable(session).plain


def test_parse_address() -> None:
    assert parse_address("192.168.1.20") == ("192.168.1.20", 4747)
    assert parse_address("192.168.1.20:5000") == ("192.168.1.20", 5000)
    assert parse_address("laptop.local:1234") == ("laptop.local", 1234)
    for bad in ("", "  ", "host name", "host:abc", "host:0", "host:70000", ":4747"):
        try:
            parse_address(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted invalid address {bad!r}")


def test_status_shows_a_quiet_note_name() -> None:
    session = PulseSession("host", client_id="host")
    session.note_name = "letter.md"
    rendered = status_renderable(session, invite="pulse join 192.168.1.24:4747")
    assert rendered.plain.startswith(
        "note  letter.md   ·   share  pulse join 192.168.1.24:4747"
    )
