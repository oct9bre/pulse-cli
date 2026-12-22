# Shared page

Two people open the same page and watch each other's cursor while the sentence
is still being made.

## Run it on the same network

Install Pulse on both machines. On your machine:

```bash
pulse host
```

Pulse listens on port `4747` and prints the command your partner runs:

```text
pulse join 192.168.1.24:4747
```

On her machine:

```bash
pulse join 192.168.1.24:4747
```

Use `--name` to choose the label shown beside your cursor:

```bash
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

## Open a note

A room can open straight onto one Markdown file:

```sh
pulse host --note ~/Writing/Dear Old Friend.md
```

The host reads the note to seed the page, and both writers see its name quietly
in the status line:

```text
note  Dear Old Friend.md   ·   share  pulse join 192.168.1.24:4747   ·   you  hans
```

The guest never receives the path and has no filesystem access. When the host
quits, the converged page is written back to that same file atomically: a
temporary file in the same directory is flushed and renamed over the note, so a
crash or a full disk leaves the previous version intact. If nothing changed,
the file is not touched. The note can also be a file that does not exist yet;
it is created on exit only if someone wrote something.

## Controls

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
