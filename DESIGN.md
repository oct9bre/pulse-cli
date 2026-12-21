# Pulse Design

> Internal architecture and design philosophy.

---

# Core Principle

Pulse is **not a chat application.**

Pulse is a shared writing experience.

The goal is not to send messages.

The goal is to let two people experience the birth of those messages together.

---

# Philosophy

Traditional messaging delivers information.

Pulse delivers presence.

The recipient does not receive a finished message.

They witness it becoming.

Silence becomes part of the conversation.

Hesitation becomes visible.

Words are experienced before they become permanent.

---

# Design Goals

- Human first
- Minimal
- Real-time
- Quiet
- Intimate
- No distractions
- Emotion through interaction
- Respect silence

---

# Architecture

```
        Writer A

            │

            ▼

      Pulse Recorder

            │

            ▼

       Event Stream

            ▲

            │

      Pulse Recorder

            ▲

            │

        Writer B
```

Both users are connected through a shared event stream.

No one sends "messages."

Both people experience events.

---

# Relationship with Echo

Echo is local.

Pulse is shared.

```
Echo

You
↓

Recorder
↓

.echo
↓

Replay

------------------------

Pulse

You

↓

Live Events

↓

Someone Else
```

Echo preserves memory.

Pulse preserves presence.

---

# Communication Model

Traditional chat

```
User

↓

Message

↓

Recipient
```

Pulse

```
User

↓

Events

↓

Shared Experience

↓

Memory
```

The final text is only one layer.

---

# Event Stream

Everything becomes an event.

Examples

```
Insert

Delete

Pause

Cursor Move

Selection

Replace

Undo

Redo

Typing Speed

Idle

Commit
```

Both users receive identical events.

---

# Writing Session

A session begins when both people enter Pulse.

```
Session

├── Participants
├── Timeline
├── Events
├── Metadata
└── State
```

---

# Shared Cursor

Each participant has a visible cursor.

The cursor should feel alive.

Subtle animation.

Never distracting.

Presence matters.

---

# Silence

Silence is a first-class feature.

If neither user types...

Nothing happens.

The interface should never pressure people to write.

Silence is communication.

---

# Presence

Pulse should constantly answer one question:

"Is someone here?"

Not through online indicators.

Through behavior.

Examples

```
Typing

Pausing

Thinking

Deleting

Breathing room
```

Presence emerges naturally.

---

# Replay

Every shared session may become an Echo recording.

```
Pulse Session

↓

Event Stream

↓

.echo
```

Users may replay important conversations later.

---

# Privacy

Pulse never assumes recording.

Recording must always be intentional.

Possible modes

```
Temporary

Session disappears after closing.

------------------------

Saved

Session becomes an Echo recording.

------------------------

Encrypted

Only participants can decrypt.

------------------------

Shared Archive

Stored permanently.
```

---

# Atmosphere

Pulse should feel...

calm

warm

quiet

safe

slow

No notification sounds.

No unread badges.

No popups.

No advertisements.

No engagement tricks.

---

# Visual Language

The interface should breathe.

Large whitespace.

Soft colors.

Gentle animations.

Minimal chrome.

Words remain the focus.

---

# Emotional Design

Pulse should never say:

"You are sad."

Instead it reveals behavior.

Examples

Long pause.

Repeated deletion.

Typing bursts.

Sentence rewritten five times.

The user interprets the meaning.

---

# Shared Writing

Both participants can write.

Both participants can erase.

Both participants influence the same space.

Writing becomes collaborative thought.

---

# Modes

## Conversation

Traditional exchange.

---

## Letter

One writer.

One observer.

The observer watches the letter being born.

Only after completion may they reply.

---

## Memory

Replay previous shared sessions.

---

## Reflection

Read without replay.

Clean version.

---

## Echo

Watch the conversation unfold exactly as it happened.

---

# Networking

Pulse should treat networking as infrastructure.

The emotional experience should never depend on the protocol.

Possible implementations

- Local
- LAN
- Internet
- Self-hosted
- Relay server

The application should abstract this completely.

---

# Future Features

Shared journals

Long-distance letters

Voice synchronization

Music synchronization

Shared reading

Ambient environments

Terminal support

Desktop application

Web application

Mobile companion

---

# Design Philosophy

Pulse is not trying to replace messaging.

It explores a different question.

"What if communication preserved uncertainty instead of hiding it?"

The goal is not faster conversation.

The goal is more human conversation.

---

# The Pulse Ecosystem

```
           Ink

    Personal Writing

            │

            ▼

          Echo

   Memory & Replay Engine

            │

            ▼

          Pulse

 Shared Writing Experience
```

Ink asks:

"What do I want to say?"

Echo asks:

"How did I arrive there?"

Pulse asks:

"What does it feel like to arrive there together?"

---

> "A message tells you what someone wrote.

> Pulse lets you witness them finding the courage to write it."
