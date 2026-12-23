"""The live graph with the real model and the real agents on this Mac (looked at, not messaged). Drives headless Chrome,
checks that the page counted every event realtalk recorded, and saves pictures. Usage: live_graph.py OUT_DIR"""
import shims  # noqa: F401  first of all: from here on nothing reaches the real Mac
import asyncio, base64, json, os, subprocess, sys, tempfile, urllib.request
from pathlib import Path

os.environ["REALTALK_HOME"] = tempfile.mkdtemp(prefix="realtalk-test-")
sys.path.insert(0, str(Path(__file__).parent.parent))
import websockets
from realtalk import trace
from realtalk.engine import Engine

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp())
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


async def main():
    e = Engine(silent=True, mic=False)
    e.spawn(e.run())
    while not (e.connected and e.view.server and e.desk.agents): await asyncio.sleep(.1)
    prof = tempfile.mkdtemp()
    chrome = subprocess.Popen([CHROME, "--headless=new", f"--user-data-dir={prof}", "--remote-debugging-port=9377", "--window-size=1500,900", "--hide-scrollbars", "--no-first-run", e.view.url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    page = None
    for _ in range(60):
        await asyncio.sleep(.25)
        try:
            page = next(p for p in json.load(await asyncio.to_thread(urllib.request.urlopen, "http://127.0.0.1:9377/json")) if p["type"] == "page")
            break
        except Exception: pass
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
        n = 0
        problems = []

        async def cdp(method, **params):
            nonlocal n
            n += 1
            await ws.send(json.dumps({"id": n, "method": method, "params": params}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("method") in ("Runtime.exceptionThrown", "Log.entryAdded"): problems.append(str(m["params"])[:300])
                if m.get("id") == n: return m.get("result") or m
        js = lambda x: cdp("Runtime.evaluate", expression=x, returnByValue=True, awaitPromise=True)

        async def shot(name):
            (OUT / f"{name}.png").write_bytes(base64.b64decode((await cdp("Page.captureScreenshot", format="png"))["data"]))
        await cdp("Runtime.enable"); await cdp("Log.enable")
        await asyncio.sleep(1.5); await shot("1-quiet")
        await e.type("Show a purple heart, tell me the time, and tell me which agents are working right now.")
        await asyncio.sleep(2.2); await shot("2-busy")
        for _ in range(120):
            await asyncio.sleep(.1)
            if not (e.active or e.asked or e.speaker.speaking or e.jobs and any("_run_tools" in repr(j) for j in e.jobs)): break
        await js("document.querySelector('#find').value='quick';0")
        busiest = max((k for k in trace.nodes if k.startswith("agent:")), key=lambda k: trace.nodes[k].get("status") == "working")
        await js(f"pick({json.dumps(busiest)})"); await asyncio.sleep(1); await shot("3-inside")
        for _ in range(40):
            await asyncio.sleep(.1)
            mine, page_ = sum(f["n"] for f in trace.flows), (await js("[__rt.total,__rt.seq,__rt.nodes.size]"))["result"]["value"]
            if mine == page_[0]: break
        print("events recorded", mine, "| counted by the page", page_[0], "| things", len(trace.nodes), "on the page", page_[2])
        print("page problems:", problems or "none")
        ok = mine == page_[0] and not problems and page_[2] == len(trace.nodes)
    chrome.terminate()
    print("PASS" if ok else "FAIL", OUT, flush=True)
    os._exit(0 if ok else 1)

asyncio.run(main())
