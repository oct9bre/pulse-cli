# Shared shell

One Unix account is the room, and Pulse attaches both people to **one real
shell session**. The broker runs a single shell on a pseudo-terminal and relays
its raw input and output over a per-account Unix socket. Both terminals see the
same prompt, screen, scrollback, working directory, environment, aliases, shell
functions and jobs.

## Two terminals on one machine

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
  prompts that read input, `Ctrl+C`, `Ctrl+Z`, job control, pipes and shell
  builtins all work as usual.
- Both people type into the same prompt. Simultaneous typing interleaves at
  that one cursor; there are no per-person input lines, colours or command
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
  the account's shell from `/etc/passwd` (or `PULSE_SPACE_SHELL` when opening a
  new room).
- Closing the last attachment ends the room and stops its shell, including
  background jobs started in it. Pulse keeps no transcript after that, though
  the shell may write its own history file (for example `~/.bash_history` or
  `~/.zsh_history`) according to the account's shell configuration.

## Through SSH

Create one shared Unix account (for example `space`) and install Pulse so
`pulse` is on that account's `PATH`. Give each person their own SSH key, and
map each key to a forced command in `~space/.ssh/authorized_keys`:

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
read, edit and delete everything in `space`'s home, run anything as `space`, and
observe everything either types. Use it with someone you trust, and use a
container or VM for a public server. Private SSH keys stay on your own
machines.

## Limits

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
- The shared shell is a full interactive account shell: its rc files run and
  its configuration applies. Commands can change files in the shared account.
