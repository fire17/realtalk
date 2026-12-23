# realtalk events, version 1

Everything said in a realtalk conversation is published as events. Any program, agent or harness can receive them and answer back.
realtalk does not know or care who is listening.

## Receiving

Pick whichever fits your harness. All of them give every event once, in order, and resume where they stopped.

**0. Straight into an agent's conversation**, for any agent realtalk can see (`realtalk agents`). Nothing has to run on the agent's side:

```bash
realtalk connect lab --agent "the agent's name or id"
```

**1. A stream**, for a harness that watches a process (Claude Code's Monitor, a tmux pane, a shell pipe):

```bash
realtalk listen --as lab
```

One line per finished turn: `[realtalk 128 17:35:02] user: what I said`. Runs until stopped. `--json` prints the raw event.

**2. Wait for the next one**, for a harness that wakes when a background command ends (Codex, any agent loop):

```bash
realtalk listen --as codex --wait
```

Prints everything said since last time and exits 0. Run it again to wait again. `--timeout 600` exits with 3 if nothing was said.

**3. A push**, for a program that cannot stay running:

```bash
realtalk connect notes -- /path/to/command its args
```

realtalk runs the command for each event, with the JSON on stdin and the text in `$REALTALK_TEXT`. Exit 0 means received. Anything
else is retried, in order, for as long as realtalk is open. `realtalk disconnect notes` ends it.

### What a listener gets is the user's choice

Like a mute switch, per listener: `realtalk hears lab all`, `asked` or `nothing`. In realtalk, L switches between everything and only what is handed over.

- `all`: everything the user says, plus tasks.
- `asked`: only tasks handed to it by name (`kind` is `task`, with the task's id in `task`). Answer with `realtalk reply TASK "…"`, or, for an agent, just answer.
- `nothing`: nothing.

It is decided when something is said and written in the event's `to`. Words said while a listener was off never reach it later.

By default you get what the **user** says. `--only user,assistant,tool` asks for more. `--from start` or `--from 120` replays.

## Answering

```bash
realtalk event --from lab "The build is green."      # it tells the user, in its own words
realtalk context --from lab "The port is 8080."      # it knows, and says nothing
realtalk say "Exact words, read aloud."
realtalk ask "Ship it?" yes no                       # prints the answer
```

These need realtalk to be open; they exit 1 with a reason when it is not.

## The event

```json
{"v": 1, "id": 128, "t": 1798039936000, "from": "realtalk", "kind": "user", "text": "…", "session": "3f0c…", "source": "voice", "held": false}
```

| Field | Meaning |
|---|---|
| `v` | contract version. New fields may appear in version 1; existing ones never change meaning |
| `id` | counts up by one, for ever. Use it to detect a repeat |
| `t` | milliseconds since 1970 |
| `kind` | `user`, `assistant`, `tool`, `task` or `state` |
| `to` | the listeners it was meant for |
| `text` | the exact words. For `assistant`, only what was really heard aloud |
| `session` | one conversation |
| `source` | `voice` or `typed` (user only) |
| `held` | said while on hold (user only) |

## Promises

- **Nothing is skipped.** A named listener that was away gets what it missed when it returns.
- **Once, unless something crashes.** If a listener dies between printing and moving its bookmark, it can see one event twice, with the same `id`.
- **Nothing said to a closed mic is published**, because it is never heard.
- **Local only.** Events live in `~/.realtalk/events.jsonl`, readable only by you. Nothing is sent over a network by realtalk itself.

`realtalk listeners` shows who is connected, who is live, and how many events each has waiting.
