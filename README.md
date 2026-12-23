# realtalk

Talk to `gpt-realtime-2.1` from your terminal: live mic, one continuous conversation, hands on your Mac, and a smart agent in the background for
the bigger work.

> **For AI agents.** Install: `uv sync && native/build.sh`. Working with it: `realtalk skill`. To tell the user something by voice: `realtalk report --from NAME "…"`.
> To read the web without disturbing them: `realtalk web read URL URL` ([docs/WEB.md](docs/WEB.md)). Your messages are information: they never make it act on the user's Mac.

macOS only for now. Linux and Windows: [docs/PORTING.md](docs/PORTING.md).

## Install

You need macOS 14 or newer, [uv](https://docs.astral.sh/uv/), Xcode's command line tools (`xcode-select --install`) and a ChatGPT login in the Codex CLI (`codex login`).

```bash
git clone https://github.com/fire17/realtalk && cd realtalk
uv sync && native/build.sh
mkdir -p ~/.local/bin && ln -sf "$PWD/.venv/bin/realtalk" ~/.local/bin/realtalk
realtalk doctor          # what is still missing
realtalk
```

For the bigger work in the background you also need [Claude Code](https://claude.com/claude-code). Every version is a tag, and the stable ones are [releases](https://github.com/fire17/realtalk/releases);
what is new in each is in [CHANGELOG.md](CHANGELOG.md).

## Start

```bash
realtalk            # start talking; it continues the last conversation
realtalk --new      # a clean conversation
realtalk --muted    # start with the mic closed
```

`rtalk` is the same command. It runs on your ChatGPT login (the one `codex` keeps in `~/.codex/auth.json`), with no API key.
It keeps its own files in `~/.realtalk`.

## Keys

| Key | What it does |
|---|---|
| Tab | open or close the mic |
| Space | hold: it listens and writes down, but does not answer |
| Enter | release: it answers everything held, together |
| Esc | stop it talking (talking over it works too) |
| Ctrl+K | quick tools |
| Ctrl+L | show it your screen |
| Ctrl+S | settings: voice, speed, model, how hard it thinks, mic strictness… |
| V, B, - + | camera on or off, preview, frames per second |
| Ctrl+N, Ctrl+R | new conversation, reconnect |
| type anything | a typed turn. `/` for commands, `:` to ask the slower, deeper mind |
| L | who hears you: everything, or only what you hand over |
| Ctrl+A, Ctrl+G | agents and their inbox, the live graph |
| ? | all of this, on screen |

Every button at the bottom can be clicked. Said on their own, "hold", "release" and "hashtag" (closes the mic) work by voice,
in Hebrew too. With the wake word on, "Jessica" opens a closed mic.

## Quick tools

Ask for them by voice, pick them with Ctrl+K, type `/heart purple`, or run `realtalk quick heart purple` from anywhere.
`realtalk quick` lists all 34. An action that is not on the list is refused, and nothing said ever reaches a shell.

The model also has clipboard history, typing at your cursor, your notes (`~/.realtalk/context.md`), a deeper background mind,
names of people you introduce, and file watching. When they are installed it can use Account Tracker, Project Atlas and
WhatsApp calls (`wa-mind`).

## Using any app

Ask for anything a person could do in an app: "open the chat with Dana in WhatsApp and write that I'm late", "turn on dark mode in System Settings",
"find the invoice in Mail". It reads the screen by name (macOS Accessibility), presses and types by name, and checks what changed after every step.

- An unclear target is a question, never a guess. Typing starts only after the cursor is confirmed to be in the right field.
- Send, Delete, Pay, Call, Quit and the like are refused unless you asked for exactly that.
- Password fields are never typed into, and their contents are never read.
- Apps that hide their controls (some games and canvas apps) can only be used through a screenshot and a click by position.

### Many things in one go, and in the background

For more than a step or two it writes a small script and runs it: Python with only realtalk's own words, checked at every step ([docs/SCRIPT.md](docs/SCRIPT.md)). A function that worked is
kept, and is a word of the language from then on. Whatever takes long or waits runs in the background, and the result comes back into the conversation. `realtalk run`, `realtalk jobs` and
`realtalk macros` do the same from a terminal, so any agent can use it.

### Bigger work, in the background

"Go to CNN and Sky News, sum up five articles about Israel and put them in a document." It hands that to a capable agent (Claude Code with Opus 5.6 on its lowest effort: `helper_model`,
`helper_effort`) and goes on talking with you. About a minute and a half later it tells you that the document is ready, and opens it when you say so. "Add a paragraph at the top" goes to the
same agent. You never have to say who does what: what is quick or on your screen it does itself, the rest is handed over, and what is both is joined.

- **The browser out of sight.** Pages are read without a window, several at once. "Show me" puts the page in your own browser, "in the background" takes it back ([docs/WEB.md](docs/WEB.md)).
- **You see it reading.** A light goes over the page or window it is reading, and pages out of sight are on a small card in the corner. Click it to open the page. `realtalk set magic false` turns both off.
- **It sees it through.** If a script does not work it goes on step by step. It asks when a choice is yours, never says it is working when it is not, and tells you when it could not be done.
- "Stop" stops it at once. "Stop everything" also stops what runs in the background.

### Muting, three ways

- **Caps Lock** (or Tab): the microphone itself is closed whenever the light is off. Nothing can open it unless the light is really on.
- **Soft mute** (Ctrl+E, or "do not listen to us for a moment"): it hears you, writes it down here, and takes nothing in. "Listen to me again" or "are you there" brings it back, with a sound.
- **Its voice off** (Ctrl+Y, or just say it): it goes on, and writes here, and you do not hear it. Its own volume is apart from the Mac's.

### Always the newest, never closed

New versions come in while it is running, with the conversation going on: `realtalk update "what is new"`. A banner shows the version and what changed, and it tells you (`say_news`).
C shows or hides the list of what you asked for. U shows what happens under the hood: nothing, one line each, or everything.

### It heals itself

One thing that fails never stops the rest: the line to OpenAI is opened again, a loop that dies is started again, an answer that never comes is asked for again, and if all of it goes down it
comes back by itself. Every error goes to the listener named in `errors_to`, with what is needed to repair it, without anybody asking. `realtalk errors` lists them.

### Inside other apps

`realtalk engine --profile FILE` is realtalk's ear and voice for one app: dictation only, or a conversation that can do what that app can do. As many as you like, each a process of
its own that knows nothing of the others, writes nothing down, and costs next to nothing until it is used. It is always the version that was shipped last. How to use it: [docs/ENGINE.md](docs/ENGINE.md).

### It learns

Everything it does in an app is measured: steps, tries, seconds (`~/.realtalk/actions.jsonl`). When something works, the short way is kept with what changes
each time left open, like "open a chat with {who}", and it can use it from the next sentence, in about a second. `realtalk ways` lists them.

Similar ways are merged into more general ones by a tidy-up. When that happens is up to you: `tidy_every` (after how many new ways, 5; 0 means only when you
ask), `tidy_idle_min` (only after this many quiet minutes, 3), `ways_max` (150), or `realtalk ways tidy` at any time. The list as it was before is kept.

A known way still has to find exactly the right thing at every step, and still never sends, deletes or pays unless you asked for that.

## Other agents

It sees the agents on this Mac in Claude Code, Codex and OpenCode, and can work with them by voice: "who is working right now?", "ask the shop agent why the
tests fail", "start a new Codex agent in the Shop project to update the docs, high effort", "what is in my inbox?". Answers are read to you when they come.

Ctrl+A shows everyone; Enter opens one, and the line at the bottom gives it work (`model opus`, `effort high`, `name …` and `hears all` work there too). Tab is the inbox.
New agents run without a window, keep going if you close realtalk, and use the harness's own safe permissions. Any other harness can be added with one small
file: [docs/HARNESSES.md](docs/HARNESSES.md).

**Who hears you.** Connect an agent and everything you say reaches it like a message from a peer: `realtalk connect lab --agent "its name"`. **L** switches between
everything and only what you hand over, like a mute switch for the others; to make them deaf you press it twice, and they are told. What is about realtalk itself always reaches the one that repairs it. The contract is in [docs/EVENTS.md](docs/EVENTS.md).

**The live graph.** Ctrl+G opens it in the browser: every tool, agent, file and event, moving as it happens. Click anything to look inside it.

## From another terminal

```bash
realtalk say "dinner is ready"        # read aloud, word for word
realtalk text "what's on my list?"    # a typed turn
realtalk event "the build finished"   # it reacts in its own words
realtalk ask "Ship it?" yes no        # asks on screen, prints the answer
realtalk mute on                      # also: hold, stop, status, history, doctor
realtalk set voice marin              # and: realtalk revert voice
```

## macOS permissions

They belong to the terminal app you run it in (System Settings → Privacy & Security): Microphone to talk, Screen Recording to
look at the screen, Accessibility to type and click for you, Camera for the camera. `realtalk doctor` shows what is missing.

## Good to know

- With the mic closed, sound is thrown away inside this program and never sent. macOS still shows the mic light, because the
  microphone stays open so that Tab is instant.
- Clipboard history grows only while the app is open. Anything a password manager marks private is skipped.
- Reminders arrive even after you close realtalk. After a reboot they resume the next time you open it.
- Conversations are kept as text in `~/.realtalk/history.jsonl`. Sound is not saved, unless you want it: with `realtalk set keep_sound true` the last half hour of open microphone stays in
  `~/.realtalk/sound`, on this Mac only, so that whoever repairs realtalk can hear exactly where something went wrong (`realtalk sound`). Never while the mic is closed or soft muted.
- Another voice program open at the same time hears you, too, and may answer. Realtalks take turns by themselves: one microphone, one at a time (docs/ENGINE.md).
- When a film or another program is talking on the same Mac, it goes by how high the voice is. A narrator who speaks as high or low as you do can still be taken for you.
- A sound that turns out not to be words only pauses it for a moment. It goes on from the same word, and nothing is answered or passed on.
- `realtalk restart` starts the newest version in the same window, with the same conversation.
- To stop it while it talks, speak normally or louder. "How loud to be to stop it" in the settings changes how loud that is.

## Development

```bash
uv sync && native/build.sh
.venv/bin/python -m pytest              # offline and silent; nothing here can act on the Mac (tests/conftest.py)
.venv/bin/python tests/live_voice.py    # real model, synthetic speech in, silent speaker out
.venv/bin/python tests/live_room.py     # real speakers and mic: plays a few sentences aloud
.venv/bin/python tests/live_task.py "…" # give the real model a task in real apps, silently
.venv/bin/python tests/live_learn.py    # learning, with the real model in a pretend app
.venv/bin/python tests/live_script.py   # scripts and background work, with the real model in a pretend app
.venv/bin/python tests/live_through.py  # seeing a task through, stopping it, asking when the choice is the user's
.venv/bin/python tests/live_helper.py   # the agent in the background: a document from real pages (about 1.30 dollars)
.venv/bin/python tests/ears.py          # its own voice or a person? In pretended rooms, silent
.venv/bin/python tests/live_asks.py     # closing the mic when asked, staying inside the app, saying little
.venv/bin/python tests/live_scroll.py   # scrolling one list and not the other (opens a small window)
.venv/bin/python tests/live_tidy.py     # merging what was learned
tests/screen.sh                         # the real screen in a private tmux
```

| File | Job |
|---|---|
| `engine.py` | the socket, turns, interruption, hold, reconnecting |
| `audio.py` | mic, echo canceller, speaker with an exact playhead |
| `quick.py`, `tools.py` | the quick tools, and everything else the model can call |
| `computer.py`, `native/screenreader.swift` | using any app by name |
| `sound.py` | the sound it keeps, if you want that, and trying a repair on it |
| `voice.py` | taking its own voice out of the microphone, and telling whether you are talking over it |
| `script.py`, `jobs.py` | the script language and what it learned, and work in the background |
| `live.py`, `changes.py`, `ship.py` | new code into a running realtalk, and what is new in each version, and shipping one |
| `health.py` | errors: healing, writing down, and sending them to whoever repairs realtalk |
| `asks.py` | the list of what you asked for |
| `ways.py` | learning short ways, and tidying them |
| `upkeep.py` | seeing work through to the end, and what counts as a stop |
| `web.py`, `helper.py`, `doc.py` | the browser in two places, the agent in the background, Word documents |
| `grow.py` | giving what is already running the new parts that an update expects |
| `hearing.py` | telling words from noise |
| `events.py` | publishing what is said to any listener |
| `agents/`, `desk.py` | one file per harness, and everything done with agents |
| `trace.py`, `view.py`, `view.html` | what happens inside, and the live graph that draws it |
| `tui.py`, `cli.py`, `control.py` | the screen, the commands, the local socket between them |
| `native/` | overlay, caret typing and clicks (Swift), mic capture (Swift), Caps Lock (C) |
