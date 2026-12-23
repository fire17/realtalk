"""Is somebody talking, while realtalk itself is talking? At any volume.

We know exactly what the speaker is playing. For sixteen bands of the voice range this learns how strongly each comes
back into the microphone, and then asks one thing: is there sound that this cannot explain? Loudness plays no part, so
it works the same at 20% and at 100%. If the volume is changed, everything gets louder in step with what is being
played; that is recognised as such, and learned, instead of being taken for a person.
"""
from __future__ import annotations

import collections

import numpy as np

RATE, HOP = 24000, 480                                    # 20 ms steps
WIN = 960
BANDS = 16


class Subtract:
    """Takes what we play out of what the microphone hears, and nothing else.

    A model of the way from the speaker to the microphone (200 ms of it, in twenty pieces) is learned all the time, and
    what it predicts is subtracted. Common cancellers go on to press down whatever is left, and that presses down the
    person too whenever both talk. This one never does: the voice of the person comes out as it went in. While somebody
    talks over us it learns more slowly by itself (a Kalman filter: it knows how sure it is of every piece).
    """

    N, PARTS = 240, 20                                    # 10 ms steps

    def __init__(self):
        k = self.N + 1
        self.way = np.zeros((self.PARTS, k), complex)
        self.sure = np.full((self.PARTS, k), 0.3)          # measured together with the rule in `step`: tests/ears.py, and the guards in test_offline.py
        self.sent = np.zeros((self.PARTS, k), complex)
        self.old = np.zeros(self.N)
        self.left = np.zeros(k)
        self.with_, self.without = 0.0, 0.0                   # how strong it is with our part taken out, and as it came, lately

    def step(self, mic: np.ndarray, far: np.ndarray) -> np.ndarray:
        n = self.N
        self.sent[1:] = self.sent[:-1]
        self.sent[0] = np.fft.rfft(np.concatenate((self.old, far)))
        self.old = far.copy()
        rest = mic - np.fft.irfft((self.way * self.sent).sum(0))[n:]
        self.with_, self.without = 0.9 * self.with_ + 0.1 * float(rest @ rest), 0.9 * self.without + 0.1 * float(mic @ mic)
        out = rest if self.with_ <= self.without else mic     # never worse than it came: with headphones there is no echo, and what it takes out then is an echo of its own making
        power = np.abs(self.sent) ** 2
        if power[:, 1:].sum() < 1e6 * n:                       # nothing is playing: nothing to learn
            return out
        e = np.fft.rfft(np.concatenate((np.zeros(n), rest)))
        self.left = 0.3 * self.left + 0.7 * np.abs(e) ** 2
        gain = self.sure / (0.5 * (self.sure * power).sum(0) + self.left + 1e-3)
        w = np.fft.irfft(self.way + gain * self.sent.conj() * e, axis=1)
        w[:, n:] = 0
        self.way = np.fft.rfft(w, axis=1)
        self.sure = np.clip(0.98 * (1 - 0.5 * gain * power) * self.sure + 0.02 * np.abs(self.way) ** 2, 1e-12, 10)
        return out


