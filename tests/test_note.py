"""Tests for reading and atomically saving a host's Markdown note."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from pulse.note import NoteError, load_note, save_note


def test_load_missing_note_is_empty(tmp_path: Path) -> None:
    assert load_note(tmp_path / "missing.md") == ""


def test_load_rejects_non_utf8(tmp_path: Path) -> None:
    note = tmp_path / "bad.md"
    note.write_bytes(b"\xff\xfe")
    with pytest.raises(NoteError, match="not valid UTF-8"):
        load_note(note)


def test_save_round_trips_text_and_line_endings(tmp_path: Path) -> None:
    note = tmp_path / "dear.md"
    text = "# Dear Old Friend\r\n\r\nline two\n"
    save_note(note, text)
    assert load_note(note) == text
    assert note.read_bytes() == text.encode("utf-8")


def test_save_preserves_existing_permissions(tmp_path: Path) -> None:
    note = tmp_path / "private.md"
    note.write_text("old", encoding="utf-8")
    os.chmod(note, 0o600)
    save_note(note, "new")
    assert stat.S_IMODE(note.stat().st_mode) == 0o600


def test_save_follows_symlink_and_keeps_the_link(tmp_path: Path) -> None:
    target = tmp_path / "real.md"
    target.write_text("old", encoding="utf-8")
    link = tmp_path / "link.md"
    link.symlink_to(target)
    save_note(link, "new")
    assert link.is_symlink()
    assert target.read_text(encoding="utf-8") == "new"


def test_failed_replace_leaves_previous_note_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    note = tmp_path / "note.md"
    note.write_text("old", encoding="utf-8")

    def fail_replace(source: str, destination: Path) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("pulse.note.os.replace", fail_replace)
    with pytest.raises(NoteError, match="cannot save note"):
        save_note(note, "new")

    assert note.read_text(encoding="utf-8") == "old"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["note.md"]
