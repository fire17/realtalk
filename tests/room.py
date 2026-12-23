"""A pretend room: speakers that distort when loud, a delay, reverberation, noise, and somebody who may talk over it."""
import subprocess, sys, tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
R = 24000


@lru_cache(None)
def speech(text, voice):
    f = tempfile.mktemp(suffix=".wav")
    subprocess.run(["/usr/bin/say", "-v", voice, "-o", f, "--data-format=LEI16@24000", text], check=True)
    x = np.frombuffer(open(f, "rb").read()[4096:], dtype="<i2").astype(float)
    return x / np.abs(x).max()


FAR = [("Your screen shows a coding workspace, with an editor in the center and a chat panel on the left. I can close it for you, or leave it as it is.", "Samantha"),
       ("המעבדה כבר שמעה את זה כשאמרת, ולא נשלח שום דבר פעמיים. אני מחכה בשקט לצעד הבא שלך, ורק כשתגיד אני אעשה.", "Carmit"),
       ("The sky is blue because the air scatters blue light more than red. At sunset the light travels further, so the red is what is left.", "Samantha")]
NEAR = [("Stop, wait a moment please", "Daniel"), ("רגע, תעצור שנייה בבקשה", "Carmit"), ("No no, I meant the other one", "Karen")]


def room(far, volume, seed=1, delay_ms=70):
    """What the microphone gets of what is played. `volume` 0…1, as on the Mac's slider."""
    g = 10 ** ((volume - 1) * 45 / 20)                       # the slider is in decibels, more or less
    rng = np.random.default_rng(seed)
    out = np.tanh(far * g * 2.2) / 2.2 + 0.12 * np.tanh(far * g * 2.2) ** 3                # small speakers driven hard
    # what no canceller can undo: the case buzzes along with the sound. This leaves about 19 dB, as measured on the real MacBook
    env = np.convolve(np.abs(out), np.ones(240) / 240, "same")
    buzz = np.convolve(rng.normal(size=len(out)), [1, -.6], "same") * env * .16 + .25 * np.abs(out) * np.sign(np.roll(out, 7)) * (g > .15)
    out = out + buzz
    ir = np.zeros(4800); ir[0] = 1; ir[120:] = rng.normal(size=4680) * np.exp(-np.arange(4680) / 900) * .1
    x = np.concatenate((np.zeros(R * delay_ms // 1000), out))
    n = 1 << int(np.ceil(np.log2(len(x) + len(ir))))
    x = np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(ir, n), n)[: len(far)]
    return x * 30000


def scene(k, volume, near_at=None, near_level=5000, quiet=0.6, volume_after=None, same_room=False):
    """(played, microphone, when the person starts or None)"""
    far = np.concatenate((np.zeros(int(R * quiet)), speech(*FAR[k % 3]) * .8, np.zeros(R // 2)))
    seed, delay = (1, 70) if same_room else (k + 1, 40 + 30 * (k % 4))
    mic = room(far, volume, seed=seed, delay_ms=delay)
    if volume_after is not None:
        half = len(far) // 2; mic[half:] = room(far, volume_after, seed=seed, delay_ms=delay)[half:]
    mic = mic + np.random.default_rng(k + 50).normal(size=len(mic)) * 25
    if near_at is not None:
        n = speech(*NEAR[k % 3]) * near_level; at = int(near_at * R); n = n[: len(mic) - at]; mic[at: at + len(n)] += n
    return far * 32767, np.clip(mic, -32768, 32767), near_at


class Live:
    """The same room, sound by sound, for when what is played depends on what was heard."""

    def __init__(self, volume, seed=1, delay_ms=70):
        self.g, self.rng = 10 ** ((volume - 1) * 45 / 20), np.random.default_rng(seed)
        self.ir = np.zeros(4800); self.ir[0] = 1; self.ir[120:] = self.rng.normal(size=4680) * np.exp(-np.arange(4680) / 900) * .1
        self.F = np.fft.rfft(self.ir, 16384); self.delay = R * delay_ms // 1000
        self.out = np.zeros(4800 + self.delay + 960 + 480)

    def step(self, far):
        n, x = len(far), far / 32767
        o = np.tanh(x * self.g * 2.2) / 2.2 + 0.12 * np.tanh(x * self.g * 2.2) ** 3
        o = o + self.rng.normal(size=n) * np.convolve(np.abs(o), np.ones(240) / 240, "same") * .18 + .25 * np.abs(o) * np.sign(np.roll(o, 7)) * (self.g > .15)
        self.out = np.concatenate((self.out[n:], o))
        seg = self.out[: len(self.out) - self.delay][-(4800 + n):]
        return np.fft.irfft(np.fft.rfft(seg, 16384) * self.F, 16384)[4800: 4800 + n] * 30000 + self.rng.normal(size=n) * 25
