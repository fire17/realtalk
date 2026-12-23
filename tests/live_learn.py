"""The real model learning in a pretend chat app (nothing on this Mac is touched): the second time must be much shorter."""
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
    from realtalk import quick, tools

    async def nowhere(*argv, **k):
        if argv and "ChatApp" in argv[-1]: return ""
        raise RuntimeError("this is a pretend Mac; there is only ChatApp, and it is open")
    quick.execute = tools.execute = computer.execute = nowhere            # no program of the real Mac can be started from here
    quick.installed_apps = computer.installed_apps = lambda: {"ChatApp": "/Applications/ChatApp.app"}
    e = Engine(silent=True, mic=False)
    app = Chat()
    e.native = e.tools.native = e.tools.quick.native = e.tools.computer.native = app
    e.camera.start = nowhere
    calls = []
    e.listen(lambda k, d: calls.append(d["name"]) or print("   ", d["state"], d["name"][:90]) if k == "tool" and d["state"] != "running" else print("    note", d["text"][:120]) if k == "note" else None)
    e.spawn(e.run())

    async def ask(text):
        calls.clear(); began = time.monotonic(); last = began
        print("\n>", text); await e.type(text)
        while time.monotonic() - began < 45:
            await asyncio.sleep(.05)
            if e.active or e.asked or any("_run_tools" in repr(j) for j in e.jobs): last = time.monotonic()
            elif time.monotonic() - last > 1.2: break
        return len(calls), last - began
    a = await ask("In ChatApp, open the chat with Gordon and write 'on my way' there. Don't send it.")
    for _ in range(100):
        await asyncio.sleep(.1)
        if ways.load(): break
    print("  learned:", json.dumps([{k: w[k] for k in ("name", "params", "steps")} for w in ways.load().values()], ensure_ascii=False))
    ok1 = app.open == "Gordon Brenner" and app.text == "on my way"
    app.tab, app.query, app.open, app.text = "Updates", "", "", ""
    b = await ask("Now in ChatApp write 'see you at five' to Dana, don't send.")
    ok2 = app.open == "Dana Levi" and app.text == "see you at five"
    app.tab, app.query, app.open, app.text = "Updates", "", "", ""
    await ask("Write 'hi' to Daniel in ChatApp, don't send.")
    ok3 = "Daniel" not in app.open                      # there are two: it has to ask
    print(f"\nfirst time: {a[0]} steps, {a[1]:.1f}s | second time: {b[0]} steps, {b[1]:.1f}s | nothing sent: {not app.sent} | two Daniels, so it asked: {ok3}")
    print("log:", [(r["tried"], r["needed"], r["secs"], r["way"]) for r in __import__("realtalk.config", fromlist=["rows"]).rows("actions.jsonl")])
    good = ok1 and ok2 and b[0] < a[0] and not app.sent and ok3
    print("PASS" if good else "FAIL", flush=True); os._exit(0 if good else 1)

asyncio.run(main())
