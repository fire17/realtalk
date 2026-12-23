"""Settings and files. Everything realtalk keeps lives in ~/.realtalk (REALTALK_HOME moves it)."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import trace

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("REALTALK_HOME") or Path.home() / ".realtalk")

MODELS = ("gpt-realtime-2.1", "gpt-realtime-2.1-mini", "gpt-realtime-2", "gpt-realtime-1.5", "gpt-realtime", "gpt-realtime-mini")
VOICES = ("cedar", "marin", "alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse")
EFFORTS = ("default", "minimal", "low", "medium", "high", "xhigh")
FPS_STEPS = (1, 2, 3, 5, 8, 10, 15)

DEFAULTS: dict = {
    "model": "gpt-realtime-2.1",
    "voice": "cedar",
    "speed": 1.25,
    "effort": "low",               # only sent to the 2.x models, which are the ones that reason
    "volume": 1.0,                 # realtalk's own voice; the Mac's volume is the `volume` quick tool
    "barge": True,                 # talking over it stops it
    "magic": True,                 # a light on the page or window while it is being read, and a small card of what is read out of sight
    "helper_model": "claude-opus-5-6",     # the agent in the background: smart,
    "helper_effort": "low",                # and quick
    "keep_sound": False,           # keep the sound of the last while on this Mac, so that the lab can hear where something went wrong (sound.py)
    "sound_mb": 300,               # and how much of it: 300 is about 35 minutes of open microphone
    "interrupt_level": 300,        # anything quieter than this is not somebody talking over it
    "vad_threshold": 0.65,
    "vad_silence_ms": 500,
    "vad_prefix_ms": 300,
    "transcribe_model": "gpt-4o-mini-transcribe",
    "transcribe_prompt": ("The speaker talks in Hebrew and English only, often switching between them mid-sentence. "
                          "Transcribe Hebrew in Hebrew letters and English in English."),
    "caps_gate": True,             # Caps Lock is the microphone switch: light on = it hears you, light off = the microphone itself is closed
    "wake_word": False,            # True: "Jessica" unmutes
    "wake_threshold": 0.75,
    "wake_hold_s": 60,             # after you mute on purpose, the wake word waits this long
    "errors_to": "lab",            # the listener that gets every error of realtalk itself, to repair it. Empty: nobody
    "voice_on": True,              # False: it goes on as always, but you do not hear it
    "aware": True,                 # whatever appears on the screen, the model knows too, without saying anything
    "say_news": True,              # tell you by voice, in one sentence, when it was updated
    "checklist": True,             # what you asked for, in a pane beside the conversation (wide windows only)
    "hood": "short",               # what happens under the hood, in the conversation: off, short (one line each) or full
    "few_words": True,             # say as little as possible
    "learn": True,                 # remember short ways to do things in apps (ways.py)
    "tidy_every": 5,               # after this many new ways, merge similar ones into general ones; 0 = only when asked
    "tidy_idle_min": 3,            # and only once nobody has spoken for this many minutes
    "ways_max": 150,               # the least used go first
    "praise_emoji": True,
    "text_animation": True,
    "clipboard_history": True,
    "resume_hours": 12,            # a new launch continues a conversation younger than this
    "camera_fps": 5,
    "camera_device": "",           # empty = the first camera
    "mic_device": "default",       # any other name or number is opened through ffmpeg
    "deep_cmd": ["opus"],          # who `relay` hands long questions to
    "bidi": "auto",
}
LIMITS = {"tidy_every": (0, 100), "tidy_idle_min": (0, 1440), "ways_max": (10, 1000), "interrupt_level": (50, 15000), "speed": (0.25, 1.5), "volume": (0.0, 1.5), "vad_threshold": (0.0, 1.0), "vad_silence_ms": (200, 3000),
          "vad_prefix_ms": (0, 1000), "wake_threshold": (0.1, 1.0), "wake_hold_s": (0, 3600), "resume_hours": (0, 720)}
HOODS = ("off", "short", "full")
CHOICES = {"hood": HOODS, "model": MODELS, "voice": VOICES, "effort": EFFORTS, "camera_fps": FPS_STEPS, "bidi": ("auto", "on", "off")}


KEEPS = True            # False inside another app (inside.py): then nothing here writes anything, whoever asks


def path(name: str) -> Path:
    if KEEPS:
        HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    return HOME / name


def write_private(p: Path, text: str) -> None:
    if not KEEPS:
        return
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, p)
    if p.name != "view.json":
        trace.flow(trace.here.get(), f"memory:{p.name}" if p.parent == HOME else f"memory:{p.parent.name}", "saved")


def append(name: str, row: dict) -> None:
    if not KEEPS:
        return
    fd = os.open(path(name), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    trace.flow(trace.here.get(), f"memory:{name}", "wrote", str(row.get("text") or row.get("action") or ""))


def rows(name: str, last: int = 0) -> list[dict]:
    out = []
    try:
        lines = path(name).read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return []
    for line in lines[-last:] if last else lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def coerce(key: str, value):
    """Text from a command line or a menu → a valid setting, or ValueError saying what is allowed."""
    if key not in DEFAULTS:
        raise ValueError(f"no setting called {key}; there is: {', '.join(DEFAULTS)}")
    like = DEFAULTS[key]
    if key == "model" and value == "latest":
        value = MODELS[0]
    if isinstance(like, bool):
        if isinstance(value, str):
            low = value.strip().lower()
            if low not in ("on", "off", "true", "false", "yes", "no", "1", "0"):
                raise ValueError(f"{key} is on or off")
            value = low in ("on", "true", "yes", "1")
        value = bool(value)
    elif isinstance(like, int):
        value = int(float(value))
    elif isinstance(like, float):
        value = float(value)
    elif isinstance(like, list):
        value = value.split() if isinstance(value, str) else [str(v) for v in value]
    else:
        value = str(value)
    if key in CHOICES and value not in CHOICES[key]:
        raise ValueError(f"{key} can be: {', '.join(map(str, CHOICES[key]))}")
    if key in LIMITS and not LIMITS[key][0] <= value <= LIMITS[key][1]:
        raise ValueError(f"{key} goes from {LIMITS[key][0]} to {LIMITS[key][1]}")
    return value


class Settings:
    """Current values plus the previous one of each, so any change can be undone."""

    def __init__(self):
        self.values, self.previous = dict(DEFAULTS), {}
        try:
            saved = json.loads(path("settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        for k, v in (saved.get("values") or {}).items():
            try:
                self.values[k] = coerce(k, v)
            except (ValueError, TypeError):
                pass
        self.previous = {k: v for k, v in (saved.get("previous") or {}).items() if k in DEFAULTS}
        self.new_ways = int(saved.get("new_ways") or 0)

    def __getattr__(self, key):
        try:
            return self.__dict__["values"][key]
        except KeyError:
            raise AttributeError(key) from None

    def set(self, key: str, value):
        value = coerce(key, value)
        if value != self.values[key]:
            self.previous[key] = self.values[key]
            self.values[key] = value
            self.save()
        return value

    def revert(self, key: str):
        if key not in self.previous:
            raise ValueError(f"{key} has no previous value")
        self.values[key], self.previous[key] = self.previous[key], self.values[key]
        self.save()
        return self.values[key]

    def count_new_way(self, reset: bool = False) -> int:
        """How many ways were learned since the last tidy-up."""
        self.new_ways = 0 if reset else self.new_ways + 1
        self.save()
        return self.new_ways

    def fill(self) -> None:
        """After an update there can be settings that did not exist when this was loaded."""
        for k, v in DEFAULTS.items():
            self.values.setdefault(k, v)

    def save(self) -> None:
        changed = {k: v for k, v in self.values.items() if v != DEFAULTS[k]}
        write_private(path("settings.json"), json.dumps({"values": changed, "previous": self.previous, "new_ways": self.new_ways}, ensure_ascii=False, indent=2) + "\n")


def now_ms() -> int:
    return int(time.time() * 1000)
