"""The terminal screen: one shared page, two live cursors."""

from __future__ import annotations

from typing import ClassVar

from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Static

from .render import footer_text, page_renderable, status_renderable
from .session import PulseSession


class PulseApp(App[None]):
    """A quiet full-screen editor shared by two writers."""

    CSS = """
    Screen {
        layout: vertical;
    }
    #status {
        height: auto;
        padding: 0 1;
        background: #1c1c1c;
        color: #d0d0d0;
    }
    #page-scroll {
        height: 1fr;
        padding: 0 1;
        overflow-y: auto;
    }
    #page {
        width: 100%;
    }
    #footer {
        height: 1;
        padding: 0 1;
        background: #1c1c1c;
        color: #808080;
    }
    """

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+q", "quit_app", "Quit", show=False),
        Binding("ctrl+c", "quit_app", "Quit", show=False),
        Binding("f2", "toggle_veil", "Veil", show=False),
    ]

    def __init__(
        self,
        session: PulseSession,
        *,
        invite: str | None = None,
    ) -> None:
        super().__init__()
        self.session = session
        self.invite = invite
        self._mounted = False

    def compose(self) -> ComposeResult:
        yield Static("", id="status")
        with VerticalScroll(id="page-scroll"):
            yield Static("", id="page")
        yield Static(footer_text(), id="footer")

    def on_mount(self) -> None:
        self._mounted = True
        self.session.on_change = self._refresh_view
        self._refresh_view()

    def on_unmount(self) -> None:
        self._mounted = False
        self.session.on_change = lambda: None

    def _refresh_view(self) -> None:
        if not self._mounted:
            return
        try:
            self.query_one("#status", Static).update(
                status_renderable(self.session, invite=self.invite)
            )
            self.query_one("#page", Static).update(page_renderable(self.session))
            self.query_one("#footer", Static).update(footer_text())
            self.query_one("#page-scroll", VerticalScroll).scroll_end(animate=False)
        except Exception:  # noqa: BLE001
            # A redraw during teardown must never take the session down.
            return

    def action_quit_app(self) -> None:
        self.exit()

    def action_toggle_veil(self) -> None:
        self.session.toggle_veil()

    def on_key(self, event: events.Key) -> None:
        key = event.key
        if key in ("ctrl+q", "ctrl+c", "f2"):
            # Bindings own these keys; handling them here too would toggle twice.
            return
        if key == "enter":
            self.session.insert_text("\n")
        elif key == "space":
            self.session.insert_text(" ")
        elif key == "backspace":
            self.session.backspace()
        elif key == "delete":
            self.session.delete_forward()
        elif key == "left":
            self.session.move_left()
        elif key == "right":
            self.session.move_right()
        elif key == "up":
            self.session.move_vertical(-1)
        elif key == "down":
            self.session.move_vertical(1)
        elif key == "home":
            self.session.move_home()
        elif key == "end":
            self.session.move_end()
        elif event.character and event.character.isprintable():
            if event.character not in "\r\n\t":
                self.session.insert_text(event.character)
            else:
                return
        else:
            return
        event.stop()
        event.prevent_default()