class Talker:
    MARGIN, SHARE, NEEDS, ALIKE = 2.5, 0.25, 0.6, 0.55      # measured in tests/room.py, at every volume
    WIDE, LEAST, MOST = 1.0, 2.2, 9.0                     # the second, stricter look: by how much each band really varies in this room
    LAGS = 8                                              # the sound comes back up to 160 ms later

    def __init__(self):
        edges = np.geomspace(180, 6000, BANDS + 1)
        f = np.fft.rfftfreq(WIN, 1 / RATE)
        self.maps = np.stack([(f >= a) & (f < max(b, a + 40)) for a, b in zip(edges, edges[1:])]).astype(float)
        self.window = np.hanning(WIN)
        self.mic, self.far = np.zeros(WIN), np.zeros(WIN)
        self.queue_mic, self.queue_far = np.zeros(0), np.zeros(0)
        self.past: collections.deque = collections.deque(maxlen=self.LAGS)
        self.gain = np.zeros(BANDS)                       # how much of what we play comes back, per band; 0 = not known yet
        self.known = 0                                    # how many steps of playing it has learned from
        self.spread = np.full(BANDS, 0.45)                # how much that varies, per band: a band that jumps about by itself has to jump further to mean somebody
        self.noise = np.full(BANDS, 1e3)
        self.even = np.zeros(BANDS)
        self.quietest: collections.deque = collections.deque(maxlen=150)   # three seconds: whoever talks, there are gaps in it
        self.tail = np.zeros(BANDS)
        self.top = np.full(BANDS, 1e4)                    # how strong our own voice usually is, per band
        self.shape: collections.deque = collections.deque(maxlen=40)       # (what was heard, what was played), for telling a volume change from a voice
        self.beyond: collections.deque = collections.deque(maxlen=15)
        self.clearly: collections.deque = collections.deque(maxlen=250)      # the stricter look, for the last five seconds of our own speaking
        self.steps = 0
        self.score = 0.0

    SOMEBODY = 0.15                                       # measured in tests/ears.py: of what opened the ear by mistake, half to two thirds stay under it; of real people, about 3 in 100

    def person(self, since: int) -> float:
        """Looking back over what was heard while we spoke since step `since` (`steps` at that time): which part of it was clearly somebody?"""
        last = list(self.clearly)[-max(1, self.steps - since + 15):]          # and the 0.3 seconds before
        return sum(last) / len(last) if last else 1.0

    def _bands(self, x: np.ndarray) -> np.ndarray:
        return self.maps @ (np.abs(np.fft.rfft(x * self.window)) ** 2) / WIN

    def feed(self, mic: np.ndarray, far: np.ndarray) -> None:
        """The same stretch of time from the microphone and from what was being played."""
        self.queue_mic = np.concatenate((self.queue_mic, mic.astype(float)))
        self.queue_far = np.concatenate((self.queue_far, far.astype(float)))
        while len(self.queue_mic) >= HOP:
            self.mic = np.concatenate((self.mic[HOP:], self.queue_mic[:HOP]))
            self.far = np.concatenate((self.far[HOP:], self.queue_far[:HOP]))
            self.queue_mic, self.queue_far = self.queue_mic[HOP:], self.queue_far[HOP:]
            self._step(self._bands(self.mic), self._bands(self.far))

    def _step(self, heard: np.ndarray, played: np.ndarray) -> None:
        self.shape.append((np.log(heard + 300), np.log(played + 9000)))
        self.even = 0.7 * self.even + 0.3 * heard
        self.quietest.append(self.even)
        if len(self.quietest) >= 10:                      # what is there even in the gaps is the room itself
            self.noise = 2 * np.min(self.quietest, axis=0) + 50
        self.past.append(played)
        self.tail = np.maximum(np.max(self.past, axis=0), self.tail * 0.65)         # with the echo of the room
        self.top = np.maximum(self.top * 0.9995, self.tail)
        active = self.tail.sum() > 1e-5 * self.top.sum()
        if not active:                                    # nothing of ours in the air
            self.beyond.append(0.0)
            self.score = 0.0
            return
        ours = self.tail > 0.02 * self.top
        loud = ours & (heard > self.noise * 4)            # bands where something of ours is really playing, and really coming back
        ratio = heard / np.maximum(self.tail, 1)
        if self.known < 25:                               # the first half second ever: learn before judging
            nothing = ours.sum() >= 4 and loud.sum() < 2      # we speak, and nothing comes back: headphones, or very low. That is worth knowing, too, but it takes two seconds to be sure
            strong = self.tail > 0.2 * self.top           # and only where we are loud: beside a whisper of ours, the noise of the room would look like a strong echo
            self.gain = np.where(strong if nothing else loud, np.maximum(self.gain, ratio), self.gain)
            self.known += 0.25 if nothing else loud.sum() >= 4
            self.beyond.append(0.0)
            return
        expect = self.gain * self.tail + self.noise * 4
        over = heard > expect * self.MARGIN               # clearly more than we can explain
        weight = np.sqrt(heard)
        beyond = float(weight[over].sum() / max(weight.sum(), 1e-9)) if over.sum() >= 3 else 0.0
        clear = heard > expect * np.clip(np.exp(self.WIDE * self.spread), self.LEAST, self.MOST)
        strict = float(weight[clear].sum() / max(weight.sum(), 1e-9)) if clear.sum() >= 3 else 0.0
        if beyond > self.SHARE and self.alike() > self.ALIKE:         # more than usual, but it moves exactly like what we play: the volume went up, or the canceller lost its hold
            self.gain = np.where(loud, self.gain + 0.35 * np.maximum(ratio - self.gain, 0), self.gain)
            beyond = strict = 0.0
        self.beyond.append(beyond)
        self.clearly.append(strict > self.SHARE)
        self.steps += 1
        self.score = float(np.mean([b > self.SHARE for b in self.beyond]))
        if beyond < 0.2:                                  # only us: follow slowly, up quicker than down
            step = np.where(ratio > self.gain, 0.15, 0.02)
            self.gain = np.where(loud, self.gain + step * (ratio - self.gain), self.gain)
            off = np.abs(np.log(np.maximum(ratio, 1e-9) / np.maximum(self.gain, 1e-9)))
            self.spread = np.where(loud, self.spread + 0.03 * (np.minimum(off, 2.5) - self.spread), self.spread)

    def alike(self, steps: int = 25) -> float:
        """How much the sound of the last half second moves like what was played, in every band: 1 = it is ours, 0 = it is not."""
        if len(self.shape) < steps + 9:
            return 0.0
        heard, played = (np.array(x) for x in zip(*self.shape))
        a = heard[-steps:] - heard[-steps:].mean(0)
        best = 0.0
        for lag in range(9):
            b = played[len(played) - steps - lag: len(played) - lag]
            b = b - b.mean(0)
            best = max(best, float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-9)))
        return best

    @property
    def talking(self) -> bool:
        return self.score >= self.NEEDS

    @property
    def maybe(self) -> bool:
        """Something may be there, not enough to be sure."""
        return self.NEEDS > self.score >= 0.13


