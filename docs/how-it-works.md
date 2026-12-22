# How Pulse works

## What Pulse does not do

- **It does not save the shared state.** Unless the host opened a note with
  `--note`, the page and the shell broker's output replay exist in memory while
  the room is open and disappear when it ends. With `--note`, only that one
  Markdown file is written back when the host quits. Commands can still modify
  files in the shared Unix account, and the real shell may write its own
  history file according to the account's shell configuration.
- **It does not use an external service.** The page opens one TCP port on your
  LAN; the shell attaches to a local Unix socket, with SSH carrying any remote
  connection. Nothing calls the internet.
- **The two modes have different security.** The shared page is plaintext TCP
  with no authentication — anyone who can reach the port can join, so use it on
  a network you trust. The shared shell relies on your SSH and Unix-account
  security; its broker socket is visible to the same Unix user.
- **It has no reconnect.** If a connection drops, reopen it.

## Source layout

The source is small enough to read in one sitting:

- `src/pulse/document.py` — a convergent character tree. Every inserted
  character remembers its left neighbour and has a Lamport-style id; deleted
  characters remain as tombstones so concurrent edits converge on both screens.
- `src/pulse/session.py` — the local-network TCP relay and the per-writer
  client state. Messages are newline-delimited JSON. The veil simply withholds
  a writer's edits until it is released.
- `src/pulse/render.py` — draws the page text and one cursor per participant.
- `src/pulse/note.py` — reads the host's Markdown note and saves it back
  atomically, preserving permissions and line endings.
- `src/pulse/tui.py` — the full-screen Textual editor for the shared page.
- `src/pulse/space.py` — the shared shell broker: starts one real shell on a
  pseudo-terminal, multiplexes keystrokes and output over a Unix socket,
  replays bounded recent output to late joiners, tracks the smallest terminal
  size, and cleans up when the last attachment or shell exits. Also contains
  the raw Unix-socket client.
- `src/pulse/broker.py` — detached broker process started on first attach.
- `src/pulse/cli.py` — `pulse host`, `pulse join` and `pulse space`. The
  terminal side of `space` puts the local TTY in raw mode and relays bytes;
  `Ctrl+]` detaches.

For a shared shell, the first attachment launches a per-account broker in the
background; it exits when the room ends (last attachment leaves, the shell
exits, or no one joins before the idle timeout). Identity is the name from
`--name` (mapped from your SSH key via the forced command), and operating
system permissions remain those of the shared Unix user.

The original idea notes are in [`../VISION.md`](../VISION.md) and
[`../DESIGN.md`](../DESIGN.md); the shared Ink note and presence design is in
[`../PRESENCE.md`](../PRESENCE.md).

## Exit status

`pulse` with no arguments prints usage and exits `0`. A command that cannot
run (no interactive terminal, bad note, refused connection) exits `1`; a usage
error (unknown option, bad argument, out-of-range port) exits `2`. Inside a
shared page, `Ctrl+C` quits the room cleanly, so the process exits `0`; an
interrupt outside the UI exits `130`.

## Tests

```sh
python3 -m pytest -q
python3 -m ruff check src tests
```

The suite covers document convergence, real loopback client/server sync, veil
behaviour, note seeding and atomic save, shared-shell PTY multiplexing,
late-join replay, shared cwd/env/stdin, terminal sizes, duplicate names,
`Ctrl+C` interrupts, shell exit status, background-job cleanup, rendering, CLI
errors, and headless Textual app sessions for the shared page.
