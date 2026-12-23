"""What the microphone heard, what was playing, and what was left after taking our own voice out: kept for a while, so that whoever repairs
realtalk can hear exactly where something went wrong.

Without it, whoever repairs the microphone can only guess.

Only when the user wants it (`keep_sound`), only on this Mac, only while the microphone is open, never while soft muted. The oldest go first.
Three tracks in each file: 1 the microphone, 2 what realtalk was playing at that moment, 3 what was left. `log.jsonl` says what happened when.
"""
from __future__ import annotations

import json
import threading
import time
import wave
from pathlib import Path

import numpy as np

from .config import now_ms, path

RATE, SECONDS = 24000, 30


def folder() -> Path:
    d = path("sound")
    d.mkdir(exist_ok=True, mode=0o700)
    return d


class Recorder:
    def __init__(self, on=lambda: False, megabytes=lambda: 300):
        self.on, self.megabytes = on, megabytes
        self.lock, self.wave, self.name, self.began, self.count = threading.Lock(), None, "", 0, 0

    def add(self, mic: bytes, far: bytes, left: bytes) -> None:
        """The same stretch of time, three times. Never raises: a full disk must not close the ear."""
        if not self.on():
            if self.wave is not None:
                self.end()
            return
        try:
            with self.lock:
                now = now_ms()
                if self.wave is not None and (self.count >= SECONDS * RATE or abs(now - self.began - self.count * 1000 // RATE) > 1500):
                    self._shut()
                if self.wave is None:
                    self._tidy()
                    n = min(len(mic), len(far), len(left)) // 2
                    self.began, self.count = now - n * 1000 // RATE, 0
                    self.name = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.began / 1000)) + f"-{self.began % 1000:03d}.wav"
                    file = folder() / self.name
                    file.touch(mode=0o600)
                    self.wave = wave.open(str(file), "wb")
                    self.wave.setnchannels(3)
                    self.wave.setsampwidth(2)
                    self.wave.setframerate(RATE)
                n = min(len(mic), len(far), len(left)) // 2
                self.wave.writeframes(np.stack([np.frombuffer(x, "<i2")[:n] for x in (mic, far, left)], 1).tobytes())
                self.count += n
        except (OSError, wave.Error, ValueError):
            self.wave = None

    def mark(self, what: str, **facts) -> None:
        """Something happened at this moment of the sound."""
        if self.wave is None:
            return
        row = {"t": now_ms(), "file": self.name, "at": round(self.count / RATE, 2), "what": what, **facts}
        try:
            with open(folder() / "log.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def _shut(self) -> None:
        w, self.wave = self.wave, None
        if w is not None:
            w.close()

    def end(self) -> None:
        with self.lock:
            try:
                self._shut()
            except (OSError, wave.Error):
                self.wave = None

    def _tidy(self) -> None:
        files = sorted(folder().glob("*.wav"))
        size = sum(f.stat().st_size for f in files)
        while files and size > self.megabytes() * 1_000_000:
            size -= files[0].stat().st_size
            files.pop(0).unlink(missing_ok=True)
        log = folder() / "log.jsonl"
        if log.exists() and log.stat().st_size > 6_000_000:
            log.write_text("".join(log.read_text(encoding="utf-8").splitlines(True)[-8000:]), encoding="utf-8")


def marks(file: str = "") -> list[dict]:
    try:
        rows = [json.loads(x) for x in (folder() / "log.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        return []
    return [r for r in rows if not file or r["file"] == file]


def when(clock: str) -> tuple[Path, float] | None:
    """The file that has this moment (21:58:25), and how far into it."""
    day = time.strftime("%Y%m%d")
    want = time.mktime(time.strptime(f"{day} {clock if clock.count(':') == 2 else clock + ':00'}", "%Y%m%d %H:%M:%S"))
    for f in sorted(folder().glob("*.wav"), reverse=True):
        start = time.mktime(time.strptime(f.stem[:15], "%Y%m%d-%H%M%S")) + int(f.stem[16:19] or 0) / 1000
        with wave.open(str(f)) as w:
            if start - 0.5 <= want <= start + w.getnframes() / RATE:
                return f, max(0.0, want - start)
    return None


def replay(files: list[Path], level: int = 300) -> list[dict]:
    """The same sound through the ear as it is now: when would it have opened, and how sure? For trying a repair on what really happened."""
    from .audio import VoiceGate
    from .voice import Subtract, Talker
    sub, talker, out, t = Subtract(), Talker(), [], 0.0
    gate = VoiceGate(level, lambda: talker.talking)
    was = False
    for f in files:
        with wave.open(str(f)) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 3)
        for i in range(0, len(x) - 959, 960):
            mic, far = x[i:i + 960, 0].astype(float), x[i:i + 960, 1].astype(float)
            left = np.concatenate([sub.step(mic[k:k + 240], far[k:k + 240]) for k in range(0, 960, 240)])
            for k in range(0, 960, 240):
                talker.feed(left[k:k + 240], far[k:k + 240])
            playing = bool(np.abs(x[max(0, i - 7200):i + 960, 1]).max() > 60)
            gate.pass_(np.clip(left, -32768, 32767).astype("<i2").tobytes(), playing, t)
            if gate.open != was:
                was = gate.open
                out.append({"file": f.name, "at": round(i / RATE, 2), "open": was, "score": round(talker.score, 2)})
            t += 0.04
    return out
