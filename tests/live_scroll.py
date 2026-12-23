"""Scrolling for real: two lists in one window, only the named one may move. Opens a small window in the corner for a few seconds, without taking the keyboard."""
import shims  # noqa: F401  first of all: from here on nothing reaches the real Mac
import asyncio, os, subprocess, sys, tempfile, time
from pathlib import Path

os.environ["REALTALK_HOME"] = tempfile.mkdtemp(prefix="realtalk-test-")
here = Path(__file__).parent
sys.path.insert(0, str(here.parent))
from realtalk.computer import Computer
from realtalk.native import Native
from realtalk.quick import Refused


async def main():
    exe = Path(tempfile.mkdtemp()) / "TwoLists"
    subprocess.run(["swiftc", "-O", "-o", str(exe), str(here / "twolists/main.swift")], check=True, stderr=subprocess.DEVNULL)
    front = lambda: subprocess.run(["osascript", "-e", 'tell application "System Events" to get name of first process whose frontmost is true'], capture_output=True, text=True).stdout.strip()
    was = front()
    window = subprocess.Popen([str(exe)])
    n = Native(); c = Computer(n); c.app = "TwoLists"
    results = {}
    async def stay(said=""): pass
    c.enter = stay                                        # so that the user's own app stays in front
    try:
        for _ in range(40):
            await asyncio.sleep(.1)
            try:
                got = await c.look()
                if got.get("areas"): break
            except Exception: pass
        rows = lambda g, k: [x["label"] for x in g["nodes"] if x["label"].startswith(k)]
        print("parts:", c.areas(got))
        async def go(name, test, **a):
            before = await c.look(); t = time.monotonic()
            try: out = await c.run({"action": "scroll", **a})
            except Refused as why: out = f"refused: {why}"
            after = await c.look()
            results[name] = bool(test(before, after, out))
            if name.startswith(("to the", "says")): print("     rows:", rows(before, "Contact")[-2:], "→", rows(after, "Contact")[-2:])
            print(f"  {'PASS' if results[name] else 'FAIL'} {name} ({time.monotonic()-t:.1f}s): {' '.join(out.split())[:150]}")
        only = lambda k, o: lambda b, a, out: rows(b, k) != rows(a, k) and rows(b, o) == rows(a, o)
        await go("the left side", only("Contact", "Message"), target="left", way="down")
        await go("a little, by its name", only("Contact", "Message"), target="Contacts", way="down", amount="little")
        await go("in Hebrew, the other one", only("Message", "Contact"), target="בצד ימין", way="down")
        await go("by something that is in it", only("Message", "Contact"), target=rows(await c.look(), "Message")[2], way="up")
        await go("until something shows", lambda b, a, out: "Contact 120" in rows(a, "Contact") and rows(b, "Message") == rows(a, "Message"), target="Contacts", until="Contact 120")
        await go("to the end", lambda b, a, out: "Contact 200" in rows(a, "Contact") and "end" in out, target="Contacts", amount="end")
        await go("says when it is at the end", lambda b, a, out: out.startswith("Nothing on screen changed") and "already" in out, target="Contacts")
        await go("a part that is not there", lambda b, a, out: "refused" in out and "Contacts" in out, target="settings")
        results["your own app stayed in front"] = front() == was
        print("  front:", was, "→", front())
    finally:
        window.kill(); n.stop() if hasattr(n, "stop") else None
    print(f"{sum(results.values())}/{len(results)} passed", flush=True); os._exit(0 if all(results.values()) else 1)

asyncio.run(main())
