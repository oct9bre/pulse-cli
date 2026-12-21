# Presence

> *Not a typing indicator. Someone staying in the room while you find the words.*

This is the design for the last piece of Ink: one note that two people can
write together, where each can feel the other is still there.

It is both an emotional contract and a technical direction.

---

## The Feeling

It starts with a small old feeling: seeing someone's little dot in a chat and
knowing they were there while you finished typing.

The dot was never the point.

The point was being awaited without being rushed. Someone had not left the
room while you searched for the words. That is what Pulse should recreate —
without turning it into a status, a timer, a notification, or a demand.

Presence in Pulse should answer one question:

> **Is someone here with me right now?**

Not:

> "Are they going to reply?"
>
> "How long have they been waiting?"
>
> "Did they read it?"

---

## The Scene

Two people open the same note.

Both have live cursors. One is moving; one is still. A quiet breathing mark in
the chrome says the other person is present — no name flashing for attention, no
sound, no badge.

Either person can write, erase, pause, or step away from the words. Either
person can lower a veil, draft privately, and lift it when ready. What appears
on the other screen is the sentence arriving, not a notification announcing
that a sentence is owed.

When the room closes, the note remains. The watching does not.

---

## What "Romantic" Means Here

Romance is not more animation, more emoji, or more features. In Pulse it is a
set of choices that make the room feel human:

- **One shared note, not two layers.** She is not writing a reply in a margin
  while you keep the real page. Both hands are in the same Markdown file. Her
  edits become part of the note's history — a duet, not a postcard.
- **Chosen exposure over constant visibility.** Raw drafting always visible
  sounds intimate, but it slides into surveillance and performance. The veil
  makes showing the unfinished sentence a gift, not an exposure.
- **Symmetry.** You see her cursor and presence; she sees yours. Either of you
  can veil, go quiet, step out, or leave. Neither is the performer and the
  other the audience.
- **Silence stays.** A pause is not absence and not rejection. The small mark
  of presence stays while nothing is typed. Pulse never fills silence with a
  prompt.
- **Memory is deliberate.** The live room is ephemeral. The note survives
  because it belongs to Ink and is saved like a note. History survives only
  when recording is kept, and it remembers whose hand made each change.

---

## Rules of Presence

1. **Presence, not status.**
   No "typing…", no read receipts, no last seen, no waiting counters, no
   streaks, no notification sounds. Presence is ambient: a quiet mark while
   the other person is in the room, gone when they leave.

2. **Both people hold the pen.**
   Both can insert, delete, move their cursor, and change the page. One
   shared buffer, converging to the same text on both screens.

3. **The veil belongs to both.**
   Either writer can hide their draft and let their cursor dim where they
   left it. Lifting the veil releases what was written at once, in its proper
   place. Nothing forces either person to be visible before they are ready.

4. **Silence is welcome.**
   The room never prompts someone to write, asks where they went, or treats a
   pause as a problem to solve.

5. **Share one note, not a vault.**
   A shared session exposes only the chosen note. It gives no access to
   `~/.ink`, a notes directory, a vault, or the filesystem.

6. **Invitation, not obligation.**
   The other person joins because they want to. Leaving is easy, quiet, and
   carries no score. Ink works offline alone; Pulse is an optional door.

7. **Memory is intentional.**
   The live session is not a transcript. Saving the note writes the shared
   Markdown; keeping a Replay of the session is a separate, clear choice and
   must name both authors.

---

## Technical Shape: Ink × Pulse

### One live buffer, one Markdown file

A note in Ink is opened as a Pulse room. Pulse owns the live shared buffer in
memory while the room is open; Ink owns the Markdown file on disk.

- The host seeds the room from the note's current text before inviting anyone.
- Both writers edit the same converged document through Pulse's character
  tree (`Document`), which already handles simultaneous inserts, deletes,
  tombstones, and cursor anchors.
- When the shared session saves or closes, the converged text is written to
  the Markdown file atomically — a temporary file beside the note, then a
  replace — so an interrupted save leaves the previous note intact.
- Pulse never touches the filesystem. Ink never leaks the notes directory.

### Two authors in Replay

Recho already records Ink editor changes as a `.story`. In a shared note the
history has two hands, so it must not silently merge them into one anonymous
author.

- Every operation carries its writer's identity (the relay already stamps
  inserts and deletes with an `actor` id).
- The recording keeps both names and colors, so Replay can show whose pause,
  deletion, or sentence it was.
- If authorship cannot be preserved, the session must say so rather than
  writing a misleading single-author Replay.
- Plain Markdown remains the source of truth. `.story` remains optional history
  beside it.

### Presence transport

Presence is derived from the open connection, not stored as a status.

- Pulse's session already broadcasts participant join/leave, cursor, and veil
  state. Those events are enough for a breathing presence mark.
- Cursor updates are anchored to character ids, so both people's positions
  stay sensible while the other types or deletes.
- A writer's veil withholds their edits from the shared page until released;
  the other side may see that they are present and veiled, but not the draft.
- On disconnect, the participant leaves and the presence mark fades quietly.
  No last-seen time is written down.
- Presence rendering should be client-side and restrained: a small mark and a
  cursor, never a stream of notices.

### Saving and the room lifecycle

- The host owns the file and the room. A guest gets a snapshot of the note and
  a live connection; the guest never receives filesystem access.
- When both are done, the host saves the converged note atomically, and the
  ephemeral room disappears.
- If the host's connection or process ends, the room ends; Ink must not leave
  the guest believing they are editing a saved file. Save before closing and
  show an honest disconnected state if the room ends unexpectedly.
- Existing Ink behavior stays intact: Ink without Pulse is still a complete,
  local, offline writing room.

### Trust boundary

Pulse's shared page is currently plaintext TCP on the local network with no
authentication: anyone who can reach the port can join. That is acceptable
only on a network both people trust.

- Bind explicitly and share the address directly; do not broadcast or list
  rooms publicly.
- Do not expose a vault or any path other than the one chosen note.
- For anything beyond a trusted LAN, use SSH/VPN or add real authentication
  and encryption before calling it private. A shared note is not remote file
  access.
- A room token/invitation secret fits Pulse's spirit better than accounts or
  a cloud service.

### Smallest first slice

Before building a new editor or a cloud service, prove the feeling with the
smallest loop:

1. Start a room from one existing Markdown note in Ink.
2. Join from a second terminal; both see the seeded text.
3. Both edit live; cursors and a quiet presence mark are visible; both can
   veil and reveal.
4. Save the converged text atomically back to the same note.
5. Record both authors in the note's history when recording is kept.
6. End the room; no chat history, notifications, presence archive, or vault
   access remains.

That is the whole feeling in miniature: two cursors, one page, someone staying
while the words are found.

---

## Non-goals

Pulse × Ink is not:

- a chat application, comments system, or message log
- a "typing…" indicator or online-status dashboard
- notifications, read receipts, waiting timers, or streaks
- a shared vault, file browser, or remote shell
- automatic recording of every session without consent
- a cloud service or account system
- surveillance of who watched, when, or for how long

---

## The Test

If a feature makes the room feel watched, cut it.

If a feature makes silence feel like waiting, cut it.

If a feature makes one person the audience and the other the performer, cut it.

If a feature measures presence instead of letting it simply be there, cut it.

The page should feel less like *"someone is watching me write"* and more like
*"someone is here while I write."*
