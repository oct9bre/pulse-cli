"""Render the shared page for the terminal UI."""

from __future__ import annotations

from rich.text import Text

from .session import PulseSession

LOCAL_CURSOR_STYLE = "bold cyan"
REMOTE_CURSOR_STYLES = (
    "bold magenta",
    "bold yellow",
    "bold green",
    "bold blue",
    "bold red",
)
VEIL_CURSOR_STYLE = "dim"


def page_renderable(session: PulseSession) -> Text:
    """Build the document with every live cursor drawn at its position."""
    visible = session.document.visible()
    length = len(visible)
    markers: dict[int, list[tuple[str, str]]] = {}

    def add_marker(index: int, token: str, style: str) -> None:
        clamped = max(0, min(index, length))
        markers.setdefault(clamped, []).append((token, style))

    add_marker(session.cursor, "▌", LOCAL_CURSOR_STYLE)

    remote_index = 0
    for participant_id in sorted(session.participants):
        if participant_id == session.client_id:
            continue
        participant = session.participants[participant_id]
        index = session.document.cursor_index(participant.cursor)
        if participant.veil:
            add_marker(index, "▏", VEIL_CURSOR_STYLE)
        else:
            style = REMOTE_CURSOR_STYLES[remote_index % len(REMOTE_CURSOR_STYLES)]
            add_marker(index, "▌", style)
        remote_index += 1

    page = Text()
    for position in range(length + 1):
        for token, style in markers.get(position, ()):
            page.append(token, style=style)
        if position < length:
            page.append(visible[position][1])
    return page


def status_renderable(session: PulseSession, *, invite: str | None = None) -> Text:
    """Build the one-line status header, including the join command for a host."""
    status = Text()
    if session.note_name:
        status.append("note  ", style="dim")
        status.append(session.note_name, style="bold")
        status.append("   ·   ", style="dim")
    if invite:
        status.append("share  ", style="dim")
        status.append(invite, style="bold cyan")
        status.append("   ·   ", style="dim")
    status.append("you  ", style="dim")
    status.append(session.name, style="bold cyan")
    if session.veiled:
        status.append(" (veiled)", style="dim")

    others = [
        participant
        for participant_id, participant in sorted(session.participants.items())
        if participant_id != session.client_id
    ]
    status.append("   ·   ", style="dim")
    if others:
        status.append("with  ", style="dim")
        for index, participant in enumerate(others):
            if index:
                status.append(", ")
            style = REMOTE_CURSOR_STYLES[index % len(REMOTE_CURSOR_STYLES)]
            status.append(participant.name, style=style)
            if participant.veil:
                status.append(" (veiled)", style="dim")
    else:
        status.append("waiting for someone to join", style="dim")

    if not session.connected:
        status.append("   ·   disconnected", style="bold red")
    return status


def footer_text() -> str:
    return (
        "type · enter newline · arrows move · backspace · F2 veil · Ctrl+Q quit"
    )
