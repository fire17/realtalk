"""Five articles about Israel from CNN and Sky News, in a document. The real model, a real agent
(Opus 5.6, low effort) and the real CNN, on another realtalk that is silent and out of sight.

Nothing on this Mac is touched. "The user's own browser" is a stand-in that shows what Sky News has in its public feed, because the
site does not let a browser without a window in, and the user's Chrome is theirs. The document goes to a folder that is deleted at the end."""
import shims  # noqa: F401  first of all: from here on nothing reaches the real Mac
import asyncio, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

os.environ["REALTALK_HOME"] = HOME = tempfile.mkdtemp(prefix="realtalk-test-")
OUT = Path(tempfile.mkdtemp(prefix="realtalk-docs-"))
sys.path.insert(0, str(Path(__file__).parent.parent)); sys.path.insert(0, str(Path(__file__).parent))
from realtalk import computer, control, web
from realtalk.desk import mail
from realtalk.engine import Engine
from tests_native import FakeNative



def sky() -> dict:
    """What Sky News has now, from its own public feed: titles, first lines, dates."""
    import html, re, urllib.request
    feed = urllib.request.urlopen("https://feeds.skynews.com/feeds/rss/world.xml", timeout=15).read().decode()
    get = lambda x, k: html.unescape((re.search(rf"<{k}>(.*?)</{k}>", x, re.S) or [0, ""])[1]).strip()
    items = [{k: get(x, k) for k in ("title", "link", "description", "pubDate")} for x in re.findall(r"<item>(.*?)</item>", feed, re.S)]
    return {"https://news.sky.com/world": "World News | Sky News\nnews.sky.com/world\n\n" + "\n".join(f"## {i['title']}\n{i['link']}" for i in items)} | {i["link"]: f"{i['title']}\nSky News, {i['pubDate']}\n{i['link']}\n\n{i['description']}" for i in items}


SKY = sky()


class Own:
    """The user's browser, pretended."""
    at, opened = "", []

    def __init__(self, *a, **k): pass

    async def open(self, url):
        Own.at = url; Own.opened.append(url); await asyncio.sleep(.4)
        return SKY.get(url.rstrip("/"), SKY["https://news.sky.com/world"] if "sky" in url else "a page")

    async def address(self): return Own.at

    async def run(self, action, target, text, enter, way, most):
        if action in ("open", "read") and "." in target: return "\n\n".join([await self.open(web.address(t)) for t in target.split()])
        if action == "click":
            hit = next((l for l in SKY if target and any(w in SKY[l].splitlines()[0] for w in [target])), None)
            return await self.open(hit) if hit else "nothing here has that"
        return SKY.get(Own.at.rstrip("/"), "World News")


