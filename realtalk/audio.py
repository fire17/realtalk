"""Sound in and out. 24 kHz mono 16-bit everywhere.

Mic: the plain microphone (native/bin/aecmic --no-vp, or ffmpeg if that cannot start), then our own echo canceller (voice.py),
so the mic can stay open while realtalk speaks. Apple's built-in canceller is not used on purpose: only one program
at a time gets sound from it, so realtalk would deafen, or be deafened by, any other voice program on the Mac.
Speaker: one output stream with an exact playhead, so an interruption cuts at the millisecond you heard.
"""
from __future__ import annotations

import asyncio
import collections
import os
import shutil
import signal
import threading
import time

import numpy as np

from .native import BIN
from .voice import Subtract, Talker

RATE = 24000
MS = RATE * 2 // 1000        # bytes per millisecond
CHUNK_MS = 40


def peak(pcm: bytes) -> int:
    x = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2")
    return int(np.abs(x.astype(np.int32)).max()) if x.size else 0


class EchoCanceller:
    """Keeps our own voice out of the microphone, and says whether somebody is talking over it.

    The microphone and the speaker are laid on one clock, so every 10 ms heard is matched with exactly what was playing.
    voice.Subtract takes that away without touching the person's voice, and voice.Talker judges what is left. (WebRTC's
    canceller was here before. It silences the person whenever both talk, and at high volume it let our own words
    through: people heard it interrupt itself.) WebRTC still cleans the noise of the room.
    """

    N = RATE // 100               # it works in 10 ms steps
    RING = RATE * 8

    def __init__(self):
        self.subtract, self.talker = Subtract(), Talker()
        try:
            from livekit import rtc
            self.rtc, self.apm = rtc, rtc.AudioProcessingModule(echo_cancellation=False, noise_suppression=True, high_pass_filter=True)
        except Exception:          # only the noise of the room stays in
            self.apm = None
        self.lock = threading.Lock()
        self.ring = np.zeros(self.RING, "<i2")
        self.play_end = 0          # clock position (in samples) of the end of what was played
        self.mic_end = 0           # and of what the mic delivered
        self.slack = 0             # the least the mic was late by, lately
        self.slack_at = self.since = 0

    @property
    def ready(self) -> bool:
        return True

    def played(self, pcm: bytes, now: float | None = None) -> None:
        x = np.frombuffer(pcm, dtype="<i2")
        t = int((time.monotonic() if now is None else now) * RATE)
        with self.lock:
            if abs(t - self.play_end) > RATE // 8:          # the speaker just started: silence until this moment
                gap = min(max(0, t - self.play_end), self.RING)
                self.ring[np.arange(t - gap, t) % self.RING] = 0
                self.play_end = t
            self.ring[np.arange(self.play_end, self.play_end + len(x)) % self.RING] = x
            self.play_end += len(x)

    def _playing(self, start: int) -> np.ndarray:
        out = np.zeros(self.N, "<i2")
        n = min(self.N, self.play_end - start)
        if 0 < n and start > self.play_end - self.RING + RATE:
            out[:n] = self.ring[np.arange(start, start + n) % self.RING]
        return out

    def clean(self, pcm: bytes, now: float | None = None) -> bytes:
        t, size = int((time.monotonic() if now is None else now) * RATE), len(pcm) // 2
        late = t - (self.mic_end + size)                     # it comes in bursts, so the least late piece tells the truth
        if abs(late) > RATE // 2:
            self.mic_end, self.slack, self.slack_at, self.since = t - size, RATE, t, t
        elif t - self.since < 2 * RATE or late < -RATE // 25:      # settle in the first two seconds. Later leave it alone: what was learned depends on it
            if late < 0:
                self.mic_end += late
        else:
            self.slack = min(self.slack, late)
            if t - self.slack_at > 5 * RATE:
                if self.slack > RATE // 16:                  # the clocks have drifted 60 ms apart
                    self.mic_end += self.slack
                self.slack, self.slack_at = RATE, t
        out = bytearray()
        x = np.frombuffer(pcm[: size * 2], dtype="<i2").astype(float)
        for i in range(0, size - self.N + 1, self.N):
            with self.lock:
                far = self._playing(self.mic_end + i - self.N).astype(float)       # a step back, so what was played is surely written down already
            left = self.subtract.step(x[i: i + self.N], far)
            self.talker.feed(left, far)
            piece = np.clip(left, -32768, 32767).astype("<i2").tobytes()
            if self.apm is not None:
                frame = self.rtc.AudioFrame(bytearray(piece), RATE, 1, self.N)
                self.apm.process_stream(frame)
                piece = bytes(frame.data)
            out += piece
        self.mic_end += size
        return bytes(out)


