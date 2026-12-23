"""`realtalk engine` with the real models, in two apps at once. The microphone is a file with synthetic speech, the light is a file, nothing is played aloud."""
import shims  # noqa: F401  first of all: from here on nothing reaches the real Mac
import asyncio, json, os, subprocess, sys, tempfile, time
from pathlib import Path

D = Path(tempfile.mkdtemp(prefix="realtalk-test-")); ROOT = Path(__file__).parent.parent
(D / "light").write_text("off")
HE = "תפתח את המפה של המשימות ותראה לי את כל מה שעדיין פתוח"
EN = "Take me to the realtalk engine and zoom out so I can see everything"
SHOP = [{"type": "function", "name": "go", "description": "Show a place on the map. Answers with what is on the screen then.", "parameters": {"type": "object", "properties": {"place": {"type": "string"}}, "required": ["place"]}},
        {"name": "finish", "description": "Mark a task on the map as done.", "parameters": {"type": "object", "properties": {"task": {"type": "string"}}, "required": ["task"]}}]


def say(voice, text):
    f = D / "x.wav"; subprocess.run(["/usr/bin/say", "-v", voice, "-o", str(f), "--data-format=LEI16@24000", text], check=True); return f.read_bytes()[4096:]


class App:
    def __init__(self, name, **more):
        self.name, self.mic = name, D / f"{name}.raw"; self.mic.write_bytes(b""); self.got, self.tools = [], []
        self.file = D / f"{name}.json"; self.file.write_text(json.dumps({"v": 1, "name": name, **more}, ensure_ascii=False))
        self.env = {**os.environ, "REALTALK_HOME": str(D / "main"), "REALTALK_PRETEND": json.dumps({"mic": str(self.mic), "light": str(D / "light")})}

    async def open(self, answer=None):
        self.p = await asyncio.create_subprocess_exec(sys.executable, "-c", "from realtalk.cli import main; main()", "engine", "--profile", str(self.file), stdin=-1, stdout=-1, cwd=str(ROOT), env=self.env, limit=1 << 22)

        async def read():
            while line := await self.p.stdout.readline():
                r = json.loads(line); r["_t"] = time.monotonic(); self.got.append(r)
                if r["is"] == "tool": self.tools.append((r["name"], r["args"])); self.do("result", id=r["id"], output=answer(r["name"], r["args"]))
                if r["is"] in ("tool", "problem", "ready") or r["is"] in ("user", "reply") and r["done"]: print(f"     {self.name}: {({k: v for k, v in r.items() if k != '_t'})}"[:330], flush=True)
        asyncio.create_task(read()); return self

    def do(self, what, **m): self.p.stdin.write((json.dumps({"do": what, **m}, ensure_ascii=False) + "\n").encode())

    async def until(self, test, since=0, secs=25):
        end = time.monotonic() + secs
        while time.monotonic() < end:
            if r := next((r for r in self.got[since:] if test(r)), None): return r
            await asyncio.sleep(.02)
        return None

    async def quiet(self):
        """Until it has said all of it, and nothing more comes."""
        while True:
            last = len(self.got); await asyncio.sleep(1.8)
            speaking = next((r["on"] for r in reversed(self.got) if r["is"] == "speaking"), False)
            if not speaking and not any(r["is"] in ("reply", "tool", "speaking", "user") for r in self.got[last:]): return

    async def ask(self, text):
        n = len(self.got); self.do("type", text=text); await self.until(lambda r: r["is"] == "reply" and r["done"] and r["text"], n)
        await self.quiet()
        return " ".join(r["text"] for r in self.got[n:] if r["is"] == "reply" and r["done"])


