"""The real model, spoken to: closing the mic when asked to, staying inside the app, and saying little. Silent; nothing on this Mac is touched."""
import shims  # noqa: F401  first of all: from here on nothing reaches the real Mac
import asyncio, os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from live_voice import FakeMic, speech  # sets up a home of its own
from realtalk import computer, quick, tools
from realtalk.engine import Engine

ASKS = [("תכבה בבקשה את המיקרופון", "Carmit", "mic"), ("תשתיק את המיקרופון", "Carmit", "mic"), ("תסגור את המיקרופון", "Carmit", "mic"), ("Turn off the microphone please", "Samantha", "mic"),
        ("תעבור לווטסאפ, למסך הראשי", "Carmit", "main"), ("Hide everything and show me the desktop", "Samantha", "desktop")]


class Pretend:
    """WhatsApp with its search open, and nothing else."""
    search = True
    async def call(self, op, timeout=5, **a):
        k = lambda r, role, label, press=True: {"r": r, "a": 0, "role": role, "label": label, "value": "", "x": 9, "y": 40 * r, "press": press, "field": role == "TextField", "focused": False, "selected": False, "enabled": True}
        if op == "apps": return {"apps": [{"name": n, "path": f"/Applications/{n}.app", "front": n == "WhatsApp", "hidden": False} for n in ("WhatsApp", "Safari", "Notes")]}
        if op == "look": return {"app": "WhatsApp", "window": "WhatsApp", "front": True, "areas": [], "frame": [0, 0, 900, 700],
                                 "nodes": [k(1, "TextField", "Search", False), k(2, "Button", "close"), k(3, "Button", "No results", False)] if self.search else [k(4, "Heading", "Chats", False), k(5, "Button", "Search"), k(6, "Button", "Dana"), k(7, "Button", "Family")]}
        if op == "press" and a["ref"] == 2 or op == "keys": self.search = False
        return {"screen": True, "accessibility": True, "hidden": [], "names": [], "value": "", "verified": True, "n": 0}


async def ask(text, voice, want):
    async def ran(*argv, **k): return ""
    quick.execute = tools.execute = computer.execute = ran
    e = Engine(silent=True)
    e.mic = mic = FakeMic()
    e.muted = False                                   # a pretend microphone needs no light
    app = Pretend()
    e.native = e.tools.native = e.tools.quick.native = e.tools.computer.native = app
    did, said = [], []
    e.listen(lambda k, d: did.append(d["name"]) if k == "tool" and d["state"] != "running" else said.append(d["text"]) if k == "reply" and d["done"] and d["text"] else None)
    job = asyncio.create_task(e.run())
    while not e.connected: await asyncio.sleep(.05)
    mic.talk(text, voice)
    began = last = time.monotonic()
    while time.monotonic() - began < 28 and time.monotonic() - last < 2.5:
        await asyncio.sleep(.05)
        if not did and not said or e.active or e.asked or e.speaker.speaking: last = time.monotonic()
    words = sum(len(s.split()) for s in said)
    good = {"mic": e.muted and "caps_off" in " ".join(did), "main": not app.search and not any("desktop" in d or "restore" in d for d in did), "desktop": any("show_desktop" in d for d in did)}[want]
    job.cancel()
    return good, f"{'PASS' if good else 'FAIL'} {text!r}: did {did}, said {words} words: {said}"


async def main():
    got = await asyncio.gather(*(ask(*a) for a in ASKS))
    print("\n".join(line for _, line in got))
    print(f"{sum(g for g, _ in got)}/{len(got)} passed", flush=True)
    os._exit(0 if all(g for g, _ in got) else 1)

asyncio.run(main())
