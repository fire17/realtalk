"""Speech in, a separate process receives it, and its answer is spoken back. Silent. This is docs/EVENTS.md end to end."""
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
    canceller = SimpleNamespace(talker=SimpleNamespace(talking=False, maybe=False))
    device = ""

    def __init__(self): self.buf = bytearray()
    def talk(self, text, voice="Samantha"): self.buf += speech(text, voice)
    def kill(self): pass
    def stop(self): pass
    def switch(self, on): pass

    async def frames(self):
        n = audio.MS * audio.CHUNK_MS
        nxt = time.monotonic()
        while True:
            c = bytes(self.buf[:n]); del self.buf[:n]
            yield c + bytes(n - len(c))
            nxt += audio.CHUNK_MS / 1000
            await asyncio.sleep(max(0, nxt - time.monotonic()))


def cli(*args):
    return subprocess.Popen([sys.executable, "-m", "realtalk.cli", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=str(Path(__file__).parent.parent))


async def main():
    from realtalk import control
    e = Engine(silent=True)
    e.mic = mic = FakeMic()
    e.muted = False                                   # a pretend microphone needs no light
    said = []
    e.listen(lambda k, d: said.append(d["text"]) if k == "reply" and d["done"] else print("note:", d["text"]) if k == "note" else None)
    server = await control.serve(e.command)
    lab = cli("listen", "--as", "lab")
    e.spawn(e.run())

    async def until(test, secs=25):
        end = time.monotonic() + secs
        while time.monotonic() < end and not test():
            await asyncio.sleep(.05)
        return test()
    ok = []

    def check(name, good):
        ok.append(bool(good)); print("  PASS" if good else "  FAIL", name, flush=True)
    check("the lab shows as connected", await until(lambda: e.connected and e.audience == ["lab"]))
    mic.talk("Hey lab, the login page is broken on my phone.")
    line = await asyncio.wait_for(asyncio.to_thread(lab.stdout.readline), 25)
    print("   lab received:", line.strip())
    check("the lab received the words", "login page" in line.lower())
    await until(lambda: said and not e.speaker.speaking and not e.active); print("   realtalk said:", said)
    check("it did not type or send it by itself", not any("computer" in j for j in map(repr, e.jobs)))
    n = len(said)
    done = cli("event", "--from", "lab", "Fixed. The login button was hidden behind the keyboard.")
    await asyncio.to_thread(done.wait, 20)
    check("the answer is spoken to the user", await until(lambda: len(said) > n) and "keyboard" in " ".join(said[n:]).lower()); print("   realtalk said:", said[n:])
    lab.terminate(); lab.wait()
    mic.talk("One more thing, the logo is too small.")
    await until(lambda: any("logo" in r["text"].lower() for r in e.past() if r["who"] == "user"))
    again = cli("listen", "--as", "lab", "--wait"); got = (await asyncio.to_thread(again.communicate, None, 10))[0]
    print("   lab, back again, received:", got.strip())
    check("what was said while the lab was away was kept", "logo" in got.lower() and "login" not in got.lower())
    print(f"{sum(ok)}/{len(ok)} passed", flush=True)
    os._exit(0 if all(ok) else 1)

asyncio.run(main())