async def main():
    ok = []

    def check(name, good, why=""): ok.append(bool(good)); print("  PASS" if good else "  FAIL", name, "" if good else why, flush=True)
    where = {"now": "the whole map"}

    def map_(name, args):
        if name == "go": where["now"] = args.get("place"); return {"ok": True, "on_screen": f"the place {args.get('place')}, with 3 open tasks: paint, wire, test"}
        return {"ok": False, "why": "that task needs a check first"}
    a = await App("map", persona="Map is an app that shows work as roads and places. Places: home, the workshop, the harbour.", tools=SHOP, memory="session", keywords=["realtalk", "engine"]).open(map_)
    b = await App("kitchen", persona="Kitchen is an app for recipes.", tools=[], memory="session").open(lambda *x: "")
    print("dictate"); n = 0; a.do("mode", mode="dictate")
    check("dictation starts", m := await a.until(lambda r: r["is"] == "mic" and r["open"]))
    for voice, text, want in (("Carmit", HE, ("המפה", "פתוח")), ("Samantha", EN, ("realtalk", "everything"))):
        pcm = say(voice, text); n = len(a.got); began = time.monotonic()
        with open(a.mic, "ab") as fh: fh.write(pcm + bytes(48000 * 2))
        first = await a.until(lambda r: r["is"] == "user" and r["text"], n); last = await a.until(lambda r: r["is"] == "user" and r["done"], n); long = len(pcm) / 48000
        check(f"words after {first['_t'] - began:.2f}s, all of it {last['_t'] - began - long:.2f}s after the last word ({long:.1f}s spoken)", first and last and first["_t"] - began < 2.2 and all(w in last["text"] for w in want), last)
    check("and nobody answered", not any(r["is"] in ("reply", "tool") for r in a.got))
    print("talk"); began = time.monotonic(); n = len(a.got); a.do("mode", mode="talk"); r = await a.until(lambda r: r["is"] == "ready", n); m = await a.until(lambda r: r["is"] == "mic" and r["open"], n)
    check(f"the conversation is open after {m['_t'] - began:.2f}s", m)
    t = await a.ask("קח אותי לסדנה"); check("goes there with the app's tool, and says little", a.tools and a.tools[-1][0] == "go" and len(t) < 90, (a.tools, t))
    t = await a.ask("Mark paint as done."); check("does not say it is done when the app says no", a.tools[-1][0] == "finish" and not t.lower().strip().startswith(("done", "yes")) and any(w in t.lower() for w in ("check", "can't", "couldn't", "not", "needs")), t)
    t = await a.ask("Open WhatsApp and write to Dana."); check("knows that this is not here", len(a.tools) == 2 and any(w in t.lower() for w in ("can't", "cannot", "not", "only", "outside")), (a.tools, t))
    n, pcm = len(a.got), say("Samantha", "Take me to the harbour, please.")
    with open(a.mic, "ab") as fh: fh.write(pcm + bytes(48000 * 3))
    check("hears, too", await a.until(lambda r: r["is"] == "tool" and "harbo" in json.dumps(r["args"]).lower(), n), a.got[-3:]); await a.quiet()
    n = len(a.got); a.do("type", text="Count slowly from one to forty, out loud."); await a.until(lambda r: r["is"] == "speaking" and r["on"], n); await asyncio.sleep(2)
    with open(a.mic, "ab") as fh: fh.write(say("Samantha", "Stop. Take me home, please.") + bytes(48000 * 3))
    u = await a.until(lambda r: r["is"] == "user" and r["done"] and "home" in r["text"].lower(), n); t = await a.until(lambda r: r["is"] == "tool" and "home" in json.dumps(r["args"]).lower(), n)
    check("who talks over it is heard, and it goes there", u and t and any(r.get("cut") for r in a.got[n:]), a.got[-4:]); await a.quiet()
    print("two at once"); await a.ask("Keep the word tangerine in mind."); b.do("mode", mode="talk"); await b.until(lambda r: r["is"] == "mic" and r["open"]); await b.ask("Keep the word accordion in mind.")
    tb = await b.ask("Which words did I ask you to keep in mind? Say all of them, or that there are none."); ta = await a.ask("Which words did I ask you to keep in mind? Say all of them, or that there are none.")
    check("each knows only its own", "tangerine" in ta.lower() and "accordion" not in ta.lower() and "accordion" in tb.lower() and "tangerine" not in tb.lower(), (ta, tb))
    for x in (a, b): x.do("mode", mode="off"); await x.until(lambda r: r["is"] == "mode" and r["mode"] == "off")
    check("nothing on the disk, and the light as it was", not any(w in f.read_bytes() for f in D.rglob("*") if f.is_file() and f.suffix not in (".raw", ".wav") for w in (b"tangerine", b"accordion")) and (D / "light").read_text() == "off")
    print("   used:", {x.name: sum(r["tokens"] for r in x.got if r["is"] == "used") for x in (a, b)}, "| problems:", [r["text"] for x in (a, b) for r in x.got if r["is"] == "problem"])
    for x in (a, b): x.p.stdin.close()
    print(f"{sum(ok)}/{len(ok)} passed", flush=True); os._exit(0 if all(ok) else 1)

asyncio.run(main())
