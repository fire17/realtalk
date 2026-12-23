"""Does the real model write scripts when it should, keep what worked, and use the background? In a pretend chat app; nothing on this Mac is touched."""
import shims  # noqa: F401  first of all: from here on nothing reaches the real Mac
import asyncio, json, os, sys, tempfile, time
from pathlib import Path

os.environ["REALTALK_HOME"] = tempfile.mkdtemp(prefix="realtalk-test-")
sys.path.insert(0, str(Path(__file__).parent.parent)); sys.path.insert(0, str(Path(__file__).parent))
from realtalk import computer, ways
from realtalk.engine import Engine


class Chat:
    """The search box hides behind 'Chats', like it did in WhatsApp."""
    people = ["Gordon Brenner", "Dana Levi", "Daniel guitar teacher", "Daniel Amir", "Family", "Work"]

    def __init__(self): self.tab, self.query, self.open, self.text, self.cursor, self.sent, self.n = "Updates", "", "", "", 0, [], 0

    def nodes(self):
        k = lambda r, role, label, value="", field=False, press=True: {"r": r, "role": role, "label": label, "value": value, "x": 9 * r, "y": 50 * r, "press": press and not field, "field": field, "focused": self.cursor == r, "selected": False, "enabled": True}
        out = [k(1, "Button", "Updates"), k(2, "Button", "Chats"), k(3, "Button", "Settings")]
        if self.tab == "Chats":
            out += [k(4, "TextField", "Search", self.query, True)] + [k(10 + i, "Button", p) for i, p in enumerate(self.people) if self.query.lower() in p.lower()][: 9 if self.query else 1]
        if self.open:
            out += [k(30, "Heading", self.open, press=False), k(31, "TextArea", "Compose message", self.text, True), k(32, "Button", "Send")]
        return out

    async def call(self, op, timeout=5, **a):
        self.n += 1
        if op == "apps": return {"apps": [{"name": "ChatApp", "path": "/Applications/ChatApp.app", "front": True, "hidden": False}]}
        if op == "look": return {"app": "ChatApp", "window": "ChatApp", "front": True, "nodes": self.nodes()}
        if op == "press":
            n = next(x for x in self.nodes() if x["r"] == a["ref"])
            if n["label"] in ("Updates", "Chats", "Settings"): self.tab = n["label"]
            elif n["field"]: self.cursor = n["r"]                      # a click in a field puts the cursor there
            elif n["label"] == "Send": self.sent.append((self.open, self.text)); self.text = ""
            else: self.open, self.text, self.cursor = n["label"], "", 31      # opening a chat puts the cursor in its field, as WhatsApp does
        if op == "select": self.cursor = a["ref"]; return {"selected": ""}
        if op == "type_in":
            self.cursor = a["ref"]
            if a["ref"] == 4: self.query = a["text"]
            else: self.text = a["text"] if a.get("replace") else self.text + a["text"]
            return {"value": a["text"], "verified": True}
        if op == "clipboard": return {"change": 1, "secret": False, "image": False, "text": ""}
        return {"screen": True, "accessibility": True}


async def main():
    from realtalk import quick, script, tools

    async def nowhere(*argv, **k):
        if argv and "ChatApp" in argv[-1]: return ""
        raise RuntimeError("this is a pretend Mac; there is only ChatApp, and it is open")
    quick.execute = tools.execute = computer.execute = nowhere
    quick.installed_apps = computer.installed_apps = lambda: {"ChatApp": "/Applications/ChatApp.app"}
    e = Engine(silent=True, mic=False)
    app = Chat()
    e.native = e.tools.native = e.tools.quick.native = e.tools.computer.native = app
    calls, said, results = [], [], {}
    wrote = []
    real = app.call

    async def call(op, timeout=5, **a):
        got = await real(op, timeout, **a)
        if op == "type_in" and a["ref"] != 4: wrote.append((app.open, app.text))
        return got
    app.call = call
    e.listen(lambda k, d: (calls.append(d), print("   ", d["state"], d["name"][:60], (d.get("args") or {}).get("code", "")[:700].replace("\n", "\n        "), "|", d["text"][:160].replace("\n", " "))) if k == "tool" and d["state"] != "running" else said.append(d["text"]) if k == "reply" and d["done"] and d["text"] else print("    note", d["text"][:160]) if k == "note" else None)
    e.spawn(e.run())

    async def ask(text, secs=40):
        calls.clear(); said.clear(); began = last = time.monotonic()
        print("\n>", text); await e.type(text)
        while time.monotonic() - began < secs:
            await asyncio.sleep(.05)
            if e.active or e.asked or e.working or e.speaker.speaking: last = time.monotonic()
            elif time.monotonic() - last > 2: break
        print("    said:", " ".join(said)[:600], f"({last - began:.1f}s, {len(calls)} calls)")
        return last - began

    def check(name, ok): results[name] = bool(ok); print("  PASS" if ok else "  FAIL", name, flush=True)
    await ask("In ChatApp, write 'on my way' to Gordon, then 'see you at five' to Dana, then 'happy birthday' to Family. Do not send any of them.")
    check("three things in one script", ("Gordon Brenner", "on my way") in wrote and ("Dana Levi", "see you at five") in wrote and ("Family", "happy birthday") in wrote and any(c["name"].startswith("script") for c in calls) and len(calls) <= 7 and not app.sent)
    for _ in range(60):
        await asyncio.sleep(.1)
        if script.macros() or ways.load(): break
    check("kept a way to do it again", script.macros() or ways.load())
    app.tab, app.query, app.open, app.text = "Updates", "", "", ""
    took = await ask("Now write 'hello' to Work, without sending.")
    check("and used it, in one call", ("Work", "hello") in wrote and len(calls) <= 2 and took < 14)
    await ask("In the background, wait four seconds and then tell me what the first button in ChatApp is called. Meanwhile tell me what 6 times 7 is.")
    check("goes on talking while something runs", "42" in " ".join(said) and any((c.get("args") or {}).get("background") for c in calls))
    end = time.monotonic() + 25                       # what was said is kept: the result may have come while it was still talking
    while time.monotonic() < end and not any("pdates" in s for s in said): await asyncio.sleep(.1)
    print("    said:", said)
    check("and says what came out of it", any("pdates" in s or "עדכונים" in s for s in said))
    print(f"{sum(results.values())}/{len(results)} passed", flush=True); os._exit(0 if all(results.values()) else 1)

asyncio.run(main())
