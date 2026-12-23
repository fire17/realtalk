"""Real proof against OpenAI, with no sound and no microphone: speech made by `say` goes in as the mic,
and the voice that comes out is played to a silent speaker. Run: .venv/bin/python tests/live_voice.py"""
import shims  # noqa: F401  first of all: from here on nothing reaches the real Mac
import asyncio, os, subprocess, sys, tempfile, time
from pathlib import Path
from types import SimpleNamespace

os.environ["REALTALK_HOME"] = tempfile.mkdtemp(prefix="realtalk-test-")
sys.path.insert(0, str(Path(__file__).parent.parent))
from realtalk import audio
from realtalk.engine import Engine


def speech(text, voice="Samantha"):
    f = tempfile.mktemp(suffix=".wav")
    subprocess.run(["say", "-v", voice, "-o", f, "--data-format=LEI16@24000", text], check=True)
    pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", f, "-f", "s16le", "-ac", "1", "-ar", "24000", "-"], capture_output=True, check=True).stdout
    os.unlink(f)
    return pcm


class FakeMic:
    echo_cancelled = alive = True
    device = ""

    def __init__(self):
        self.buf = bytearray()
        self.canceller = SimpleNamespace(talker=SimpleNamespace(talking=False, maybe=False, steps=0, score=0.0, person=lambda since: 1.0))        # nothing of ours comes back to a pretend mic, so all sound is a person
    def talk(self, text, voice="Samantha"): self.buf += speech(text, voice)
    def kill(self): pass
    def stop(self): pass
    def switch(self, on): pass

    async def frames(self):
        n = audio.MS * audio.CHUNK_MS
        nxt = time.monotonic()
        while True:
            c = bytes(self.buf[:n]); del self.buf[:n]
            self.canceller.talker.talking = audio.peak(c) > 600 if c else False
            yield c + bytes(n - len(c))
            nxt += audio.CHUNK_MS / 1000
            await asyncio.sleep(max(0, nxt - time.monotonic()))


async def main():
    e = Engine(silent=True)
    e.mic = mic = FakeMic()
    e.muted = False                                   # a pretend microphone needs no light
    log, t0 = [], time.monotonic()

    def show(kind, d):
        log.append((kind, d))
        if kind in ("note", "tool") or (kind in ("user", "reply") and d["done"]):
            print(f"{time.monotonic()-t0:5.1f} {kind:6}", {k: v for k, v in d.items() if k != "id"}, flush=True)
    e.listen(show)
    e.spawn(e.run())

    async def until(test, secs=25):
        end = time.monotonic() + secs
        while time.monotonic() < end:
            if test(): return True
            await asyncio.sleep(0.05)
        return False
    replies = lambda: [d for k, d in log if k == "reply" and d["done"]]
    users = lambda: [d for k, d in log if k == "user" and d["done"] and d["text"]]
    results = {}

    def check(name, ok):
        results[name] = ok
        print(("  PASS " if ok else "  FAIL ") + name, flush=True)
    check("connects", await until(lambda: e.connected))
    mic.talk("My favourite number is forty two. Please remember it.")
    check("hears speech and answers aloud", await until(lambda: len(replies()) >= 1) and bool(users()) and max(e.speaker.received.values(), default=0) > 20000)
    idle = lambda: not (e.speaker.speaking or e.active or e.asked or e.user_talking)
    await until(idle); await asyncio.sleep(1); await until(idle)
    tools_before = [d["name"] for k, d in log if k == "tool"]
    check("uses no tool nobody asked for", not tools_before)
    mic.talk("What is my favourite number?")
    n = len(replies())
    check("keeps the context", await until(lambda: len(replies()) > n) and any(x in replies()[-1]["text"].lower() for x in ("42", "forty")))
    await until(idle)
    mic.talk("Please count slowly from one to thirty.")
    await until(lambda: e.speaker.speaking); await asyncio.sleep(2)
    n = len(replies()); mic.talk("Stop, stop please.")
    check("talking over it stops it", await until(lambda: any(r["cut"] for r in replies()), 8))
    await until(lambda: not e.speaker.speaking and not e.active and not e.user_talking); await asyncio.sleep(1.5); await until(lambda: not e.speaker.speaking)
    n = len([1 for k, d in log if k == "tool" and d["state"] != "running"])
    mic.talk("Show me a purple heart on the screen, and then tell me what time it is.")
    check("calls quick tools", await until(lambda: len([1 for k, d in log if k == "tool" and d["state"] == "ok"]) >= n + 2, 30))
    await asyncio.sleep(3); await until(lambda: not e.speaker.speaking and not e.active)
    await e.set_muted(True); n = len(users()); mic.talk("This must never be heard."); await asyncio.sleep(5)
    check("a closed mic hears nothing", len(users()) == n)
    await e.set_muted(False); await e.set_hold(True); await asyncio.sleep(.5); r = len(replies())
    mic.talk("The first colour is red."); await until(lambda: e.held >= 1); mic.talk("The second colour is green."); await until(lambda: e.held >= 2); await asyncio.sleep(2)
    check("on hold it stays quiet", e.held == 2 and len(replies()) == r)
    await e.set_hold(False)
    check("release answers everything together", await until(lambda: len(replies()) > r))
    await until(lambda: not e.speaker.speaking); n = len(replies()); await e.reconnect(); await asyncio.sleep(1); await until(lambda: e.connected)
    await e.type("Which number did I tell you was my favourite? One word.")
    check("remembers across a reconnect", await until(lambda: len(replies()) > n) and any(x in replies()[-1]["text"].lower() for x in ("42", "forty")))
    n = len(replies()); await e.say("בדיקה אחת שתיים שלוש")
    check("say reads exact words", await until(lambda: len(replies()) > n) and "שלוש" in replies()[-1]["text"])
    n = len(replies()); await e.type("Look at my screen and tell me in one sentence what is on it.")
    check("sees the screen", await until(lambda: any(k == "tool" and ("screenshot" in d["name"] or "vision" in d["name"]) and d["state"] == "ok" for k, d in log), 25) and await until(lambda: len(replies()) > n + 0 and not e.active, 25))
    await asyncio.sleep(6)
    n = len(users()); mic.talk("מה השעה עכשיו?", "Carmit")
    check("understands Hebrew", await until(lambda: len(users()) > n) and any("א" <= c <= "ת" for c in users()[-1]["text"]))
    await asyncio.sleep(6)
    print("tokens", e.tokens, e.status())
    await e.close()
    print(f"{sum(results.values())}/{len(results)} passed")
    os._exit(0 if all(results.values()) else 1)

if __name__ == "__main__":
    asyncio.run(main())
