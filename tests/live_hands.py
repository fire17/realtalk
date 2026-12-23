"""Every way of acting on a real window: one of our own, for a few seconds. It moves the mouse and takes the keyboard, so it only runs when nobody has touched the Mac for two minutes (or with --now)."""
import shims  # noqa: F401  first of all: from here on nothing reaches the real Mac
import asyncio, os, re, subprocess, sys, tempfile, time
from pathlib import Path

os.environ["REALTALK_HOME"] = tempfile.mkdtemp(prefix="realtalk-test-")
here = Path(__file__).parent
sys.path.insert(0, str(here.parent))
from realtalk.computer import Computer
from realtalk.native import Native
from realtalk.script import Script, Stopped, Words

idle = int(re.search(r'"HIDIdleTime" = (\d+)', subprocess.run(["ioreg", "-c", "IOHIDSystem"], capture_output=True, text=True).stdout)[1]) / 1e9
if idle < 120 and "--now" not in sys.argv:
    print(f"somebody used this Mac {idle:.0f} seconds ago; not now"); sys.exit(3)

STEPS = [("typing over marked words", 'select("two", inside="Name")\ntype("2")\nread("Name")', "one 2 three"), ("typing at the end", 'focus("Name")\ntype("!")\nread("Name")', "one 2 three!"),
         ("a slider, to a number", 'set("Level", 70)\nread("Level")', "70"), ("a switch, on and still on", 'set("Loud", True)\nset("Loud", True)\n[n for n in find("Loud")][0]', "Loud"),
         ("a pop-up menu", 'choose("Blue", "Colour")\nwait(0.3)\nsee("Blue")', "True"), ("the right button, and its menu", 'right_click("Spot", pick="Move it")\nexpect("menu chose Move it")\n"yes"', "yes"),
         ("resting on it", 'hover("Spot")\n"ok"', "ok"), ("dragging", 'drag("Level", right=-60)\nint(float(read("Level"))) < 70', "True"), ("its windows", 'window()[0]', "Controls"),
         ("a window to the left half", 'window("left")\nwindow("focus", title="Contr")\n"ok"', "ok"), ("what is not there", 'click("Nothing Like It")', "not on screen"), ("the third click marks all", 'click("Name", times=3)\nselected()', "one 2 three!")]


async def main():
    exe = Path(tempfile.mkdtemp()) / "Controls"
    subprocess.run(["swiftc", "-O", "-o", str(exe), str(here / "controls/main.swift")], check=True, stderr=subprocess.DEVNULL)
    front = subprocess.run(["osascript", "-e", 'tell application "System Events" to get name of first process whose frontmost is true'], capture_output=True, text=True).stdout.strip()
    app, n, good = subprocess.Popen([str(exe)]), Native(), 0
    await asyncio.sleep(1)
    try:
        for name, code, want in STEPS:
            t = time.monotonic()
            try: got = str(await Script('open_app("Controls")\n' + code, Words(Computer(n)), 15).run())
            except Stopped as why: got = str(why)
            ok = want in got; good += ok
            print(f"  {'PASS' if ok else 'FAIL'} {name} ({time.monotonic() - t:.1f}s): {got[:140]}", flush=True)
    finally:
        app.kill(); n.close()
        subprocess.run(["osascript", "-e", f'tell application "System Events" to set frontmost of process "{front}" to true'], capture_output=True)
    print(f"{good}/{len(STEPS)} passed", flush=True); os._exit(0 if good == len(STEPS) else 1)

asyncio.run(main())
