"""The wake word "Jessica", heard entirely on this Mac. Runs the openWakeWord pipeline (two small shared networks
and a model of the word itself) directly on onnxruntime."""
from __future__ import annotations

from pathlib import Path

import numpy as np

MODELS = Path(__file__).parent / "models"
STEP = 1280          # 80 ms at 16 kHz


class Wake:
    def __init__(self):
        if missing := [n for n in ("melspectrogram.onnx", "embedding_model.onnx", "jessica3.onnx") if not (MODELS / n).exists()]:
            from .quick import Refused
            raise Refused(f"the wake word needs its models, and they do not come with realtalk: put {', '.join(missing)} into {MODELS}. The first two are in the releases of openWakeWord; the third is a word trained with it")
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads = o.inter_op_num_threads = 1
        load = lambda n: ort.InferenceSession(str(MODELS / n), o, providers=["CPUExecutionProvider"])
        self.mel, self.embed, self.word = load("melspectrogram.onnx"), load("embedding_model.onnx"), load("jessica3.onnx")
        t = np.arange(-24, 25)
        taps = np.sinc(t / 3) * np.hamming(49)          # low-pass for 48k→16k
        self.taps = (taps / taps.sum() * 2).astype(np.float32)
        self.reset()

    def reset(self) -> None:
        self.tail24 = np.zeros(48, np.float32)
        self.pending = np.zeros(0, np.float32)
        self.raw = np.zeros(480, np.float32)
        self.mels = np.ones((76, 32), np.float32)
        self.feats = np.zeros((16, 96), np.float32)
        self.seen = 0

    def feed(self, pcm24: bytes) -> float:
        """24 kHz audio in; the best score of any step it completed out."""
        x = np.frombuffer(pcm24, dtype="<i2").astype(np.float32)
        joined = np.concatenate((self.tail24, x))
        self.tail24 = joined[-48:]
        up = np.zeros(len(joined) * 2, np.float32)
        up[::2] = joined
        self.pending = np.concatenate((self.pending, np.convolve(up, self.taps, "same")[48: 48 + 2 * len(x)][::3]))
        best = 0.0
        while len(self.pending) >= STEP:
            step, self.pending = self.pending[:STEP], self.pending[STEP:]
            audio = np.concatenate((self.raw, step))
            self.raw = audio[-480:]
            spec = np.squeeze(self.mel.run(None, {self.mel.get_inputs()[0].name: audio[None]})[0]) / 10 + 2
            self.mels = np.concatenate((self.mels, spec))[-76:]
            e = self.embed.run(None, {self.embed.get_inputs()[0].name: self.mels[None, :, :, None].astype(np.float32)})[0]
            self.feats = np.concatenate((self.feats[1:], e.reshape(1, 96)))
            self.seen += 1
            if self.seen > 17:           # until its memory holds only real sound, its answers are noise
                got = self.word.run(None, {self.word.get_inputs()[0].name: self.feats[None].astype(np.float32)})[0]
                best = max(best, float(np.ravel(got)[0]))
        return best