async def main():
    from realtalk import quick, tools
    touched, cards = [], []

    async def nowhere(*argv, **k): touched.append(argv); return ""
    quick.execute = tools.execute = computer.execute = nowhere
    web.Own = Own
    native = FakeNative(); real = native.call

    async def call(op, timeout=5, **a):
        if op == "card": cards.append(a); return {"ok": True}
        if op == "look": return {"app": a.get("app", ""), "window": "", "front": False, "nodes": [{"r": 1, "role": "StaticText", "label": "a document", "value": "", "press": False, "field": False, "focused": False, "selected": False, "enabled": True, "x": 1, "y": 1}]}
        return await real(op, **a)
    native.call, native.close = call, lambda: None
    e = Engine(silent=True, mic=False)
    e.native = e.tools.native = e.tools.quick.native = e.tools.computer.native = native
    began, said, used = time.monotonic(), [], []
    stamp = lambda: f"{time.monotonic() - began:6.1f}"

    def hear(k, d):
        if k == "tool" and d["state"] != "running": used.append(d["tool"] + " " + str((d.get("args") or {}).get("action", ""))); print("  ", stamp(), d["state"], d["name"][:60], "|", d["text"][:200].replace("\n", " "), flush=True)
        elif k == "tool" and d["tool"] == "helper" and d["id"].startswith("task-"): print("  ", stamp(), "  …", d["name"][:150], flush=True)
        elif k == "reply" and d["done"] and d["text"]: said.append(d["text"]); print("  ", stamp(), "SAYS", d["text"][:500], flush=True)
    e.listen(hear)
    server = await control.serve(e.command)
    e.spawn(e.run())

    async def until(what, most):
        end = time.monotonic() + most
        while time.monotonic() < end and not what(): await asyncio.sleep(.1)
        return what()

    async def quiet(secs=1.5, most=30):
        last = end = time.monotonic(); end += most
        while time.monotonic() < end:
            await asyncio.sleep(.05)
            if e.active or e.asked or e.working or e.thoughts or e.speaker.speaking: last = time.monotonic()
            elif time.monotonic() - last > secs: return
    ok = []

    def check(name, good, why=""): ok.append(bool(good)); print("  PASS" if good else "  FAIL", name, why if not good else "", flush=True)
    async def say(t): print("\n>", t); said.clear(); await e.type(t)
    only = sys.argv[1:] or ["cnn", "small"]
    if "small" in only:
        used.clear(); await say("מה הכותרת הראשונה עכשיו ב-CNN?")
        await until(lambda: said and any("web" in u for u in used), 25); await quiet()
        check("a quick look at one page it does itself", any(u.startswith("web") for u in used) and not any(u.startswith("helper") for u in used), used)
        used.clear(); await say("תראה לי את זה בדפדפן שלי.")
        await until(lambda: Own.opened, 20); await quiet()
        check("and shows it in the user's browser when asked", Own.opened and "cnn" in Own.opened[-1], Own.opened)
        Own.opened.clear()
    if "cnn" in only:
        used.clear(); start = time.monotonic()
        await say(f"תמצא ב-CNN ובסקיי ניוז חמישה מאמרים שקשורים לישראל, ותכין מהם מסמך וורד עם סיכומים. תשמור אותו בתיקייה {OUT}")
        check("gave it to the agent in the background", await until(lambda: e.desk.helping(), 25), used)
        print("   given after", round(time.monotonic() - start, 1), "s"); await quiet(1.5, 12)
        check("said shortly that it is on it, and not that it is done", said and sum(map(len, said)) < 220 and not any(w in " ".join(said) for w in ("מוכן", "סיימתי")), said)
        t = max(mail().values(), key=lambda t: t["t"])
        check("smart, on its lowest effort", (t.get("model"), t.get("effort")) == ("claude-opus-5-6", "low"), t)
        await say("אגב, כמה זה שבע כפול שמונה?")
        await until(lambda: any(w in s for w in ("56", "חמישים ושש", "חמשים ושש") for s in said), 15)
        check("goes on talking while it works", any(w in s for w in ("56", "חמישים ושש", "חמשים ושש") for s in said), said)
        await say("איך זה מתקדם?"); await until(lambda: said, 15); await quiet(1.5, 10)
        check("knows how far it is", said and not any(w in " ".join(said) for w in ("לא רץ", "לא יודע")), said)
        said.clear()
        await until(lambda: not e.desk.helping(), 300)
        took = time.monotonic() - start; print("   finished after", round(took), "s")
        await until(lambda: said, 20); await quiet(2, 25)
        docs = list(OUT.glob("*.docx"))
        text = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(docs[0])], capture_output=True, text=True).stdout if docs else ""
        print("   document:", docs, len(text), "characters\n" + "\n".join("     " + l for l in text.splitlines()[:60]))
        check("the document is there", bool(docs))
        check("five articles, from both sites, in Hebrew", text.lower().count("cnn") >= 2 and "sky" in text.lower() + text.replace("סקיי", "sky") and sum("\u05d0" <= c <= "\u05ea" for c in text) > 500, text[:200])
        check("the site that refuses was read in the user's own browser", any("sky" in u for u in Own.opened), Own.opened)
        check("told the user by itself, shortly", said and sum(map(len, said)) < 700 and not any("/" in s and "docx" in s for s in said), said)
        check("showed what it reads", len(cards) > 6 and any(c.get("reading") for c in cards) and any(c.get("close") for c in cards), len(cards))
        check("took under three minutes", took < 180, took)
        touched.clear(); await say("תפתח לי אותו."); await until(lambda: touched, 20); await quiet()
        check("opens it when asked", any("docx" in str(a) for a in touched), touched)
        n = len(mail()); await say("תוסיף למסמך בהתחלה פסקה אחת שמסכמת את כולן.")
        await until(lambda: len(mail()) > n, 20); t2 = max(mail().values(), key=lambda t: t["t"])
        check("a follow-up goes to the same agent", t2["id"] != t["id"] and t2.get("resume") and t2["resume"] in str(mail()[t["id"]].get("to")), t2)
        await until(lambda: not e.desk.helping(), 150); print("   finished after", round(time.time() - t2["t"] / 1000), "s"); await until(lambda: said, 20); await quiet(2, 20)
    check("nothing else on this Mac was touched", all("docx" in str(a) for a in touched), touched)
    print("   cost:", [round(t.get("cost") or 0, 2) for t in mail().values()])
    print(f"{sum(ok)}/{len(ok)} passed", flush=True)
    server.close(); await web.end(); await e.close()
    shutil.rmtree(HOME, ignore_errors=True)
    if "--keep" not in sys.argv: shutil.rmtree(OUT, ignore_errors=True)
    os._exit(0 if all(ok) else 1)

asyncio.run(main())
