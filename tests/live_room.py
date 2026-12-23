"""The real speakers, the real mic, the real model: does it ever interrupt itself? Plays one sentence out loud."""
import asyncio, os, sys, tempfile, time
from pathlib import Path

os.environ["REALTALK_HOME"] = tempfile.mkdtemp(prefix="realtalk-test-")
sys.path.insert(0, str(Path(__file__).parent.parent))
from realtalk import audio
from realtalk.engine import Engine


async def main():
    e = Engine()
    raw, clean = [], []
    real = e.mic.canceller.clean

    def spy(pcm):
        out = real(pcm)
        if e.speaker.speaking and e.speaker.level:
            raw.append(audio.peak(pcm)); clean.append(audio.peak(out))
        return out
    e.mic.canceller.clean = spy
    t0 = time.monotonic(); starts = []; done = []
    server = e._server

    async def watch(ev):
        if ev.get("type") == "input_audio_buffer.speech_started": starts.append((round(time.monotonic() - t0, 1), e.speaker.speaking))
        await server(ev)
    e._server = watch
    e.listen(lambda k, d: (done.append(d) if k == "reply" and d["done"] else None, print(k, {a: b for a, b in d.items() if a != "id"}) if k == "note" or (k in ("reply", "user") and d["done"]) else None))
    e.spawn(e.run())
    while not (e.connected and e.mic.alive): await asyncio.sleep(.1)
    await asyncio.sleep(1)
    await e.type("Tell me in two or three sentences why the sky is blue.")
    end = time.monotonic() + 30
    while time.monotonic() < end and not done: await asyncio.sleep(.1)
    await asyncio.sleep(1.5)
    s = sorted(raw), sorted(clean)
    mid = lambda x, q: x[int(len(x) * q)] if x else 0
    print("mic while it spoke, raw   median/95%", mid(s[0], .5), mid(s[0], .95))
    print("after cancelling          median/95%", mid(s[1], .5), mid(s[1], .95))
    print("speech detected at (while speaking?)", starts, "cut:", [d["cut"] for d in done], "output latency", e.speaker.stream and e.speaker.stream.latency)
    await e.close(); os._exit(0)
asyncio.run(main())
