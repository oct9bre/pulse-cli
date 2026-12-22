# Pulse

Pulse is two shared terminal experiences for two people:

- **Shared page** (`pulse host` / `pulse join`) — write in one live document
  and watch each other's cursor form the sentence.
- **Shared shell** (`pulse space`) — attach to one real shell session on a
  shared Unix account: one prompt, one screen, shared scrollback, working
  directory, environment and jobs.

Neither is a chat app. There are no messages, message bubbles, read receipts,
typing indicators, history, or notifications.

## Install

Requires Python 3.10+.

Pulse is installed automatically with [Ink](https://github.com/oct9bre/ink) so
that Ink's `ink share` / `ink join` rooms work out of the box. To use Pulse on
its own (shared page or shared shell):

```bash
pipx install git+https://github.com/oct9bre/pulse-cli.git
```

From a checkout:

```bash
pipx install .
```

For development:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

Verify:

```bash
pulse --help
```

## Shared page

Two people open the same page and watch each other's cursor while the sentence
is still being made.

```text
share  pulse join 192.168.1.24:4747   ·   you  hans   ·   with  Mira

The thing I wanted to say is

I keep starting this sentence▌
and I think I mean▌ it
```

(Each `▌` is a live cursor: yours in cyan, theirs in another colour.)

## Open a note

A room can open straight onto one Markdown file:

```sh
pulse host --note ~/Writing/Dear Old Friend.md
```

The host reads the note to seed the page, and both writers see its name
quietly in the status line:

```text
note  Dear Old Friend.md   ·   share  pulse join 192.168.1.24:4747   ·   you  hans
```

The guest never receives the path and has no filesystem access. When the host
quits, the converged page is written back to that same file atomically: a
temporary file in the same directory is flushed and renamed over the note, so
a crash or a full disk leaves the previous version intact. If nothing changed,
the file is not touched. The note can also be a file that does not exist yet;
it is created on exit only if someone wrote something.

## Run it on the same network

Install Pulse on both machines (see [Install](#install)).

On your machine:

```sh
pulse host
```

Pulse listens on port `4747` and prints the command your partner runs:

```text
pulse join 192.168.1.24:4747
```

On her machine:

```sh
pulse join 192.168.1.24:4747
```

Use `--name` to choose the label shown beside your cursor:

```sh
pulse host --name hans
pulse join 192.168.1.24:4747 --name Mira
```

Options:

| Command | Options |
| --- | --- |
| `pulse host` | `--port/-p PORT` (default `4747`), `--bind ADDRESS` (default `0.0.0.0`), `--name/-n NAME`, `--note FILE.md` |
| `pulse join HOST[:PORT]` | `--name/-n NAME` (defaults to your OS username) |

If the machines cannot reach each other, check that both are on the same Wi-Fi
and that the host's firewall allows TCP port `4747`.

## Shared page controls

| Key | Action |
| --- | --- |
| printable keys | Insert at your cursor |
| `Enter` | New line |
| `Backspace` / `Delete` | Delete before / after cursor |
| Arrow keys, `Home`, `End` | Move your cursor |
| `F2` | Toggle the veil (on many laptops, `Fn+F2`) |
| `Ctrl+Q` or `Ctrl+C` | Leave |

## The veil

Pulse is meant to be witnessed, so the veil is open by default. Press `F2` when
you are not ready to show a sentence yet.

While veiled:

- your cursor dims to `▏` and stays where you left it;
- what you type stays on your own screen only;
- the other writer cannot see the draft.

Press `F2` again to release it. Everything you wrote appears on the shared page
at once, in its proper position.

## Shared shell (SSH or two terminals)

One Unix account is the room, and Pulse attaches both people to **one real
shell session**. The broker runs a single shell on a pseudo-terminal and relays
its raw input and output over a per-account Unix socket. Both terminals see the
same prompt, screen, scrollback, working directory, environment, aliases,
shell functions, and jobs.

Try it on one machine with two terminals:

```sh
# terminal 1
pulse space --name omar

# terminal 2
pulse space --name zineb
```

Both terminals now show the account's normal prompt. Typing in either one
appears on both screens at the one shared cursor. For example, if `omar` types
`cd projet`, `vim notes.md`, or `export FOO=1`, both are now in that same shell
session.

- It is a real interactive shell, not a command runner. `vim`, `less`, `top`,
  prompts that read input, `Ctrl+C`, `Ctrl+Z`, job control, pipes, and shell
  builtins all work as usual.
- Both people type into the same prompt. Simultaneous typing interleaves at
  that one cursor; there are no per-person input lines, colours, or command
  attribution.
- `Ctrl+]` detaches your terminal. The shell keeps running if someone else is
  still attached; if you were the last, the room ends and the shell is closed.
- Typing `exit` or `Ctrl+D` exits the shell for everyone and ends the room.
- A late attachment clears its own terminal and gets a replay of recent shell
  output (up to about 2 MiB) so it joins the existing session rather than a
  blank screen. Replay is raw terminal output; an already-running full-screen
  program may not redraw perfectly until it redraws.
- Names must be different. `--name` identifies the attachment (and is used by
  the SSH key mapping below); the shell's prompt itself is unchanged.
- The pseudo-terminal uses the smallest attached terminal size, and grows when
  a smaller attachment leaves.
- The shared shell starts in the first attachment's working directory, using
  the account's shell from `/etc/passwd` (or `PULSE_SPACE_SHELL` when
  opening a new room).
- Closing the last attachment ends the room and stops its shell, including
  background jobs started in it. Pulse keeps no transcript after that, though
  the shell may write its own history file (for example `~/.bash_history` or
  `~/.zsh_history`) according to the account's shell configuration.

### Through SSH

Create one shared Unix account (for example `space`) and install Pulse so
`pulse` is on that account's `PATH`. Give each person their own SSH key, and map
each key to a forced command in `~space/.ssh/authorized_keys`:

```text
command="pulse space --name omar",no-port-forwarding,no-agent-forwarding,no-X11-forwarding ssh-ed25519 AAAA... omar@laptop
command="pulse space --name zineb",no-port-forwarding,no-agent-forwarding,no-X11-forwarding ssh-ed25519 AAAA... zineb@laptop
```

Then each person runs:

```sh
ssh space@your-server
```

and lands directly in the shared shell. Do not use `restrict` or `no-pty` on
those keys: Pulse needs a TTY. If `pulse` is not on the account's `PATH`, use
its full path in `command=`.

The shared uid is a trust boundary, not a security boundary: both people can
read, edit, and delete everything in `space`'s home, run anything as `space`,
and observe everything either types. Use it with someone you trust, and use a
container or VM for a public server. Private SSH keys stay on your own
machines.

### Shared shell limits

- One shared shell means concurrency is whatever the shell gives you: there is
  one prompt and one screen, and simultaneous input interleaves.
- Terminal size follows the smallest attached window; a smaller attachment
  joining will make the shared PTY smaller for everyone.
- Output replay for a late attachment is the most recent 2 MiB of raw terminal
  output. Pulse does not emulate a terminal, so it does not keep a perfect
  screen history for full-screen programs.
- There is no reconnect. If an attachment drops, reopen `pulse space` (or
  reconnect SSH). If it was the last attachment, the room and shell have ended.
- The broker uses a per-account Unix socket (`$XDG_RUNTIME_DIR/pulse-space-UID.sock`,
  falling back to a private `/tmp/pulse-space-UID/space.sock` directory), mode
  `0600`. The `--socket PATH` option or `PULSE_SPACE_SOCKET` overrides it.
- The broker is started detached on the first attachment and exits when the
  room ends, or after a short idle timeout if nobody ever joins.
- The shared shell is a full interactive account shell: its rc files run and its
  configuration applies. Commands can change files in the shared account.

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

## How it works

The source is small enough to read in one sitting:

- `src/pulse/document.py` — a convergent character tree. Every inserted
  character remembers its left neighbour and has a Lamport-style id; deleted
  characters remain as tombstones so concurrent edits converge on both screens.
- `src/pulse/session.py` — the local-network TCP relay and the per-writer client
  state. Messages are newline-delimited JSON. The veil simply withholds a
  writer's edits until it is released.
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
- `src/pulse/cli.py` — `pulse host`, `pulse join`, and `pulse space`. The
  terminal side of `space` puts the local TTY in raw mode and relays bytes;
  `Ctrl+]` detaches.

For a shared shell, the first attachment launches a per-account broker in the
background; it exits when the room ends (last attachment leaves, the shell
exits, or no one joins before the idle timeout). Identity is the name from
`--name` (mapped from your SSH key via the forced command), and operating
system permissions remain those of the shared Unix user.

The original idea notes are in `VISION.md` and `DESIGN.md`; the shared Ink
note and presence design is in `PRESENCE.md`.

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

```sh
python3 -m pytest -q
```

The suite covers document convergence, real loopback client/server sync, veil
behaviour, note seeding and atomic save, shared-shell PTY multiplexing,
late-join replay, shared cwd/env/stdin, terminal sizes, duplicate names,
`Ctrl+C` interrupts, shell exit status, background-job cleanup, rendering, CLI
errors, and headless Textual app sessions for the shared page.
