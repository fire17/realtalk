"""With the real model: find a video, "yes, open it", and a search typed in an app. What is open out of sight is not open for the user. The pages are real, out of sight; the user's own browser and the app are pretended."""
import shims  # noqa: F401  first of all: from here on nothing reaches the real Mac
import asyncio, os, sys, tempfile, time
from pathlib import Path

os.environ["REALTALK_HOME"] = tempfile.mkdtemp(prefix="realtalk-test-")
sys.path.insert(0, str(Path(__file__).parent.parent))
from realtalk import computer, quick, web
from realtalk.engine import Engine


class Mac:
    """One app, Tunes, with a search field that finds only after return."""
    def __init__(self): self.did, self.value, self.found = [], "", False

    async def call(self, op, timeout=5, **a):
        await asyncio.sleep(.05)
        if op == "apps": return {"apps": [{"name": "Tunes", "path": "/Applications/Tunes.app", "front": True, "hidden": False}]}
        if op == "front": return {"front": True}
        k = lambda r, role, label, value="", field=False: {"r": r, "role": role, "label": label, "value": value, "x": 9, "y": 20 * r, "press": not field, "field": field, "focused": False, "selected": False, "enabled": True}
        if op == "look": return {"app": "Tunes", "window": "Tunes", "front": True, "nodes": [k(1, "TextField", "Search songs", self.value, True), k(2, "Button", "Library")] + ([k(3, "Button", f"Play {self.value}")] if self.found else [])}
        if op == "type_in": self.did.append(("typed", time.monotonic())); self.value = a["text"]; return {"value": a["text"], "verified": True}
        if op == "keys": self.did.append((a.get("combo"), time.monotonic())); self.found = self.found or a.get("combo") == "return"
        if op == "press": self.did.append(("press", time.monotonic()))
        if op == "clipboard": return {"change": 1, "secret": False, "image": False, "text": ""}
        return {"screen": True, "accessibility": True}


async def main():
    ok, opened = [], []

    def check(name, good, why=""): ok.append(bool(good)); print("  PASS" if good else "  FAIL", name, "" if good else why, flush=True)

    async def show(self, url): opened.append(url); return f"In the user's own browser now. {url} is playing, in front of them"
    web.Own.open = show
    computer.installed_apps = quick.installed_apps = lambda: {"Tunes": "/Applications/Tunes.app"}
    e = Engine(silent=True, muted=True, mic=False); said, calls = [], []
    e.settings.values.update(learn=False, aware=False, say_news=False)
    mac = Mac(); e.native = e.tools.native = e.tools.quick.native = e.tools.computer.native = mac
    run = e.tools.run

    def hear(k, d):
        if k == "reply" and d["done"] and d["text"]: said.append(d["text"]); print("     realtalk:", d["text"][:220], flush=True)
        if k == "error": print("     ERROR", d, flush=True)
    e.listen(hear)

    async def ran(name, args):
        out = await run(name, args); calls.append((name, args)); print("     tool:", name, str(args)[:150], "->", str(out.get("text"))[:90].replace("\n", " "), flush=True); return out
    e.tools.run = ran
    e.spawn(e.run())

    async def ask(text, most=70):
        n = len(said); print("  user:", text, flush=True); await e.type(text); end, last = time.monotonic() + most, time.monotonic()
        while time.monotonic() < end and time.monotonic() - last < 3:
            await asyncio.sleep(.05)
            if e.active or e.asked or e.working or e.thoughts or e.speaker.speaking: last = time.monotonic()
        return " ".join(said[n:])
    t = await ask("תמצא לי ביוטיוב סרטון של נאס״א על טלסקופ ג׳יימס ווב")
    check("finds one, and does not say it is open", any(w in t for w in ("Webb", "ווב", "NASA", "נאס")) and not any(w in t for w in ("פתוח עכשיו", "פתחתי")) , t)
    t = await ask("כן, תפתח אותו")
    check("it is on the user's screen when it says so", opened and "watch" in opened[-1], (opened, t))
    n = len(calls); t = await ask("Search for Yesterday in Tunes.")
    typed = [c for c in calls[n:] if c[0] in ("computer", "script")]
    combos = [d for d, _ in mac.did]
    check("typed and entered in one action", combos[:2] == ["typed", "return"] and mac.did[1][1] - mac.did[0][1] < .5 and not any(c[1].get("action") == "key" for c in typed), (combos, typed))
    print(f"{sum(ok)}/{len(ok)} passed", flush=True)
    try: await asyncio.wait_for(e.close(), 6)
    finally: os._exit(0 if all(ok) else 1)

asyncio.run(main())
