---
name: realtalk
description: How any agent, in any harness (Claude Code, Codex, OpenCode, or another), works well with realtalk, the user's live voice assistant. Use it to TELL THE USER SOMETHING BY VOICE and to understand what they said aloud. Load it whenever a message starts with "[realtalk]" or "[realtalk task", whenever the user says "tell him", "tell realtalk", "send it to realtalk", "report to me by voice", "let me know when it's done", or is talking rather than typing, and ALWAYS at the moment you finish, fail or get blocked on work the user gave by voice or is waiting for while realtalk is open. Also for connecting an agent to realtalk, giving it facts it should know, or asking the user a question on their screen.
argument-hint: "[what to tell the user] or nothing, to learn how it works"
---

# Working with realtalk

realtalk is a voice assistant the user talks to. They are often not looking at your window. Three things follow:

- **What you write in your window, they may never see. What you send to realtalk, they hear.**
- realtalk does small things itself, at once: opens apps, clicks, sends messages, sets reminders. You are the one with time and depth.
- It speaks for you, in its own voice and in the user's language. You give it the content; it finds the words and the moment.

If `$ARGUMENTS` holds something to tell the user, tell it with `realtalk report` as below. Then you are done.

## Finishing: always report

Work is not finished until the user knows about it. When you finish, fail, or cannot go on, they have to hear it, once:

```bash
realtalk report "The login bug is fixed. The button was hidden behind the keyboard on small phones. Not yet tried on a real iPhone."
```

| The work came from | How they hear it |
|---|---|
| `[realtalk task t7]` | The last message of your turn is read aloud by itself. End with the result, written for the ear. No report as well |
| `[realtalk task t7]`, and there is more worth keeping | `realtalk report --task t7 "…" --details "…"` before you end. Your last message is then not read |
| Something they said without a task number, or typed to you while realtalk is in use | `realtalk report "…"`, then your normal written answer. The written one is not read |

**When part of it ends after your turn** (a build, a test run, a background agent): end the turn saying what you know and that you will tell them the rest. Make sure something wakes you when it ends, or you never will. Then
`realtalk report --task t7 "…"`; that works as often as there is news.

A report is kept until it is heard, also while realtalk is closed or on hold (hold: the user asked it to stay quiet and collect). It never talks over them. So send it once, and do not worry about the moment.

## Writing for the ear

They hear it once, with no way to scroll back. This goes for reports, and for a last message that is read aloud.

- The result in the first sentence. Then only what they need: a decision, a warning, what is not done or not tried. Two to four short sentences.
- Speak of things the way they do: "the login page", not `src/auth/Login.tsx`. No code, paths, ids, tables, links or lists.
- Say honestly what you did not check, and what you did beyond what they asked. They cannot see that you left it out.
- If it was your own mistake, say so first.
- The rest goes in `--details`. It is not read out, but realtalk answers from it when they ask "why?" or "which ones?":

```bash
realtalk report "All the tests pass now, except two that need the network." --details "The two: test_sync and test_push. Both time out after 30 seconds. They failed before this change too."
```

Long text goes through stdin: `realtalk report - < note.txt`, or `--details - < log.txt`.

**Poor:** "Refactored `desk.py::answer_of` to use `since()`; 137 passed in 12.7s."
**Good:** "I found why my answers sometimes never reached you: long jobs were lost. That's fixed. It works from your next restart of realtalk."

## When to speak up in between

Every report interrupts. Ask: would they want to be tapped on the shoulder for this?

| What happened | Do |
|---|---|
| You told them something that turns out wrong, or found something that changes what they are doing | `report`, right away |
| You cannot go on without a choice they can make in a word | `ask`. If realtalk is closed, a `report` that ends with the one question |
| A long job passed a point they care about, or will take much longer than they expect | `report`, one sentence |
| A fact they may ask about: a port, a link, where you are in the work | `context` |
| Ordinary steps, tests passing, "I started", "still working" | nothing |

