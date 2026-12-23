"""One browser, two places: out of sight, or the user's own Chrome. The same words for both, for realtalk and for any agent.

Out of sight is a Chrome without a window (and without any of the user's logins), driven directly over its own protocol, so a
page is there in a second or two and five can be read at once. `show` moves the page to the user's Chrome, `hide` back.
Every session (realtalk itself, or one agent's task) has its own tab. What a session is looking at is kept in a file, so
`realtalk web …` from any program goes on where the last one stopped.

It says that it is a Chrome without a window. A site that does not want that says no, and then `show` is the way: the user's
own browser, that the user can see. Nothing here pretends to be something else.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import fcntl
import itertools
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

import websockets

from .config import path, write_private
from .ways import and_enter

CHROMES = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
           "/Applications/Chromium.app/Contents/MacOS/Chromium", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")
ACTIONS = ("open", "look", "read", "click", "type", "scroll", "back", "show", "hide", "close")
SHOWN, LONGEST = 70, 9000
NO_ENTRY = re.compile(r"access denied|attention required|just a moment|are you (a )?(robot|human)|verify you are|captcha|forbidden|request blocked|pardon our interruption", re.I)


class Refused(ValueError):
    pass


# ── in the page ──────────────────────────────────────────────────────────────

SEEN = """const seen=e=>{const r=e.getBoundingClientRect();if(r.width<2||r.height<2)return false;const s=getComputedStyle(e);return s.visibility!=='hidden'&&s.display!=='none'&&+s.opacity>0.05};
const flat=t=>(t||'').replace(/\\s+/g,' ').trim();"""
LOOK = "(()=>{" + SEEN + """
const name=e=>flat(e.getAttribute('aria-label')||(e.labels&&e.labels[0]&&e.labels[0].innerText)||e.innerText||e.placeholder||e.title||e.alt||(e.querySelector('img[alt]')||{}).alt||e.name||'').slice(0,160);
const out=[],had=new Set();window.__rt=[];
for(const e of document.querySelectorAll('h1,h2,h3,a[href],button,input:not([type=hidden]),textarea,select,summary,[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[contenteditable=true]')){
 if(!seen(e))continue;
 const t=e.tagName,head=/^H[123]$/.test(t);
 if(head&&e.querySelector('a[href]'))continue;
 const field=/^(TEXTAREA|SELECT)$/.test(t)||t==='INPUT'&&!/^(button|submit|reset|checkbox|radio|image)$/.test(e.type)||e.isContentEditable,label=name(e);
 if(!label&&!field)continue;
 const kind=head?'heading':field?'field':t==='A'||e.getAttribute('role')==='link'?'link':/checkbox|radio/.test(e.type||'')?'checkbox':'button',href=t==='A'?e.href.split('#')[0]:'',key=kind+label+href;
 if(kind!=='field'&&had.has(key))continue;had.add(key);
 const n=head?0:window.__rt.push(e);
 out.push({n,kind,label,href,menu:!!e.closest('nav,header,footer,[role=navigation],[role=banner],[role=contentinfo]'),value:field?String(e.type==='password'?(e.value?'(hidden)':''):e.value||'').slice(0,200):kind==='checkbox'?(e.checked?'on':'off'):''});
 if(out.length>900)break;
}
return JSON.stringify({title:document.title,url:location.href,nodes:out,left:Math.max(0,Math.round((document.documentElement.scrollHeight-innerHeight-scrollY)/innerHeight*10)/10),chars:(document.body||{innerText:''}).innerText.length});})()"""
READ = "(()=>{" + SEEN + """
const no=/(^|[-_ ])(ad|ads|advert|feedback|cookie|consent|newsletter|promo|related|recommend|share|social|footer|nav|menu|comment|comments|sidebar|breadcrumb|toast|modal)([-_ ]|$)/i;
const out_=e=>{for(let x=e;x&&x!==document.body;x=x.parentElement){if(/^(NAV|FOOTER|ASIDE|FORM|BUTTON|FIGCAPTION|NOSCRIPT)$/.test(x.tagName)||no.test(x.id||'')||no.test(typeof x.className==='string'?x.className:''))return true}return false};
const ps=root=>[...root.querySelectorAll('h1,h2,h3,p,li,blockquote,td,pre')].filter(e=>seen(e)&&!e.querySelector('p,li')&&!out_(e)).map(e=>({h:/^H/.test(e.tagName),t:flat(e.innerText)})).filter(x=>x.t.length>(x.h?3:24));
let best=[],most=0;
for(const root of [...document.querySelectorAll('[itemprop=articleBody],article,main,[role=main]'),document.body]){const got=ps(root),n=got.reduce((a,x)=>a+(x.h?0:x.t.length),0);if(n>most*1.25+60){best=got;most=n}}
const meta=k=>(document.querySelector(`meta[property="${k}"],meta[name="${k}"]`)||{}).content||'';
let when=meta('article:published_time')||meta('article:modified_time')||(document.querySelector('time[datetime]')||{getAttribute(){return ''}}).getAttribute('datetime')||'';
const had=new Set(),text=best.filter(x=>!had.has(x.t)&&had.add(x.t)).map(x=>x.h?'\\n## '+x.t:x.t).join('\\n').trim();
return JSON.stringify({title:flat((document.querySelector('h1')||{}).innerText)||document.title,page:document.title,url:location.href,when,site:meta('og:site_name')||location.hostname,by:meta('author')||meta('article:author'),text:text||flat((document.body||{innerText:''}).innerText)});})()"""
STATE = "JSON.stringify([document.readyState,(document.body||{innerText:''}).innerText.length,document.title,location.href])"
WHERE = "(()=>{const e=(window.__rt||[])[%d];if(!e||!e.isConnected)return 'gone';e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return JSON.stringify([r.x+r.width/2,r.y+Math.min(r.height/2,400),e.tagName==='SELECT'])})()"
FOCUS = "(()=>{const e=(window.__rt||[])[%d];if(!e||!e.isConnected)return 'gone';e.focus();if(e.select)e.select();else if(e.isContentEditable)document.getSelection().selectAllChildren(e);return 'ok'})()"


# ── the Chrome without a window ──────────────────────────────────────────────

def home() -> Path:
    d = path("web")
    d.mkdir(exist_ok=True, mode=0o700)
    return d


def ask(port: int, what: str, method: str = "GET", timeout: float = 3):
    with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{what}", method=method), timeout=timeout) as r:
        body = r.read()
    try:
        return json.loads(body)
    except ValueError:
        return body.decode(errors="replace")


def running() -> int:
    """Its port, or 0."""
    try:
        port = int((home() / "chrome" / "DevToolsActivePort").read_text().split()[0])
        ask(port, "/json/version", timeout=1.5)
        return port
    except (OSError, ValueError, IndexError):
        return 0


def start() -> int:
    exe = next((p for p in (os.path.expanduser(c) for c in CHROMES) if os.path.exists(p)), None) or shutil.which("chromium")
    if not exe:
        raise Refused("there is no Chrome on this Mac to read pages with")
    with open(home() / "chrome.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if port := running():
            return port
        d = home() / "chrome"
        d.mkdir(exist_ok=True, mode=0o700)
        (d / "DevToolsActivePort").unlink(missing_ok=True)
        subprocess.Popen([exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={d}", "--no-first-run", "--no-default-browser-check", "--mute-audio", "--window-size=1280,860",
                          "--disable-features=Translate,MediaRouter", "--use-mock-keychain", "about:blank"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if port := running():
                return port
            time.sleep(0.05)
    raise Refused("Chrome did not start")


async def end(idle: float = 0) -> bool:
    """End it, and with it every page out of sight. With `idle`: only if nobody has used it for that many seconds."""
    if idle and any(time.time() - f.stat().st_mtime < idle for f in home().glob("*.json")):
        return False
    port = await asyncio.to_thread(running)
    if not port:
        return False
    with contextlib.suppress(OSError, ValueError, websockets.WebSocketException):
        async with websockets.connect((await asyncio.to_thread(ask, port, "/json/version"))["webSocketDebuggerUrl"], max_size=None) as ws:
            await ws.send(json.dumps({"id": 1, "method": "Browser.close"}))
            await asyncio.sleep(0.2)
    return True


class Tab:
    """One page."""

    def __init__(self, port: int, target: str):
        self.port, self.target, self.ids, self.ws, self.waiting = port, target, itertools.count(1), None, {}

    @classmethod
    async def new(cls) -> "Tab":
        port = await asyncio.to_thread(start)
        t = await asyncio.to_thread(ask, port, "/json/new?about:blank", "PUT")
        return await cls(port, t["id"]).open()

    async def open(self) -> "Tab":
        self.ws = await websockets.connect(f"ws://127.0.0.1:{self.port}/devtools/page/{self.target}", max_size=None, open_timeout=4)
        self.reader = asyncio.create_task(self._read())
        return self

    async def _read(self) -> None:
        with contextlib.suppress(websockets.WebSocketException):
            async for m in self.ws:
                d = json.loads(m)
                if (f := self.waiting.pop(d.get("id"), None)) and not f.done():
                    f.set_result(d)
        for f in self.waiting.values():
            if not f.done():
                f.set_exception(Refused("the page was closed"))

    async def send(self, method: str, timeout: float = 15, **params) -> dict:
        i = next(self.ids)
        f = self.waiting[i] = asyncio.get_running_loop().create_future()
        await self.ws.send(json.dumps({"id": i, "method": method, "params": params}))
        try:
            d = await asyncio.wait_for(f, timeout)
        except asyncio.TimeoutError:
            raise Refused("the page does not answer") from None
        finally:
            self.waiting.pop(i, None)
        if "error" in d:
            raise Refused(d["error"].get("message", "the page refused"))
        return d.get("result") or {}

    async def js(self, code: str, timeout: float = 15):
        d = await self.send("Runtime.evaluate", timeout, expression=code, returnByValue=True, awaitPromise=True, userGesture=True)
        if "exceptionDetails" in d:
            raise Refused("the page could not be read: " + str((d["exceptionDetails"].get("exception") or {}).get("description") or d["exceptionDetails"].get("text"))[:200])
        return (d.get("result") or {}).get("value")

    async def settle(self, most: float = 12, was: str = "") -> None:
        """Until there is something to read and it has stopped growing. News pages never finish loading; nobody waits for that."""
        began, last, still = time.monotonic(), -1, 0
        while time.monotonic() - began < most:
            try:
                ready, chars, _, url = json.loads(await self.js(STATE, 4) or "[]")
            except (Refused, ValueError):
                ready, chars, url = "loading", -1, ""
            moved = not was or url != was or time.monotonic() - began > 1.2
            still = still + 1 if chars == last and ready != "loading" and url != "about:blank" and moved else 0
            if still >= (2 if ready == "complete" else 3) and (chars > 150 or time.monotonic() - began > 3):
                return
            last = chars
            await asyncio.sleep(0.12)

    async def go(self, url: str) -> None:
        d = await self.send("Page.navigate", 25, url=url)
        if d.get("errorText") and "ERR_ABORTED" not in d["errorText"]:
            raise Refused(f"{url} did not open: {d['errorText'].removeprefix('net::')}")
        await self.settle()

    async def picture(self, file: Path) -> Path:
        d = await self.send("Page.captureScreenshot", 8, format="jpeg", quality=62, optimizeForSpeed=True)
        tmp = file.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_bytes(base64.b64decode(d["data"]))
        tmp.replace(file)
        return file

    async def leave(self) -> None:
        if self.ws is not None:
            await self.ws.close()

    async def close(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            await asyncio.to_thread(ask, self.port, f"/json/close/{self.target}")
        await self.leave()


# ── what is said about a page ────────────────────────────────────────────────

def address(said: str) -> str:
    """An address, or a search for the words."""
    said = said.strip()
    if re.match(r"^(https?|file|about|data):", said):
        return said
    if re.fullmatch(r"[\w-]+(\.[\w-]+)+(:\d+)?(/\S*)?", said) or re.match(r"^localhost(:\d+)?(/|$)", said):
        return ("http://" if said.startswith("localhost") else "https://") + said
    if not said:
        raise Refused("say which page")
    return "https://www.bing.com/search?q=" + urllib.parse.quote(said)


def describe(p: dict, find: str = "", links: bool = False, limit: int = SHOWN) -> str:
    nodes = p["nodes"]
    if find:
        words = find.lower().split()
        nodes = [n for n in nodes if all(w in f"{n['label']} {n['href']}".lower() for w in words)] or [n for n in nodes if any(w in f"{n['label']} {n['href']}".lower() for w in words)]
        if not nodes:
            return f"{p['title']} ({p['url']}): nothing here has {find!r}. {len(p['nodes'])} things on it; look without words, scroll, or open another page"
    if not find:                                              # what the page is about first, its menus after
        nodes = [n for n in nodes if not n.get("menu")] + [n for n in nodes if n.get("menu")]
    rows = [f"{str(n['n']) + ' ' if n['n'] else ''}{n['kind']} \"{n['label']}\"" + (f" = \"{n['value']}\"" if n["kind"] in ("field", "checkbox") else "") + (f" {n['href']}" if links and n["href"] else "") for n in nodes[:limit]]
    more = len(nodes) - limit
    return f"{p['title']} ({p['url']}):\n" + "\n".join(rows) + (f"\n(and {more} more; look with words to find one)" if more > 0 else "") + (f"\n(the page goes on for {p['left']} screens)" if p.get("left", 0) >= 1 and not find else "")


def story(r: dict, most: int = LONGEST) -> str:
    head = f"{r['title']}\n{r['site']}{', ' + r['when'][:16].replace('T', ' ') if r['when'] else ''}{', by ' + r['by'][:80] if r['by'] and not r['by'].startswith('http') else ''}\n{r['url']}\n\n"
    return head + r["text"][:most] + (f"\n(cut here; {len(r['text']) - most} more characters)" if len(r["text"]) > most else "")


def refused(title: str, chars: int, url: str) -> str:
    if chars < 1500 and NO_ENTRY.search(title):
        return (f"{urllib.parse.urlparse(url).netloc} does not let a browser without a window in (it says: {title!r}). "
                "It opens in the user's own browser: `show` with the address. Do that if the user asked for this site; otherwise use another source, and say so")
    return ""


# ── one session ──────────────────────────────────────────────────────────────

class Web:
    """`told(what)` hears about every page, for the card and the light. `own` reads the user's Chrome (Own below)."""

    def __init__(self, session: str = "me", told=None, own=None):
        self.session = re.sub(r"[^A-Za-z0-9_-]", "_", session)[:60] or "me"
        self.told, self.own, self.tab = told or (lambda what: None), own, None

    @property
    def file(self) -> Path:
        return home() / f"{self.session}.json"

    def state(self, **new) -> dict:
        try:
            now = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            now = {"place": "hidden", "target": "", "url": ""}
        if new:
            now.update(new, t=time.time())
            write_private(self.file, json.dumps(now))
        return now

    async def page(self) -> Tab:
        """This session's page, as it was left."""
        s = self.state()
        if self.tab is not None and self.tab.target == s["target"] and self.tab.ws.state.name == "OPEN":
            return self.tab
        port = await asyncio.to_thread(running)
        if port and s["target"]:
            with contextlib.suppress(OSError, websockets.WebSocketException, ValueError):
                self.tab = await Tab(port, s["target"]).open()
                return self.tab
        self.tab = await Tab.new()
        self.state(target=self.tab.target)
        if s["url"]:
            await self.tab.go(s["url"])
        return self.tab

    async def run(self, action: str, target: str = "", text: str = "", enter: bool = False, way: str = "down", links: bool = False, most: int = LONGEST, limit: int = SHOWN) -> str:
        action = {"go": "open", "search": "open", "press": "click", "find": "look", "write": "type", "real": "show", "hidden": "hide", "text": "read"}.get(action, action)
        if action not in ACTIONS:
            raise Refused(f"web can: {', '.join(ACTIONS)}")
        if action == "close":
            return await self.close()
        if action in ("show", "hide"):
            return await getattr(self, action)(target, links, most)
        if self.state()["place"] == "real":
            if self.own is None:
                raise Refused("this page is in the user's own browser, and realtalk is not open to read it there. `hide` brings it back out of sight")
            return await self.own.run(action, target, text, enter, way, most)
        if action == "type":
            text, enter = and_enter(text, target, enter or None)
        if action == "read" and len(target.split()) > 1:
            return await self.read_all(target.split(), most)
        tab = await self.page()
        if action == "open" or action == "read" and target:
            await tab.go(address(target))
        elif action == "back":
            was = (await self.now(tab))[2]
            await tab.js("history.back()")
            await tab.settle(8, was)
        elif action == "scroll":
            await tab.js(f"window.scrollBy({{top:innerHeight*{-0.85 if way == 'up' else 0.85},behavior:'instant'}})" if way in ("up", "down") else f"window.scrollTo(0,{'0' if way == 'top' else '1e9'})")
            await asyncio.sleep(0.25)
        elif action == "click":
            was = (await self.now(tab))[2]
            x, y, choice = await self.spot(tab, target)
            if choice:
                raise Refused("that is a list to choose from: use type with the choice as text")
            for kind in ("mousePressed", "mouseReleased"):
                await tab.send("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
            await tab.settle(8, was)
        elif action == "type":
            n = await self.number(tab, target or "", field=True)
            if await tab.js(FOCUS % (n - 1)) == "gone":
                raise Refused("that is not on the page any more; look again")
            if await tab.js(f"(()=>{{const e=window.__rt[{n - 1}];if(e.tagName!=='SELECT')return 0;const o=[...e.options].find(o=>o.text.trim().toLowerCase().includes({json.dumps(text.lower())}));if(o){{e.value=o.value;e.dispatchEvent(new Event('change',{{bubbles:true}}))}}return o?1:2}})()") == 0:
                await tab.send("Input.insertText", text=text)
            if enter:
                was = (await self.now(tab))[2]
                for kind in ("keyDown", "keyUp"):
                    await tab.send("Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter", windowsVirtualKeyCode=13, **({"text": "\r"} if kind == "keyDown" else {}))
                await tab.settle(8, was)
        title, chars, url = await self.now(tab)
        self.state(url=url, target=tab.target)
        self.told({"session": self.session, "title": title, "url": url, "target": tab.target, "port": tab.port, "reading": action == "read"})
        if no := refused(title, chars, url):
            raise Refused(no)
        if action == "read":
            return story(json.loads(await tab.js(READ)), most)
        return describe(json.loads(await tab.js(LOOK)), target if action == "look" else "", links, limit)

    @staticmethod
    async def now(tab: Tab) -> tuple[str, int, str]:
        _, chars, title, url = json.loads(await tab.js(STATE))
        return title, chars, url

    async def number(self, tab: Tab, target: str, field: bool = False) -> int:
        """The number of what is meant: a number from the last look, or the words on it."""
        target = target.strip()
        known = int(await tab.js("(window.__rt||[]).length") or 0)
        if target.isdigit() and 0 < int(target) <= known:
            return int(target)
        nodes = [n for n in json.loads(await tab.js(LOOK))["nodes"] if n["n"] and (n["kind"] == "field") == field]
        if target.isdigit():
            raise Refused(f"there is no number {target} on this page; look again")
        want = target.lower()
        hit = [n for n in nodes if n["label"].lower() == want] or [n for n in nodes if want and want in n["label"].lower()] or [n for n in nodes if want and all(w in n["label"].lower() for w in want.split())]
        if field and not target:
            hit = nodes
        if not hit or len(hit) > 1 and len({n["href"] or n["label"] for n in hit}) > 1:
            some = "; ".join(f"{n['n']} \"{n['label'][:80]}\"" for n in (hit or nodes)[:8])
            raise Refused(f"{'several things have' if hit else 'nothing here has'} {target!r}: {some or 'the page has none'}")
        return hit[0]["n"]

    async def spot(self, tab: Tab, target: str) -> tuple[float, float, bool]:
        at = await tab.js(WHERE % (await self.number(tab, target) - 1))
        if at == "gone":
            raise Refused("that is not on the page any more; look again")
        x, y, choice = json.loads(at)
        await asyncio.sleep(0.05)
        return x, y, choice

    async def read_all(self, urls: list[str], most: int) -> str:
        """Several pages at the same time."""
        async def one(url: str) -> str:
            tab = await Tab.new()
            try:
                await tab.go(address(url))
                title, chars, at = await self.now(tab)
                self.told({"session": self.session, "title": title, "url": at, "target": tab.target, "port": tab.port, "reading": True})
                if no := refused(title, chars, at):
                    return f"{url}\nNOT READ: {no}"
                got = story(json.loads(await tab.js(READ)), most)
                await asyncio.sleep(0.8)                          # long enough to be seen on the card
                return got
            except (Refused, OSError, websockets.WebSocketException) as why:
                return f"{url}\nNOT READ: {why}"
            finally:
                await tab.close()
        await asyncio.to_thread(start)
        return "\n\n──────────\n\n".join(await asyncio.gather(*(one(u) for u in urls[:12])))

    async def show(self, target: str = "", links: bool = False, most: int = LONGEST) -> str:
        """To the user's own browser."""
        url = address(target) if target else self.state()["url"]
        if not url:
            raise Refused("there is no page yet: say which address")
        if self.own is None:
            raise Refused("realtalk is not open, and only realtalk can read the user's own browser")
        got = await self.own.open(url)
        self.state(place="real", url=url)
        self.told({"session": self.session, "close": True})
        return got

    async def hide(self, target: str = "", links: bool = False, most: int = LONGEST) -> str:
        """Back out of sight, with the page the user's browser is on now."""
        url = address(target) if target else (await self.own.address() if self.own is not None and self.state()["place"] == "real" else "") or self.state()["url"]
        self.state(place="hidden", url=url)
        return await self.run("open", url, links=links) if url else "out of sight again. Say which page to open"

    async def close(self) -> str:
        s = self.state()
        self.told({"session": self.session, "close": True})
        if s["target"] and (port := await asyncio.to_thread(running)):
            with contextlib.suppress(OSError, ValueError):
                await asyncio.to_thread(ask, port, f"/json/close/{s['target']}")
        self.file.unlink(missing_ok=True)
        (home() / f"{self.session}.jpg").unlink(missing_ok=True)
        self.tab = None
        return "closed"


class Own:
    """The user's own browser, read by the names on the screen (computer.py). `front`: the user asked to see it."""

    def __init__(self, computer, execute, front: bool = False, app: str = "Google Chrome"):
        self.c, self.execute, self.front, self.app = computer, execute, front, app

    async def open(self, url: str) -> str:
        await self.execute("open", *([] if self.front else ["-g"]), "-a", self.app, url)
        host = urllib.parse.urlparse(url).netloc.removeprefix("www.")
        got = None
        for _ in range(24):
            await asyncio.sleep(0.35)
            got = await self.look()
            at = self.at(got)
            if at and (host.split(".")[-2:] == urllib.parse.urlparse("https://" + at.split("://")[-1]).netloc.split(".")[-2:]) and len(got["nodes"]) > 25:
                break
            if any("who's using chrome" in n["label"].lower() for n in got["nodes"]):
                break
        return f"In the user's own browser now{'' if self.front else ', not in front'}. " + self.c.describe(got, limit=SHOWN)

    async def look(self) -> dict:
        self.c.app = self.app
        return await self.c.look()

    @staticmethod
    def at(got: dict) -> str:
        return next((n["value"] for n in got["nodes"] if n["field"] and "address" in n["label"].lower()), "")

    async def address(self) -> str:
        at = self.at(await self.look())
        return address(at) if at and "." in at else ""

    async def run(self, action, target, text, enter, way, most) -> str:
        if action == "open" or action == "read" and target and "." in target:
            got = await self.open(address(target))
            if action == "open":
                return got
        if action == "read":
            return await self.read(most)
        if action == "back":
            return await self.c.run({"action": "key", "app": self.app, "keys": "cmd+["})
        return await self.c.run({"action": {"look": "find" if target else "look"}.get(action, action), "app": self.app, "target": target, "text": text, "enter": enter, "replace": True, "way": way, "amount": "page"})

    async def read(self, most: int) -> str:
        """The words of the whole page, also what is further down. Nothing is scrolled, and the mouse is left alone."""
        self.c.app = self.app
        got = await self.c.native.call("look", app=self.app, all=True, timeout=15)
        web = {a["r"] for a in got.get("areas") or [] if a.get("web")}
        out, had = [], set()
        for n in got["nodes"]:
            words = " ".join(n["label"].split())
            if len(words) > 2 and words not in had and not n["field"] and (not web or n.get("a") in web) and ("Text" in n["role"] or "Heading" in n["role"] or len(words) > 40):
                had.add(words)
                out.append(f"\n## {words}" if "Heading" in n["role"] else words)
        return f"{got['window']}\n{self.at(got)}\n\n" + "\n".join(out)[:most]
