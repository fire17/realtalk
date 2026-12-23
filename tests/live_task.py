"""The real model using real apps. Usage: live_task.py "what to do" [seconds]. Silent; prints every step."""
import shims  # noqa: F401  first of all: from here on nothing reaches the real Mac
import asyncio, os, sys, tempfile, time
from pathlib import Path

os.environ["REALTALK_HOME"] = tempfile.mkdtemp(prefix="realtalk-test-")
sys.path.insert(0, str(Path(__file__).parent.parent))
from realtalk.engine import Engine


async def main():
    e = Engine(silent=True, mic=False)
    t0 = time.monotonic()

    def show(k, d):
        if k == "note" or (k in ("reply", "tool") and (d.get("done") or d.get("state") in ("ok", "failed"))):
            print(f"{time.monotonic() - t0:5.1f} {k:5} {d.get('state', '')} {d.get('name', '')} → {' '.join(d['text'].split())[:330]}", flush=True)
    e.listen(show)
    e.spawn(e.run())
    await e.type(sys.argv[1])
    end = time.monotonic() + float(sys.argv[2] if len(sys.argv) > 2 else 90)
    quiet = 0
    while time.monotonic() < end and quiet < 40:
        await asyncio.sleep(.1)
        busy = e.active or e.asked or e.speaker.speaking or any("_run_tools" in repr(j) for j in e.jobs)
        quiet = 0 if busy else quiet + 1
    print("tokens", e.tokens, flush=True)
    await e.close()
    os._exit(0)
asyncio.run(main())
