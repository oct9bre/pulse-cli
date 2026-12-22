# Changelog

## 0.4.1

- Requires Python 3.10+ instead of 3.11+, matching Ink so a single
  environment can install both.
- `pulse` with no arguments prints help to stdout and exits `0`, like `ink`.
- Clean lint pass (`ruff check src tests`): narrowed best-effort exception
  handlers to the failures they actually expect, replaced `asyncio.TimeoutError`
  aliases with `TimeoutError`, and gave Typer's default options a proper
  immutable-call exception in the project config.
- Declared `ruff` as a development dependency and added the shared ruff
  configuration, so the lint gate is reproducible.

## 0.4.0

- `pulse host --note FILE.md` opens a shared room seeded from one Markdown
  note. Both writers see the note's name in the status line, but the guest
  never receives its path or filesystem access.
- When the host quits, the converged text is saved back to the note
  atomically (same-directory temp file, `fsync`, `os.replace`), preserving
  permissions, symlinks and line endings. An unchanged note is not rewritten,
  and a failed save leaves the previous file intact. A missing note starts
  empty and is created on exit only if something was written.
- `Document.from_text` seeds the character tree with existing text.

## 0.3.0

- The shared shell is now one real shell session, not a custom command screen.
  `pulse space --name NAME` attaches to a single shell running on a shared PTY;
  both people see the same prompt, screen, scrollback, working directory,
  environment, jobs, and standard input.
- Interactive programs (`vim`, `less`, `top`, prompts that ask for input) work,
  and `Ctrl+C`, `Ctrl+Z`, `Ctrl+D`, and shell job control go to the real shell.
- Keystrokes from either attachment are written into the same PTY, so typing is
  shared live. There is one cursor and one prompt; per-person input lines,
  colours, and command attribution are gone.
- Late attachments receive a bounded replay (about 2 MiB) of recent output so
  they join the existing session instead of a blank terminal.
- The PTY uses the smallest attached terminal size and grows when a smaller
  attachment leaves.
- `Ctrl+]` detaches. Leaving does not end the shell while someone else remains;
  the last attachment, or typing `exit`, ends the room and its shell.
- The first attachment still starts a detached per-account Unix-socket broker;
  it exits and removes its socket when the room ends, or after an idle timeout
  if nobody ever joins.
- Shell exit status is returned by `pulse space`.
- A shell that exits while background jobs still hold the PTY open still ends
  the room, and its remaining session processes are cleaned up.
- Existing shared page (`pulse host` / `pulse join`) remains available.

## 0.2.0

- Shared shell space: `pulse space --name NAME` attaches to a per-account room
  with a shared working directory and command transcript. Superseded by 0.3.0.
- Each attachment has a name, colour, and live draft line visible to the other.
- Commands are attributed (`omar ▸ ls`), serialized one at a time, and their
  merged output is broadcast to everyone.
- Shared built-in `cd` moves both attachments; invalid directories report an
  error without moving.
- `Ctrl+C` interrupts the running command; `Ctrl+Q`/`Ctrl+D` leaves.
- Duplicate names are rejected; the first attachment launches a detached Unix
  socket broker that exits when the last attachment leaves.
- Output and transcript are capped and trimmed; nothing is saved to disk.
- Existing shared page (`pulse host` / `pulse join`) remains available.

## 0.1.0

- One shared terminal page for two local-network writers.
- Live cursor for each writer, drawn where they are typing.
- Character-level insert and delete sync that converges on both screens,
  including simultaneous edits.
- Veil (`F2`) to hide a draft until you choose to reveal it.
- Ephemeral by design: nothing is saved to disk.
- Commands: `pulse host`, `pulse join HOST[:PORT]`, `--version`.