def pitch(pcm: bytes, rate: int = 24000) -> float:
    """How high this voice is, in Hz: the middle of its voiced moments. 0 when there are too few to say."""
    x = np.frombuffer(pcm[: len(pcm) // 2 * 2], "<i2").astype(np.float32)[-rate * 12:]
    size, step = rate // 20, rate // 40
    if len(x) < size * 4:
        return 0.0
    w = np.lib.stride_tricks.sliding_window_view(x, size)[::step]
    w = w - w.mean(axis=1, keepdims=True)
    power = (w * w).mean(axis=1)
    w = w[power > max(150.0 ** 2, power.max() * 0.03)]
    if len(w) < 8:
        return 0.0
    f = np.fft.rfft(w, 2 * size, axis=1)
    back = np.fft.irfft(f * f.conj(), axis=1)[:, :size]
    low, high = rate // 380, rate // 70
    lag = low + back[:, low:high].argmax(axis=1)
    voiced = back[np.arange(len(w)), lag] > 0.5 * back[:, 0]
    return float(np.median(rate / lag[voiced])) if voiced.sum() >= 8 else 0.0


class Whose:
    """Whether a voice can be the user's. Only asked while another program is making sound: a film on the same Mac talks, too.

    All it knows of the user is how high they speak, from times when nothing else was playing: a few numbers, on this Mac."""
    KNOWN, KEPT = 3, 60

    def __init__(self, heard: list | None = None):
        self.heard = [float(h) for h in heard or [] if 60 < float(h) < 400][-self.KEPT:]

    def learn(self, hz: float) -> bool:
        if 60 < hz < 400:
            self.heard = [*self.heard, round(hz, 1)][-self.KEPT:]
            return True
        return False

    def can_be(self, hz: float) -> bool:
        """In doubt it is the user."""
        if hz <= 0 or len(self.heard) < self.KNOWN:
            return True
        low, high = np.percentile(self.heard, [5, 95])
        return bool(low * 0.72 <= hz <= high * 1.3)
