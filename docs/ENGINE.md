# realtalk inside another app

    realtalk engine --profile FILE        # JSON lines: the app writes to stdin and reads stdout. It ends when stdin closes.

One process for each app. It has realtalk's ear, voice and turns, the app's own tools, and nothing of realtalk's: no agents, notes, history, recordings or other apps.
It is always the realtalk that was last shipped on this Mac; nothing is copied into the app.

## The profile

```json
{"v": 1, "name": "Harbour",
 "persona": "What the app is, its words, and how to use it well.",
 "tools": [{"name": "go", "description": "…", "parameters": {"type": "object", "properties": {"place": {"type": "string"}}}}],
 "keywords": ["north pier", "realtalk"], "languages": ["he", "en"], "delay": "low",
 "memory": "none", "home": "~/.harbour/realtalk", "model": "gpt-realtime-2.1", "effort": "low", "voice": "cedar"}
```

Only `name` is needed. `memory: session` keeps the conversation while the process lives, also when the mode changes; `none` forgets it with every change. It is only ever in memory.
`voice`, `speed`, how loud the user has to be, the microphone and the light are the user's own settings from their realtalk, unless the profile says otherwise.

## What the app says

| Line | |
|---|---|
| `{"do":"mode","mode":"off"\|"dictate"\|"talk"}` | only after the user asked for it: it opens their microphone |
| `{"do":"result","id":…,"output":…}` | what came of a tool, within 30 seconds. Say what the screen shows now; `{"ok":false,"why":"…"}` if it was not done |
| `{"do":"context","text":…}` | something to know, silently (the last 30 are kept) |
| `{"do":"event","text":…}` | something happened; it may say a word about it |
| `{"do":"type","text":…}` | typed instead of said, in `talk`. It takes the microphone back, if another app has it |
| `{"do":"tools","tools":[…]}`, `{"do":"keywords","keywords":[…]}` | others from now on |
| `{"do":"stop"}` | be quiet now, and drop what was asked · `{"do":"forget"}` a clean start |

## What it says

| Line | |
|---|---|
| `{"is":"ready","v":1,"version":…,"name":…,"mode":…}` | first of all, and again whenever a mode begins or a new version has come in |
| `{"is":"user","id":…,"text":…,"done":…}` | the whole text of this sentence so far. `done` with an empty text: it was nothing, take it away |
| `{"is":"reply","id":…,"text":…,"done":…}` | what it says; `cut` if the user stopped it, with only what was heard |
| `{"is":"tool","id":…,"name":…,"args":{…}}` | do this. Treat the arguments like something typed by a stranger |
| `{"is":"mic","open":…,"why":"light"\|"ear"}` · `{"is":"level","v":0…1}` | at most 15 a second, and only when it changes |
| `{"is":"speaking","on":…}` · `{"is":"ear","held_by":…}` · `{"is":"mode","mode":…,"why":…}` | |
| `{"is":"asked","what":"off"}` | the user said "do not listen". The microphone is closed already; leave the mode |
| `{"is":"used","tokens":…,"total":…}` | what it cost |
| `{"is":"problem","text":…,"fatal":…}` | fatal: the process ends |

## Two things that are always so

**The light.** The microphone never listens while the Caps Lock light is off. Asking for a mode turns it on, leaving puts it back as it was, and when the user turns it off, the
microphone is closed that moment.

**One ear.** Exactly one realtalk on this Mac listens (`ear.py`). What the user opened or touched last has it: an app whose mode they asked for (also the
same mode again), one they type in, or the big realtalk when they open it. The others are on hold: closed microphone, no voice. When it leaves, or dies, also from `kill -9`, the one before has it
again within a second or so.

## How it is built

`engine_host.py` is only a keeper: it waits without using the processor, and starts a worker (`inside.py`) while a mode is on. The worker is realtalk's own `Engine` with everything of
its own taken away, so a repair there is a repair here. It cannot write a file (`config.KEEPS`); errors go to the lab with their place in the code and without words. A new version
(`realtalk ship` puts each one whole into `~/.realtalk/releases`) takes over at the next quiet moment, with the conversation.

| Measured, on an M-series Mac | |
|---|---|
| A keeper, waiting | about 13 MB, no processor at all; ready in 0.02 s |
| A worker, listening while nobody speaks | about 64 MB, 2 % of one core; ready in 0.15 s, the conversation open after 1.25 s |
| Dictation, real model | first words 0.9 to 1.4 s after the first sound, all of them 1.3 to 1.9 s after the last one (0.7 s of that is waiting whether the sentence goes on) |
| The microphone back after the app left or was killed | under 2 s |

`tests/test_engine.py` checks all of it without a network or a microphone, `tests/live_engine.py` with the real models.
