# realtalk on Linux and Windows: what is there, and what is missing

Today it runs on macOS only. Nothing below is done yet; this is the map for doing it.

Of 45 modules, nine know that they are on a Mac. The conversation, the tools' logic, scripts, learning, agents, the browser out of sight,
documents, the terminal screen, live updates and healing are plain Python and have no Mac in them.

| Part | On the Mac | Linux | Windows |
|---|---|---|---|
| Microphone, speaker | `aecmic.swift`, sounddevice; own echo canceller in Python | sounddevice (PipeWire, ALSA) | sounddevice (WASAPI) |
| Reading and using apps by name | Accessibility, `screenreader.swift` | AT-SPI (`pyatspi`); on Wayland clicks need the portal or `ydotool` | UI Automation (`uiautomation`, `comtypes`) |
| Light, card, emoji on the screen | `rtnative.swift` | a small GTK or Qt window that lets clicks through; Wayland needs layer-shell | a layered window that lets clicks through |
| Caps Lock and its light as the microphone switch | `caps.c` | `/sys/class/leds`, evdev, or XKB | `GetKeyState`, `keybd_event` |
| Quick tools (open, volume, music, screenshots, notifications) | `open`, `osascript`, `screencapture` | `xdg-open`, `wpctl`, MPRIS, the screenshot portal | `os.startfile`, Core Audio, media keys, `mss` |
| Talking to a running realtalk | Unix socket | the same | a named pipe, or a local port with a secret |
| Other agents' messages | Unix sockets of Claude Code | the same | to be looked at |
| The user's own browser | read by name through Accessibility | through AT-SPI | through UI Automation |

**The way**: one small interface, `platform/`, with `mac.py`, `linux.py` and `windows.py` behind the calls `native.call(op, …)` and `execute(…)` that exist
today. Whatever a system cannot do says so in one sentence, and the rest works.

**Also needed for other people**: a login that is not the Codex one (an OpenAI key, only when asked for), a guided first start, an installer for each system,
tests on all three in CI, and a check of the licences of the three small wake-word models in `realtalk/models`.

**Order**: 1. Linux without a screen (voice, agents, browser out of sight), 2. Linux and Windows quick tools, 3. using apps by name, 4. light and card.
Every step counts only once it has run on a real machine of that kind.
