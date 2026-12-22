# Pulse

Write together in one shared terminal page, or in one real shell.

Pulse is for two people using the same place at the same time. A shared page
opens one live Markdown document and shows each person's cursor while the
sentence is still being made. A shared shell attaches both people to one real
shell on a shared Unix account: same prompt, screen, scrollback, working
directory and jobs.

Neither is a chat app. There are no messages, message bubbles, read receipts,
typing indicators, history or notifications.

```text
share  pulse join 192.168.1.24:4747   ·   you  hans   ·   with  Mira

The thing I wanted to say is

I keep starting this sentence▌
and I think I mean▌ it
```

## Install

Requires Python 3.10+.

```bash
pipx install git+https://github.com/oct9bre/pulse-cli.git
```

Pulse is also installed automatically with [Ink](https://github.com/oct9bre/ink)
so that Ink's `ink share` / `ink join` rooms work out of the box.

From a checkout:

```bash
pipx install .
```

## Shared page

On your machine:

```bash
pulse host
```

It listens on port `4747` and prints the command your partner runs:

```bash
pulse join 192.168.1.24:4747
```

Both terminals now show the same page; each `▌` is a live cursor, yours in
cyan and theirs in another colour. `--name` sets the label beside your cursor.
Use `F2` to veil unfinished text, and `Ctrl+Q` or `Ctrl+C` to leave.

A room can open straight onto a Markdown file:

```bash
pulse host --note ~/Writing/Dear Old Friend.md
```

The host seeds the page from the note and writes the converged text back
atomically when it quits. The guest never receives the path and writes nothing
to disk.

## Shared shell

With one shared Unix account, `pulse space` starts a single real shell on a
pseudo-terminal and lets both terminals attach to it:

```bash
pulse space --name omar      # terminal 1, or over SSH
pulse space --name zineb     # terminal 2
```

Both see the same prompt and screen. Commands, `vim`, job control, pipes and
`Ctrl+C` work as usual. `Ctrl+]` detaches your terminal; `exit` or `Ctrl+D`
closes the shell for everyone. See the SSH setup and limits in the docs.

## More

- [Shared page](docs/shared-page.md) — note mode, options, controls and the veil
- [Shared shell](docs/shared-shell.md) — two terminals, SSH forced commands,
  detaching and limits
- [How it works](docs/how-it-works.md) — internals, trust boundaries, what
  Pulse does not save, exit codes and tests
- [`VISION.md`](VISION.md), [`DESIGN.md`](DESIGN.md), [`PRESENCE.md`](PRESENCE.md)
- [`CHANGELOG.md`](CHANGELOG.md)

## Development

```bash
git clone https://github.com/oct9bre/pulse-cli.git
cd pulse-cli
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q
python -m ruff check src tests
```

## License

MIT
