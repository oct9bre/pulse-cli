"""Read and atomically save the Markdown note a host opens.

The host owns the file. Guests only ever see its base name on the status line;
they never receive a path or get filesystem access. Saving writes a temporary
file in the same directory and renames it over the note, so a crash or a full
disk leaves the previous version intact.
"""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path


class NoteError(Exception):
    """A note could not be read or saved."""


def load_note(path: Path) -> str:
    """Return the note's text, or ``""`` when the file does not exist yet."""
    target = path.expanduser()
    try:
        with target.open("r", encoding="utf-8", newline="") as handle:
            return handle.read()
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError:
        raise NoteError(f"cannot read note {path}: not valid UTF-8") from None
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise NoteError(f"cannot read note {path}: {reason}") from None


def save_note(path: Path, text: str) -> None:
    """Replace the note with ``text`` atomically, preserving its permissions."""
    target = path.expanduser()
    if target.is_symlink():
        target = target.resolve()
    directory = target.parent

    mode = 0o644
    try:
        mode = stat.S_IMODE(target.stat().st_mode)
    except FileNotFoundError:
        pass
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise NoteError(f"cannot save note {path}: {reason}") from None

    descriptor = -1
    temporary: str | None = None
    try:
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=str(directory)
        )
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            descriptor = -1
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, target)
        temporary = None
        _fsync_directory(directory)
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise NoteError(f"cannot save note {path}: {reason}") from None
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def _fsync_directory(directory: Path) -> None:
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)
