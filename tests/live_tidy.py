"""The real model merging what was learned into general ways. Silent, and nothing on this Mac is touched."""
import shims  # noqa: F401  first of all: from here on nothing reaches the real Mac
import asyncio, json, os, sys, tempfile, time
from pathlib import Path

os.environ["REALTALK_HOME"] = tempfile.mkdtemp(prefix="realtalk-test-")
sys.path.insert(0, str(Path(__file__).parent.parent))
from realtalk import ways
from realtalk.engine import Engine

click, typ = lambda t: {"action": "click", "target": t}, lambda t, x: {"action": "type", "target": t, "text": x}
BEFORE = [
    {"name": "open_gordon_chat", "about": "opens the chat with Gordon", "app": "WhatsApp", "params": {}, "steps": [click("Search"), typ("Search", "Gordon"), click("Gordon")], "uses": 3},
    {"name": "open_guitar_teacher", "about": "opens the guitar teacher's chat", "app": "WhatsApp", "params": {}, "steps": [click("Search"), typ("Search", "Daniel"), click("Daniel")], "uses": 2},
    {"name": "find_chat", "about": "finds a chat", "app": "WhatsApp", "params": {"name": "Dana"}, "steps": [click("Search"), typ("Search", "{name}"), click("{name}")], "uses": 1},
    {"name": "new_note", "about": "starts a new note", "app": "Notes", "params": {"text": "milk"}, "steps": [{"action": "key", "keys": "cmd+n"}, typ("note", "{text}")], "uses": 4},
]


async def main():
    e = Engine(silent=True, mic=False)
    ways.save({w["name"]: ways.valid(w) | {"uses": w["uses"], "made": 1} for w in BEFORE})
    e.spawn(e.run())
    while not e.connected: await asyncio.sleep(.05)
    began = time.monotonic()
    print(await e.tidy(), f"in {time.monotonic() - began:.1f}s")
    got = ways.load()
    for w in got.values(): print("  ", w["name"], list(w["params"]), w["app"], len(w["steps"]), "steps,", w["uses"], "uses")
    chat = [w for w in got.values() if w["app"] == "WhatsApp"]
    good = len(chat) == 1 and len(chat[0]["params"]) == 1 and chat[0]["uses"] == 6 and any(w["app"] == "Notes" for w in got.values()) and not e.past()
    print("PASS" if good else "FAIL", flush=True); os._exit(0 if good else 1)

asyncio.run(main())