class VoiceGate:
    """While realtalk speaks, only a person gets through. `talking` says when there is one (voice.Talker).

    When it opens, the last second goes through first, so the first word is not lost. `level` is only a floor: anything
    quieter than that is not somebody talking to us.

    `maybe` = there may be one, and the sound alone does not settle it (loud speakers). Then it opens too, but `sure` stays
    False: the words decide, and realtalk speaks on until they turn out not to be its own.
    """

    maybe = staticmethod(lambda: False)
    sure = True

    def __init__(self, level: int, talking=lambda: False, maybe=lambda: False):
        self.level, self.talking, self.maybe = level, talking, maybe
        self.recent: collections.deque = collections.deque(maxlen=1000 // CHUNK_MS)
        self.open = False
        self.last = 0.0

    def pass_(self, pcm: bytes, speaking: bool, now: float) -> list[bytes]:
        """The chunks to send now: usually one, none while closed, a whole second at the moment it opens."""
        if not speaking:
            self.open, self.sure = False, True
            self.recent.clear()
            return [pcm]
        self.recent.append(pcm)
        certain, loud = self.talking(), max(peak(p) for p in list(self.recent)[-8:]) >= self.level
        hot = loud and (certain or self.maybe())
        self.sure = loud and certain or self.open and self.sure
        if self.open:
            self.last = now if hot else self.last
            if now - self.last > 1.5:
                self.open = False
                return []
            return [pcm]
        if not hot:
            return []
        self.open, self.last = True, now
        out = list(self.recent)
        self.recent.clear()
        return out


class Mic:
    """`frames()` yields 40 ms chunks for ever: it restarts a dead or silent capture by itself."""

    def __init__(self, device: str = "default", say=lambda text: None, canceller: EchoCanceller | None = None):
        self.device, self.say, self.canceller = device, say, canceller
        self.proc = None
        self.echo_cancelled = bool(canceller and canceller.ready)
        self.alive = False
        self.stopped = False
        self.wanted = asyncio.Event()          # off = the microphone itself is closed, not just ignored
        self.wanted.set()
        self.opened_in = 0.0                   # how long the last opening took, in seconds

    def switch(self, on: bool) -> None:
        if on:
            self.wanted.set()
        else:
            self.wanted.clear()
            self.alive = False
            self.kill()

    async def _spawn(self, own: bool) -> bytes:
        argv = ([str(BIN / "aecmic"), "--no-vp", "--rate", str(RATE)] if own else
                [shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "avfoundation",
                 "-i", f":{self.device}", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"])
        self.proc = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                         stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
        return await asyncio.wait_for(self.proc.stdout.readexactly(MS * CHUNK_MS), 6)

    async def frames(self):
        failures = 0
        while not self.stopped:
            await self.wanted.wait()
            asked = time.monotonic()
            own = (BIN / "aecmic").exists() and self.device == "default" and failures % 3 != 2     # every third try is ffmpeg
            try:
                pcm = await self._spawn(own)
                if not self.wanted.is_set():
                    continue
                self.alive, self.opened_in = True, time.monotonic() - asked
                if failures or not self.echo_cancelled:
                    self.say("the mic is back" if self.echo_cancelled else "echo cancelling is missing, so the mic pauses while I speak")
                began = time.monotonic()
                while pcm and self.wanted.is_set():
                    yield self.canceller.clean(pcm) if self.canceller else pcm
                    pcm = await asyncio.wait_for(self.proc.stdout.readexactly(MS * CHUNK_MS), 4)
                    if failures and time.monotonic() - began > 20:
                        failures = 0
            except (asyncio.TimeoutError, asyncio.IncompleteReadError, OSError):
                pass
            finally:
                self.alive = False
                self.kill()
            if self.stopped:
                return
            if not self.wanted.is_set():                 # closed on purpose
                failures = 0
                continue
            failures += 1
            if failures == 1 or failures % 5 == 0:
                self.say("the mic stopped; reopening it")
            await asyncio.sleep(min(5, 0.4 * failures))

    def kill(self) -> None:
        if self.proc and self.proc.returncode is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass

    def stop(self) -> None:
        self.stopped = True
        self.wanted.set()
        self.kill()


class Speaker:
    """Plays items in order. `position(item)` is how much of an item was really heard, in ms."""

    PRIME_MS = 120        # buffered before the first sound, against network jitter

    def __init__(self, volume: float = 1.0, silent: bool = False, canceller: EchoCanceller | None = None):
        self.volume, self.silent, self.canceller = volume, silent, canceller
        self.lock = threading.Lock()
        self.queue: collections.deque = collections.deque()       # [item id, bytearray]
        self.played: dict[str, int] = {}
        self.received: dict[str, int] = {}
        self.ended: set[str] = set()
        self.hold = False             # paused: keeps its place, makes no sound
        self.quiet = False            # it goes on, in time, and is not heard
        self.soft_until = 0.0         # speaking softly until then, to hear whether somebody is talking
        self.gain = 1.0
        self.stream = None
        self.level = 0
        self.last_sound = 0.0
        self.opened_for = None
        self._primed = False
        self._thread = None

    def _open(self) -> None:
        if self.silent:
            if not self._thread:
                self._thread = threading.Thread(target=self._pretend, daemon=True)
                self._thread.start()
            return
        import sounddevice as sd
        if self.stream is not None and self.stream.active:
            return
        self.close()
        sd._terminate()          # PortAudio only sees headphones plugged in since start-up after a re-scan
        sd._initialize()
        self.stream = sd.RawOutputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=RATE // 50,
                                         latency="low", callback=lambda out, n, t, s: self._fill(out, n * 2))
        self.stream.start()

    def _pretend(self) -> None:
        """A speaker with no sound, for tests and --silent: same clock, same playhead."""
        while True:
            self._fill(bytearray(MS * 20), MS * 20)
            time.sleep(0.02)

    def _fill(self, out, size: int) -> None:
        got = bytearray()
        with self.lock:
            head = self.queue[0] if self.queue and not self.hold else None
            if head and not self._primed:
                self._primed = len(head[1]) >= MS * self.PRIME_MS or head[0] in self.ended
            while self._primed and self.queue and not self.hold and len(got) < size:
                item, buf = self.queue[0]
                take = buf[: size - len(got)]
                del buf[: len(take)]
                got += take
                self.played[item] = self.played.get(item, 0) + len(take)
                if buf:
                    break
                if item in self.ended:
                    self.queue.popleft()
                else:
                    if not take:
                        self._primed = False       # starved: collect a little before going on
                    break
            if not self.queue:
                self._primed = False
        if got:
            self.level = peak(bytes(got))
            self.last_sound = time.monotonic()
            to = self.volume * (self.SOFT if time.monotonic() < self.soft_until else 1.0)
            if to != 1.0 or self.gain != 1.0:
                x = np.frombuffer(bytes(got), dtype="<i2").astype(np.float32)
                x *= np.linspace(self.gain, to, len(x))                 # no click
                got = bytearray(np.clip(x, -32768, 32767).astype("<i2").tobytes())
            self.gain = to
            if self.quiet:
                got = bytearray(len(got))
        else:
            self.level, self.gain = 0, self.volume
        got += bytes(size - len(got))
        out[:size] = bytes(got)
        if self.canceller:
            self.canceller.played(bytes(got))

    SOFT = 0.22
    quiet = False

    def chime(self, up: bool = True) -> None:
        """Two soft tones: up = I am listening again, down = I am not. Heard also when the voice is off."""
        n = np.arange(RATE * 110 // 1000)
        tone = lambda f: np.sin(2 * np.pi * f * n / RATE) * np.minimum(1, np.minimum(n, n[::-1]) / 400) * 5200
        x = np.concatenate([tone(f) for f in ((660, 990) if up else (990, 660))])
        name = f"chime{time.monotonic()}"
        self.write(name, x.astype("<i2").tobytes())
        self.end(name)

    def listen_closely(self) -> None:
        """Somebody may be talking. Speak softly for a moment: at high volume that is what makes a person stand out."""
        now = time.monotonic()
        if now > self.soft_until + 1.2:                      # not again and again for nothing
            self.soft_until = now + 0.45

    def write(self, item: str, pcm: bytes) -> None:
        with self.lock:
            if not self.queue or self.queue[-1][0] != item:
                self.queue.append([item, bytearray()])
            self.queue[-1][1].extend(pcm)
            self.received[item] = self.received.get(item, 0) + len(pcm)
        self._open()

    def end(self, item: str) -> None:
        with self.lock:
            self.ended.add(item)
            if self.queue and self.queue[0][0] == item and not self.queue[0][1]:
                self.queue.popleft()

    def flush(self, only: set | None = None) -> list[tuple[str, int, int]]:
        """Stop now, all of it or only these items. Returns (item, heard ms, received ms) for everything that was cut."""
        with self.lock:
            cut = [(i, self.played.get(i, 0) // MS, self.received.get(i, 0) // MS) for i, _ in self.queue if only is None or i in only]
            left = [q for q in self.queue if only is not None and q[0] not in only]
            self.queue.clear()
            self.queue.extend(left)
            self._primed = False
        self.level = 0
        return cut

    @property
    def left_ms(self) -> int:
        """How much there still is to say, as far as it has arrived."""
        return sum(len(b) for _, b in list(self.queue)) // MS

    @property
    def speaking(self) -> bool:
        return bool(self.queue) and not self.hold

    @property
    def items(self) -> set[str]:
        return {i for i, _ in list(self.queue)}

    def position(self, item: str) -> int:
        return self.played.get(item, 0) // MS

    def close(self) -> None:
        if self.stream is not None:
            try:
                self.stream.abort()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    def rest(self) -> None:
        """Called when idle: letting go of the device means the next reply opens on the current output."""
        if self.stream is not None and not self.queue and time.monotonic() - self.last_sound > 180:         # not sooner: opening it anew moves the echo in time, and that has to be learned again
            self.close()
