"""Using any app the way a person does: read what is on screen, act on it by name, check what happened.

Works on names and numbers from macOS Accessibility, not on pixels, so it does not depend on window size or theme.
Three rules hold for every action: an unclear target is a question, never a guess; typing happens only after the
cursor is confirmed to be in the right field; and every action answers with what changed on screen.
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import re
import time

from . import ways
from .native import NativeError
from .quick import Refused, execute, installed_apps, match_app

# Pressing one of these cannot be taken back, or takes something away. It needs the user to have asked for exactly that.
RISKY = re.compile(r"^(exit|quit|delete|remove|erase|discard|send|post|publish|submit|buy|pay|order|purchase|subscribe|block|report|leave|log ?out|sign ?out|unlink|reset|call|voice call|video call|empty|"
                   r"יציאה|צא|מחק|מחיקה|הסר|שלח|שליחה|פרסם|קנה|קנייה|שלם|תשלום|הזמן|חסום|חסימה|דווח|עזוב|התנתק|התנתקות|אפס|שיחה קולית|שיחת וידאו|התקשר|בטל שליחה)\b", re.I)
SEARCH = re.compile(r"^(search|find|filter|חיפוש|חפש|חפשו|סינון)\b")
ACTIONS = ("look", "find", "click", "double_click", "right_click", "type", "key", "scroll", "menu", "wait")
SHOWN = 90

SPEC = (
    "ONE look or ONE action in an app on the user's Mac, by the names on screen. For anything that takes more than one action and whose way you know (find somebody and write to them, fill a form, do the same for several people) look once with this, and then do all of it in one `script` call: ten times faster. "
    "Where you cannot know what comes next (web pages, reading and choosing, anything new), after a script has stopped, or when the user wants it step by step: use this, one step after another, and decide each step from what the last one showed. "
    "`app` is the app's name (WhatsApp, Safari…); it opens and comes to the front by itself. Actions: "
        "look = everything on screen now, each control with its number. find = only what contains `target`. click, double_click, right_click = `target` is a number from the last look, or the exact words on it. "
    "type = put `text` into the field `target` (replace=true clears it first; without target it uses the field that has the cursor). End the text with ⏎, or pass enter=true, and return is pressed in the same action: always do that for a search, an address, a command, or a message to be sent, never as a second call. key = press `keys`, like return, escape, cmd+f, down. "
    "In a terminal: a new window is cmd+n; type a command with enter=true so that it runs; `cd ~/Creations/Name && claude` is how to start Claude in a project. 'Claude' or 'Codex' said about a terminal means the command, never the app. "
    "scroll = `way` up, down, left or right, inside one part of the window: `target` is that part's name from \"Can scroll\", or its side (left, right, middle), or anything that is in it. Always pass it when the user says where, like a list or a side. "
    "`amount` = little, page or end. With `until`, it keeps scrolling until those words appear. menu = `path` in the menu bar, like [\"File\",\"New Window\"]. wait = until `target` appears. "
    "Every action answers with what changed, so read that before the next step; you rarely need to look again. "
    "To reach one item in a long list (a chat, a person, a file), type its name into the app's search field, then click the result. Before typing a message, check on screen that the right chat is open. "
    "Do not narrate: one short word at the start, silence while you work, and the result at the end. If the user asked for something to be sent and gave the words, type it and press return. "
    "If more than one person, chat or file fits what the user said and nothing they said settles it, ask which one before pressing any of them. "
    "Pressing something that sends, buys, deletes, calls, quits or signs out is refused unless you pass asked=true, and that is only true when the user asked for exactly that. "
    "If the app shows a problem, like a full disk or a login page, do not press your way out of it: tell the user what it says. "
    "If the screen asks for something that is the user's to choose (which profile or account to use, which person or file, a payment, a permission) and they have not told you, ask them in one short question with the names you see, and wait for the answer; then go on from there. Never choose it for them, and never just stop. What only has to be cleared away (a cookie notice, a tip, an advert), close or decline. "
    "If they did not clearly ask for it, stop before anything that sends, buys, deletes or cannot be undone, and ask. If an action is refused, do what the reason says or tell the user what you need from them."
)


MARKS = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")          # invisible direction marks some apps put in every label


def tail_of(text: str, most: int = 300) -> str:
    """A long field, like a terminal or a letter, is about its end: that is where the cursor is."""
    return text if len(text) <= most else "…" + text[-most:]


AMOUNTS = {"little": 0.3, "page": 0.8, "end": 3.0}
SIDES = {"left": "left", "right": "right", "middle": "middle", "center": "middle", "centre": "middle", "top": "top", "bottom": "bottom", "שמאל": "left", "שמאלי": "left", "בשמאל": "left", "ימין": "right", "ימני": "right", "בימין": "right", "אמצע": "middle", "באמצע": "middle"}
LOOSE = {"the", "a", "of", "on", "in", "side", "pane", "panel", "part", "column", "area", "list", "sidebar", "צד", "בצד", "רשימה", "רשימת", "של", "החלק"}


def plain_name(s: str) -> str:
    return " ".join(MARKS.sub("", s).split())


def plain(s: str) -> str:
    return " ".join(MARKS.sub("", s).lower().split())


def line(n: dict) -> str:
    kind = {"StaticText": "", "Heading": "heading ", "TextField": "field ", "TextArea": "field ", "SearchField": "search field ", "ComboBox": "field ", "RadioButton": "option ", "CheckBox": "checkbox ",
            "PopUpButton": "menu ", "Link": "link ", "Cell": "row ", "Row": "row ", "MenuItem": "menu item "}.get(n["role"], "button " if n["press"] else n["role"].lower() + " ")
    label = " ".join(MARKS.sub("", n["label"]).split())
    text = f"{kind}\"{label[:140]}{'…' if len(label) > 140 else ''}\""
    if n["role"] in ("CheckBox", "Switch"):
        text += {"1": " (on)", "0": " (off)"}.get(n["value"], "")
    elif n["role"] != "RadioButton" and n["value"] and plain(n["value"]) != plain(n["label"]):
        text += f" = \"{tail_of(' '.join(MARKS.sub('', n['value']).split()), 200)}\""
    elif n["field"]:
        text += " (empty)"
    marks = [w for w, on in (("cursor is here", n["focused"] and n["field"]), ("selected", n["selected"]), ("greyed out", not n["enabled"])) if on]
    return (f"{n['r']} " if n["press"] or n["field"] else "") + text + (f" ({', '.join(marks)})" if marks else "")


_held: contextvars.ContextVar[bool] = contextvars.ContextVar("hand", default=False)


@contextlib.asynccontextmanager
async def hand():
    """There is one mouse and one keyboard. Whoever has them finishes what it is doing; whoever has them already goes on."""
    if _held.get():
        yield
        return
    Computer.LOCK = Computer.LOCK or asyncio.Lock()
    async with Computer.LOCK:
        mine = _held.set(True)
        try:
            yield
        finally:
            _held.reset(mine)


class Computer:
    LOCK = None

    def guard(self, node: dict, asked: bool) -> None:
        name = MARKS.sub("", node["label"]).strip()
        if len(name) < 40 and RISKY.match(name) and not asked:
            raise Refused(f"\"{name}\" cannot be taken back, so nothing was pressed. If the user asked for exactly this, repeat with asked=true; otherwise ask them")

    def __init__(self, native, learner=None):
        self.native, self.learner = native, learner
        self.app = ""                      # the app the last action was in
        self.seen: dict = {}

    async def run(self, a: dict) -> str:
        """One action, measured, so that what worked can be learned."""
        async with hand():
            return await self._measured(a)

    async def _measured(self, a: dict) -> str:
        began, self.last = time.monotonic(), ""
        out, ok = "", False
        try:
            out = await self._run(a)
            ok = True
            return out + self.reminder(a)
        finally:
            if self.learner is not None:
                self.learner.step({**a, "app": self.app}, self.last, ok, "Nothing on screen changed" not in out, time.monotonic() - began)

    def reminder(self, a: dict) -> str:
        """The first step by hand in an app that has known ways says so, right where the model is looking."""
        if a.get("action") == "do" or self.learner is None:
            return ""
        done = [s for s in self.learner.trail if s["did"].get("action") in ways.ACTING and s["ok"]]
        if a.get("action") in ways.ACTING and len(done) >= 1:              # this is the second one by hand, and there will be more
            return "\nIf more than this one thing is still to be done: do ALL the rest now in one `script` call, not one by one. You have seen the names on the screen; write a def with parameters for what repeats."
        if any(s["did"].get("action") for s in self.learner.trail):
            return ""
        mine = [f"{w['name']}({', '.join(w['params'])}): {w['about']}" for w in ways.load().values() if ways.same_app(w["app"], self.app)]
        return f"\nSTOP and check: for {self.app} you already know " + "; ".join(mine[:12]) + ". If one fits what the user asked, call known_way now instead of going on by hand." if mine else ""

    async def do(self, a: dict) -> str:
        """A known way, all its steps in one go. Each still has to find exactly the right thing; the first that does not ends it."""
        every = ways.load()
        name = str(a.get("way") or "")
        if name not in every:
            raise ValueError(f"there is no way called {name!r}; there is {', '.join(every) or 'none yet'}")
        way, began = every[name], time.monotonic()
        params = a.get("params") if isinstance(a.get("params"), dict) else {}
        steps = ways.fill(way, params)
        await self.enter(way["app"])
        for i, s in enumerate(steps, 1):
            try:
                try:
                    await self.quick_step(s, bool(a.get("asked")), 1.2 if s["action"] == "click" and way["steps"][i - 1].get("target", "").startswith("{") else 4)
                except Refused as why:
                    # what was asked for is not in view: search for it, as a person would, and go on
                    if s["action"] != "click" or not way["steps"][i - 1].get("target", "").startswith("{") or "not on screen" not in str(why) or not await self.search(s["target"]):
                        raise
                    await self.quick_step(s, bool(a.get("asked")), 4)
            except (Refused, NativeError, ValueError) as why:
                ways.used(name, False, 0)
                here = self.describe(await self.look(), limit=40)
                said = way["steps"][i - 1].get("target", "")
                if "several things" in str(why) and said.startswith("{"):           # two people with that name: only the user knows which
                    raise Refused(f"{name} stopped there and nothing was chosen: more than one thing fits {s['target']!r}: {str(why).split('Say the number: ')[-1]}. Ask the user which one they mean and wait for the answer. Do not choose.") from None
                raise Refused(f"{name} got as far as step {i} of {len(steps)} ({s['action']} {s.get('target', '')}): {why}. Carry on by hand from here. {here}") from None
        await asyncio.sleep(0.35)
        secs = time.monotonic() - began
        ways.used(name, True, secs)
        return f"{name} done in {secs:.1f} seconds. Now on screen: " + self.describe(await self.look(), limit=45)

    async def search(self, text: str) -> bool:
        """Put `text` in this app's search box, if it shows one."""
        for _ in range(2):
            got = await self.look()
            boxes = [n for n in got["nodes"] if SEARCH.match(plain(n["label"])) and (n["field"] or n["press"])]
            field = next((n for n in boxes if n["field"]), None)
            if field:
                await self.native.call("type_in", ref=field["r"], text=text, replace=True, timeout=30)
                await asyncio.sleep(0.4)
                return True
            if not boxes:
                return False
            await self.native.call("press", ref=boxes[0]["r"], how="press", timeout=15)          # some apps show the box only once it is pressed
            await asyncio.sleep(0.4)
            now = await self.look()
            typing = [n for n in now["nodes"] if n["field"] and n["focused"]]
            if typing:
                await self.native.call("type_in", ref=typing[0]["r"], text=text, replace=True, timeout=30)
                await asyncio.sleep(0.4)
                return True
        return False

    async def quick_step(self, s: dict, asked: bool, patience: float = 4) -> None:
        action = s["action"]
        if action in ("key", "menu", "scroll"):
            await self._run({**s, "app": self.app}, brief=True)
            return
        until, wait = time.monotonic() + patience, 0.12
        while True:                               # the next thing appears when it appears: look for it, do not sleep
            self.seen = {}
            try:
                node = await self.target(s["target"], fields=action == "type")
                break
            except Refused as why:
                if time.monotonic() > until or "several things" in str(why):
                    raise
                await asyncio.sleep(wait)
        await self._run({**s, "app": self.app, "target": str(node["r"]), "asked": asked}, brief=True)

    async def _run(self, a: dict, brief: bool = False) -> str:
        action = str(a.get("action") or "look")
        if action == "do":
            return await self.do(a)
        changes = self.changes if not brief else self.nothing
        action = {"read": "look", "press": "click", "open": "look"}.get(action, action)
        if action != "do" and action not in ACTIONS:
            raise ValueError(f"computer can: {', '.join(ACTIONS)}")
        await self.enter(str(a.get("app") or ""))
        target = str(a.get("target") or "").strip()
        if action == "look":
            return self.describe(await self.look())
        if action == "find":
            return await self.find(target)
        if action == "wait":
            return await self.wait(target)
        if action == "menu":
            path = a.get("path") or ([target] if target else [])
            got = await self.native.call("menu", app=self.app, path=[str(p) for p in path], timeout=15)
            if not got["done"]:
                return ("that is not in this menu. " if path else "") + "It has: " + ", ".join(got["items"][:60])
            return "chosen. " + await changes()
        before = self.seen or await self.look()
        if action in ("click", "double_click", "right_click"):
            node = await self.target(target)
            name = MARKS.sub("", node["label"]).strip()
            if action != "right_click":
                self.guard(node, bool(a.get("asked")))
            self.last = name
            await self.native.call("press", ref=node["r"], how={"click": "press", "double_click": "double", "right_click": "right"}[action], timeout=15)
            return f"clicked {line(node)}. " + await changes(before)
        if action == "type":
            text, enter = ways.and_enter(str(a.get("text") or ""), "", a.get("enter"))
            if not text and not a.get("replace") and not enter:
                raise ValueError("type what?")
            if len(text) > 4000:
                raise ValueError("that is too long to type")
            node = await self.target(target, fields=True) if target else await self.cursor()
            self.last = MARKS.sub("", node["label"]).strip()
            enter = enter or ways.and_enter("", self.last, a.get("enter"))[1]
            got = await self.native.call("type_in", ref=node["r"], text=text, replace=bool(a.get("replace")) or bool(ways.ADDRESS.search(self.last)), timeout=60)
            if enter:
                await self.native.call("keys", app=self.app, combo="return")
                return "typed it and pressed return. " + await changes(before)
            if not got["verified"]:
                return f"I typed, but the field shows: \"{tail_of(got['value'])}\". Check before going on. " + await changes(before)
            return f"typed, and the field now says \"{tail_of(got['value'])}\". " + await changes(before)
        if action == "key":
            await self.native.call("keys", app=self.app, combo=str(a.get("keys") or target), times=int(a.get("times") or 1))
            return "pressed. " + await changes(before)
        return await self.scroll(target, str(a.get("way") or "down"), str(a.get("amount") or "page"), str(a.get("until") or ""), max(1, min(20, int(a.get("times") or 1))))

    # ── scrolling, in the part that was meant ────────────────────────────────

    @staticmethod
    def side(area: dict, got: dict) -> str:
        """Where it is in the window, in a word."""
        x0, y0, w, h = got.get("frame") or (0, 0, 1, 1)
        if area["w"] < 0.75 * w:
            return "left" if area["x"] < x0 + 0.4 * w else "right" if area["x"] > x0 + 0.6 * w else "middle"
        return "top" if area["h"] < 0.7 * h and area["y"] < y0 + 0.4 * h else "bottom" if area["h"] < 0.7 * h and area["y"] > y0 + 0.6 * h else "all of it"

    def areas(self, got: dict) -> str:
        return ", ".join(f"\"{plain_name(a['label']) or 'no name'}\" ({self.side(a, got)})" for a in got.get("areas") or [])

    def area(self, said: str, got: dict) -> dict:
        """The one part of the window that is meant, by name, by side, or by something in it."""
        every = got.get("areas") or []
        if not said:
            here = next((n["a"] for n in got["nodes"] if n["focused"] and n.get("a")), 0)
            return next((a for a in every if a["r"] == here), None) or max(every, key=lambda a: a["w"] * a["h"])
        inside = {n["a"] for n in got["nodes"] if n.get("a") and str(n["r"]) == said}
        if not inside:
            words = set(re.findall(r"\w+", plain(said))) - LOOSE
            side = next((SIDES[w] for w in words if w in SIDES), "")
            words -= set(SIDES)
            alike = [a for a in every if words and words <= set(re.findall(r"\w+", plain(a["label"])))]
            named = [a for a in alike if not side or self.side(a, got) == side] or alike
            if len(named) == 1:
                return named[0]
            beside = [a for a in every if side and self.side(a, got) == side]
            if beside:
                return max(beside, key=lambda a: a["w"] * a["h"])
            inside = {n["a"] for n in got["nodes"] if n.get("a") and plain(said) in plain(n["label"])}
        hit = [a for a in every if a["r"] in inside]
        if len(hit) == 1:
            return hit[0]
        raise Refused(f"{said!r} is not a part that scrolls. Can scroll: {self.areas(got)}. Repeat with one of these")

    async def scroll(self, target: str, way: str, amount: str, until: str, times: int) -> str:
        if way not in ("up", "down", "left", "right") or amount not in AMOUNTS:
            raise ValueError("scroll goes up, down, left or right, by little, page or end")
        got = await self.look()
        if not got.get("areas"):                       # an app that does not say what scrolls in it: the middle of the window
            before = got
            await self.native.call("scroll", app=self.app, way=way, part=0.5 * times)
            return "scrolled the window. " + await self.changes(before)
        area = self.area(target, got)
        name, limit = f"\"{plain_name(area['label']) or 'that part'}\" ({self.side(area, got)})", 40 if until or amount == "end" else times
        self.last = plain_name(area["label"])
        where = lambda g: {(n["label"], n["x"], n["y"]) for n in g["nodes"] if n.get("a") == area["r"]}
        first, moved, still = got, 0, 0
        for _ in range(limit):
            if until and any(plain(until) in plain(n["label"]) for n in got["nodes"] if n.get("a") == area["r"]):
                break
            was = where(got)
            await self.native.call("scroll", app=self.app, ref=area["r"], way=way, part=AMOUNTS[amount], timeout=8)
            await asyncio.sleep(0.25)
            got = await self.look()
            if where(got) != was:
                moved, still = moved + 1, 0
                continue
            still += 1
            if still > 1 or not (until or amount == "end"):     # once can be a list that was still loading, or bouncing
                break
            await asyncio.sleep(0.4)
        others = [a for a in got["areas"] if a["r"] != area["r"]]
        also = f" Other parts that scroll: {self.areas({**got, 'areas': others})}." if others and not target else ""
        if until:
            found = [n for n in got["nodes"] if plain(until) in plain(n["label"]) and n.get("a") == area["r"]]
            if not found:
                raise Refused(f"{until!r} did not come up in {name}, {'to its end' if moved < limit else 'after a long way'}. Searching may find it")
            return f"scrolled {name}, and there it is: " + self.describe(got, found, 5)
        if not moved:
            return f"Nothing on screen changed: {name} is already at its {'top' if way == 'up' else 'end'}, or does not scroll that way.{also}"
        old = {(n["r"], n["label"]) for n in first["nodes"]}
        new = [n for n in got["nodes"] if n.get("a") == area["r"] and (n["r"], n["label"]) not in old]
        return f"scrolled {name} {way}{' to its ' + ('top' if way == 'up' else 'end') if amount == 'end' and moved < limit else ''}.{also} " + ("Now there: " + self.describe(got, new, 25) if new else "It moved a little; nothing new came into view.")

    async def nothing(self, before=None) -> str:
        return ""

    # ── where we are ─────────────────────────────────────────────────────────

    async def enter(self, said: str) -> None:
        """Make sure the right app is running and in front."""
        running = {r["name"]: r for r in (await self.native.call("apps"))["apps"]}
        if said:
            hit = [n for s, n in match_app(said, running) if s >= 0.7][:1]
            if not hit:
                apps = installed_apps()
                hit = [n for s, n in match_app(said, apps) if s >= 0.7][:1]
                if not hit:
                    raise Refused(f"there is no app called {said!r} here. Open now: {', '.join(running)}")
                await execute("open", apps[hit[0]])
                for _ in range(40):
                    await asyncio.sleep(0.25)
                    now = (await self.native.call("apps"))["apps"]
                    found = next((r["name"] for r in now if os.path.realpath(r["path"]) == os.path.realpath(apps[hit[0]])), None)          # Safari lives behind a link
                    if found:
                        hit = [found]
                        break
                else:
                    raise Refused(f"{hit[0]} did not open")
                await asyncio.sleep(1)
            name = hit[0]
        else:
            name = self.app if self.app in running else next((n for n, r in running.items() if r["front"]), "")
        if not name:
            raise Refused("say which app")
        if name != self.app:
            self.app, self.seen = name, {}
        try:
            await self.native.call("front", app=name, timeout=8)
        except NativeError as why:
            if why.code != "front":
                raise
            await execute("open", "-a", running.get(name, {}).get("path") or name)      # macOS sometimes only lets `open` do it
            await asyncio.sleep(0.6)
            await self.native.call("front", app=name, timeout=8)

    async def look(self) -> dict:
        got = await self.native.call("look", app=self.app, timeout=12)
        if not got["nodes"] and not got["window"]:
            await execute("open", "-a", self.app)              # running, but its window was closed
            await asyncio.sleep(1)
            got = await self.native.call("look", app=self.app, timeout=12)
        self.seen = got
        self.light(got)
        return got

    def light(self, got: dict, secs: float = 1.8) -> None:
        """What is being read can be seen: a light over the page itself, or over the window if it has none."""
        if not got.get("front") or not got.get("frame") or self.learner is None or not self.learner.settings.magic:
            return
        x, y, w, h = got["frame"]
        pages = [a for a in got.get("areas") or [] if a.get("web")] or [a for a in got.get("areas") or [] if a["w"] * a["h"] > 0.45 * w * h]
        page = max(pages, key=lambda a: a["w"] * a["h"], default=None)
        at = {"x": page["x"] - page["w"] // 2, "y": page["y"] - page["h"] // 2, "w": page["w"], "h": page["h"]} if page else {"x": x, "y": y, "w": w, "h": h}

        async def shine():
            with contextlib.suppress(NativeError, OSError):
                await self.native.call("reading", **at, secs=secs)
        self.shining = asyncio.ensure_future(shine())

    def describe(self, got: dict, nodes: list | None = None, limit: int = SHOWN) -> str:
        nodes = got["nodes"] if nodes is None else nodes
        if not nodes:
            return f"{got['app']} shows nothing that can be read by name. Use quick screenshot to see it, and quick click with percentages."
        rows = [line(n) for n in nodes[:limit]]
        more = len(nodes) - limit
        scrolls = f"\nCan scroll: {self.areas(got)}" if nodes is got["nodes"] and got.get("areas") else ""
        return f"{got['app']}, window \"{MARKS.sub('', got['window'])}\":\n" + "\n".join(rows) + scrolls + (f"\n(and {more} more; use find)" if more > 0 else "")

    async def changes(self, before: dict | None = None) -> str:
        """Waits for the screen to settle, then says what is new."""
        before = before or self.seen
        old = {(n["r"], n["label"], n["value"], n["focused"], n["selected"]) for n in before.get("nodes", [])}
        last, now, until = None, before, time.monotonic() + 2.5
        while time.monotonic() < until:
            await asyncio.sleep(0.3)
            try:
                now = await self.look()
            except NativeError as why:
                if why.code == "missing":
                    return f"{self.app} is closed now."
                raise
            state = [(n["r"], n["label"], n["value"], n["focused"], n["selected"]) for n in now["nodes"]]
            if state == last and (set(state) != old or time.monotonic() > until - 1.3):
                break
            last = state
        new = [n for n in now["nodes"] if (n["r"], n["label"], n["value"], n["focused"], n["selected"]) not in old]
        if not new and now["window"] == before.get("window") and len(now["nodes"]) == len(before.get("nodes", [])):
            return "Nothing on screen changed."
        if not new:
            return f"Some things went away. Window: \"{now['window']}\"."
        return "New on screen: " + self.describe(now, new, 60)

    # ── what is meant ────────────────────────────────────────────────────────

    async def target(self, said: str, fields: bool = False) -> dict:
        """A number, or words → exactly one control. Anything less certain is refused, with the choices."""
        if not said:
            raise ValueError("say what to act on: a number from the last look, or the words on it")
        got = self.seen or await self.look()
        for attempt in range(2):
            usable = [n for n in got["nodes"] if n["field"] or (n["press"] and not fields)]
            if m := re.match(r"\d+$", said):
                hit = [n for n in usable if n["r"] == int(m[0])] or ([n for n in got["nodes"] if n["r"] == int(m[0])] if not fields else [])
                if hit:
                    return hit[0]
                any_ = [n for n in got["nodes"] if n["r"] == int(m[0])]
                if any_ and fields:
                    raise Refused(f"{line(any_[0])} is not something to type in. Fields here: {self.choices([n for n in got['nodes'] if n['field']])}")
            else:
                want = plain(said).strip("\"'")
                words = lambda n: plain(n["label"])
                for test in (lambda n: words(n) == want, lambda n: words(n).split(",")[0].strip() == want, lambda n: words(n).startswith(want), lambda n: want in words(n), lambda n: want in plain(n["value"]) and (fields or not n["field"])):          # not the words just typed into a search box
                    hit = [n for n in usable if test(n)]
                    if len(hit) > 1:
                        inner = [n for n in hit if n["label"] == hit[0]["label"] and abs(n["x"] - hit[0]["x"]) < 60 and abs(n["y"] - hit[0]["y"]) < 40]
                        if len(inner) == len(hit):         # one thing, described twice
                            return hit[-1]
                        raise Refused(f"{said!r} could be several things. Say the number: {self.choices(hit)}")
                    if hit:
                        return hit[0]
                # words that are not a control by themselves can still be clicked, the way a person would, if there is only one
                bare = [n for n in got["nodes"] if words(n) == want] if not fields else []
                if len(bare) == 1:
                    return bare[0]
            if attempt == 0:
                got = await self.look()
        raise Refused(f"{said!r} is not on screen in {self.app}. Fields: {self.choices([n for n in got['nodes'] if n['field']]) or 'none'}. Look, scroll or search for it")

    @staticmethod
    def choices(nodes) -> str:
        return "; ".join(line(n) for n in nodes[:8])

    async def cursor(self) -> dict:
        got = await self.look()
        here = [n for n in got["nodes"] if n["field"] and n["focused"]]
        fields = [n for n in got["nodes"] if n["field"]]
        if here or len(fields) == 1:
            return (here or fields)[0]
        raise Refused(f"the cursor is not in a field. Say which one: {self.choices(fields) or 'there is none on screen'}")

    async def find(self, said: str) -> str:
        want = plain(said)
        got = await self.look()
        hit = [n for n in got["nodes"] if want and (want in plain(n["label"]) or want in plain(n["value"]))]
        return self.describe(got, hit, 30) if hit else f"{said!r} is not on screen in {self.app}. It may need scrolling or searching. Fields: {self.choices([n for n in got['nodes'] if n['field']]) or 'none'}"

    async def wait(self, said: str) -> str:
        until = time.monotonic() + 12
        while time.monotonic() < until:
            got = await self.look()
            if any(plain(said) in plain(n["label"] + " " + n["value"]) for n in got["nodes"]):
                return await self.find(said)
            await asyncio.sleep(0.5)
        raise Refused(f"{said!r} did not appear within 12 seconds")