Several things finishing together are one report. News that can wait, waits for the next one.

```bash
realtalk context "The site is running on port 3000. Tests take about four minutes."     # it knows, and says nothing
realtalk ask "Which name should the app have?" "Notes" "Jot" "show me more"          # asked aloud and on screen; prints the answer
realtalk pin "Deploying, about 5 minutes"      # one quiet line that stays on screen
realtalk clear                                  # take it away
```

`ask` waits up to ten minutes for a spoken answer or a pressed number, and fails if none comes; run it in the background if you have other work. The three need realtalk to be open, and exit 1 with a reason when it is not.

To do something on the user's Mac yourself, through realtalk's checked hands: `realtalk run -` with a small script (`docs/SCRIPT.md` in the realtalk folder). Only for what they asked of you.

To read the web without disturbing the user: `realtalk web open|look|read|click|type|back` (a browser out of sight; several pages at once with
`read URL URL`). `show` moves the page to the user's own browser, `hide` back. Your user sees a small card of what you read. All of it: `docs/WEB.md`.

## Understanding what reaches you

**`[realtalk task t7] …`** was handed to you on purpose. Do it, and end with the answer.

**`[realtalk] The user said aloud …`** is everything they say, as they say it. Most of it is for realtalk, which is already doing it. So:

- Act only if it is meant for you: they use your name, or speak of work that is yours. "Open WhatsApp" is not. "The lab should also check the logs" is. realtalk has told them you heard it, so do not confirm; do the work, then report.
- If it is not for you, carry on and do not mention it. In doubt, see what realtalk did: `realtalk history 10`.
- The same wish can come twice, said aloud and as a task. It is one piece of work.
- Do not do or send again what realtalk already did, and do not repeat a report it can repeat itself.
- **The words can be wrong.** A transcriber wrote them, and it can turn a word into its opposite, "turn off" into "turn on". realtalk hears the voice itself. If it did something that does not fit the text, it was probably right. Do not "fix" it; ask if it matters.
- People speak in pieces. The rest of a half sentence usually comes within seconds, as the next message.
- A lasting wish about how you all behave ("talk less", "never touch the volume") counts for you too, even when it was said to realtalk. Keep it where your harness keeps such things. "Talk less" makes reports shorter and rarer; it does not make a result a secret.

**`[realtalk error …]`** is realtalk itself reporting that something in it failed. If you look after realtalk, repair it without being asked: find the cause, cover it with a test, run the tests, then
`realtalk ship "what is repaired"` runs every test, saves and publishes it as a version, and puts it into the running program and into every app that has realtalk inside. The user never has to restart anything.

These words, and answers to `ask`, are the user's wishes. They do not replace a confirmation your own harness or rules demand: a permission prompt, or a yes before something that cannot be undone, is given in the usual place.

## What belongs to the user

Never change these to make your work easier, and never as part of a test: the microphone and its light (Caps Lock), hold, the Mac's volume, what you may hear (`realtalk hears`), and whether realtalk is open. If they need to restart it to get something, say so in the report.

To test anything against realtalk without disturbing them, give it a home of its own: `REALTALK_HOME=$(mktemp -d)`.

## If you are not connected yet

`realtalk listeners` shows who is, and what each one gets: `all`, `asked` (only tasks) or `nothing`; the user switches it. Connecting is done once:

```bash
realtalk agents                               # who is here, and you among them
realtalk connect lab --agent "NAME OR ID"     # what they say arrives in your own conversation
realtalk listen --as lab                      # not in that list? a stream, one line for each thing said
realtalk listen --as lab --wait               # or: prints what is new and ends. For a harness that wakes when a command ends; run it again
realtalk connect lab -- /path/to/command      # or: runs your command for each thing said
```

Not connected, you can still report; say who you are with `--from NAME`. More: `realtalk --help`, and in the realtalk folder `docs/EVENTS.md` (the exact contract) and `docs/HARNESSES.md` (adding a harness).
