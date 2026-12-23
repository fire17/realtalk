"""Many actions in one go. A script is Python that knows only our own words, so any agent can read it and write it.

    def message(who, text):
        "Opens a person's chat and puts the words in the field, without sending."
        open_app("WhatsApp")
        click("Search", "חיפוש")
        type(who, into="Search")
        click(who)
        type(text, into="Compose message")
        expect(text)

    message("Dana", "on my way")

It is never run by Python itself: it is read (ast) and carried out here, word by word. There is no import, no file, no
shell and no attribute, so it can do what realtalk can do and nothing else. Every step checks that it hits exactly one
thing. A function that worked is kept (macros.py in ~/.realtalk) and is a word of the language from then on; `expect`
is how it checks itself. docs/SCRIPT.md is the whole language.
"""
from __future__ import annotations

import ast
import asyncio
import functools
import json
import re
import time

from . import ways
from .config import append, now_ms, path, write_private
from .native import NativeError
from .quick import Refused

STEPS, LOOPS = 400, 300
TEXT = {"lower", "upper", "strip", "split", "replace", "startswith", "endswith", "join", "title", "count", "find"}
LISTS = {"append", "extend", "insert", "pop", "remove", "index", "count", "get", "keys", "values", "items"}       # of lists and of {}
PLAIN = {"len": len, "str": str, "int": int, "float": float, "range": range, "min": min, "max": max, "sorted": sorted, "list": list, "round": round, "abs": abs, "sum": sum, "any": any, "all": all, "enumerate": enumerate, "zip": zip, "reversed": lambda x: list(x)[::-1]}


class Stopped(Exception):
    """The script ended early. Says where, why, and what had been done."""


class _Return(Exception):
    def __init__(self, value):
        self.value = value


class _Break(Exception):
    pass


class _Next(Exception):
    pass


# ── the words ────────────────────────────────────────────────────────────────

class Words:
    """What a script can say. Every method with a docstring is a word; its signature is how it is used."""

    def __init__(self, computer, quick=None, agent=None, tell=lambda text: None):
        self._c, self._quick, self._agent, self._tell = computer, quick, agent, tell
        self._told: list[str] = []
        self._typed, self._moved_on = None, False              # the field that was written in last, and whether something else was clicked since

    @classmethod
    def all(cls) -> dict:
        return {k: v for k, v in vars(cls).items() if not k.startswith("_") and callable(v) and v.__doc__}

    async def _do(self, action: str, **a) -> str:
        return await self._c.run({"action": action, "app": self._c.app, **{k: v for k, v in a.items() if v not in (None, "", False, [])}})

    async def _one(self, names: tuple, fields=False, secs: float = 4.0) -> dict:
        """The first of these names that is on screen, waiting for it a little."""
        until, last = time.monotonic() + secs, None
        while True:
            self._c.seen = {}
            for name in names:
                try:
                    return await self._c.target(str(name), fields=fields)
                except Refused as why:
                    if "several things" in str(why):
                        raise
                    last = why
            if time.monotonic() > until:
                raise last or Refused("say what to act on")
            await asyncio.sleep(0.12)

    async def _enter(self) -> None:
        if not self._c.app:
            raise Refused("say which app first: open_app(\"WhatsApp\")")
        await self._c.enter(self._c.app)

    async def open_app(self, name):
        """opens it, or brings it to the front; everything after this happens in it"""
        await self._c.enter(str(name))
        return self._c.app

    async def click(self, target, *or_these, pick=None, times=1, button="left", held=None, asked=False):
        """clicks the one thing with these words; more names = the first that is there. pick = then choose this in the menu that opens. button right, middle; times 2, 3; held "cmd", "shift". asked=True only if the user asked for exactly this sending, deleting or paying"""
        await self._enter()
        node = await self._one((target, *or_these))
        self._moved_on = not node["field"]
        if button == "middle" or held or int(times) == 3:
            self._c.guard(node, asked)
            await self._c.native.call("point", ref=node["r"], how="middle" if button == "middle" else "triple" if int(times) == 3 else "click", **({"with": str(held).split("+")} if held else {}))
        else:
            await self._do("right_click" if button == "right" else "double_click" if int(times) == 2 else "click", target=str(node["r"]), asked=asked)
        if pick:
            await self.click(pick, asked=asked)

    async def right_click(self, target, pick=None, asked=False):
        """opens its menu, and chooses `pick` in it"""
        await self.click(target, button="right", pick=pick, asked=asked)

    async def type(self, text, into=None, replace=False, enter=False):
        """writes text into a field, or where the cursor is. enter=True, or a ⏎ at the end of the text, presses return after it"""
        await self._enter()
        node = await self._one((into,), fields=True) if into is not None else await self._c.cursor()
        name = " ".join(node["label"].split()) or "a field without a name"
        if into is None and self._moved_on and node["r"] == self._typed:          # a chat was clicked, and the cursor stayed in the search: the words would go there
            others = [n for n in self._c.seen.get("nodes", []) if n["field"] and n["r"] != node["r"]]
            raise Refused(f"the cursor is still in \"{name}\", where you already wrote, so nothing was typed. Say where it belongs: type(text, into=...). Other fields: {self._c.choices(others) or 'none on screen'}")
        out = await self._do("type", text=str(text), target=str(node["r"]), replace=replace, **({"enter": True} if enter else {}))
        if out.startswith("I typed, but"):
            raise Refused(out[:400])
        self._typed, self._moved_on = node["r"], False
        return f"in {name}"

    async def press(self, keys, times=1):
        """a key or keys together: "return", "escape", "cmd+f", "down\""""
        await self._do("key", keys=str(keys), times=int(times))

    async def scroll(self, where=None, way="down", amount="page", until=None):
        """scrolls one part of the window: its name, its side, or something in it. amount little, page, end. until = words to look for"""
        return await self._do("scroll", target=where, way=way, amount=amount, until=until)

    async def hover(self, target):
        """rests the mouse on it"""
        await self._enter()
        await self._c.native.call("point", ref=(await self._one((target,)))["r"], how="hover")
        await asyncio.sleep(0.5)

    async def drag(self, what, to=None, right=0, down=0):
        """drags one thing onto another, or by so many points"""
        await self._enter()
        a = await self._one((what,))
        b = {"to": (await self._one((to,)))["r"]} if to is not None else {"dx": right, "dy": down}
        await self._c.native.call("drag", ref=a["r"], timeout=10, **b)
        await asyncio.sleep(0.4)

    async def select(self, text=None, inside=None):
        """marks words in a field, or all of it; typing then replaces them, press("cmd+c") copies them"""
        await self._enter()
        node = await self._one((inside,), fields=True) if inside is not None else await self._c.cursor()
        return (await self._c.native.call("select", ref=node["r"], **({"text": str(text)} if text else {})))["selected"]

    async def focus(self, target):
        """puts the cursor in a field"""
        await self._enter()
        node = await self._one((target,), fields=True)
        self._typed, self._moved_on = None, False
        await self._c.native.call("select", ref=node["r"])
        await self.press("right")

    async def choose(self, option, menu):
        """opens a pop-up menu and picks an option"""
        await self.click(menu)
        await self.click(option)

    async def set(self, target, value):
        """a checkbox or switch on or off (True, False), a slider to a number"""
        await self._enter()
        node = await self._one((target,))
        if isinstance(value, bool):
            if node["role"] not in ("CheckBox", "Switch", "RadioButton"):
                raise Refused(f"{target} is not a switch")
            if (node["value"] == "1" or node["selected"]) != value:
                await self._do("click", target=str(node["r"]))
        else:
            await self._c.native.call("set", ref=node["r"], value=float(value))

    async def menu(self, *path):
        """the menu bar: menu("File", "New Window")"""
        out = await self._do("menu", path=[str(p) for p in path])
        if not out.startswith("chosen"):
            raise Refused(out[:300])

    async def window(self, how="list", title=None):
        """list, focus, left, right, full, fullscreen, minimize or close a window of this app"""
        await self._enter()
        got = await self._c.native.call("window", app=self._c.app, how=how, **({"title": title} if title else {}))
        return got.get("windows", got.get("window"))

    async def see(self, text):
        """True if these words are on the screen now"""
        await self._enter()
        want = ways_plain(text)
        got = await self._c.look()
        return want in ways_plain(got["window"]) or want in ways_plain(got["app"]) or any(want in ways_plain(n["label"]) or want in ways_plain(n["value"]) for n in got["nodes"])

    async def look(self, kind=""):
        """a list of everything in the window, in order, each with its kind: button "Updates", field "Search" = "Dana". kind = only these: button, field, link, checkbox, heading"""
        await self._enter()
        from .computer import line
        rows = [re.sub(r"^\d+ ", "", line(n)) for n in (await self._c.look())["nodes"]]
        return [r for r in rows if r.startswith(str(kind).strip().lower().rstrip("s"))] if kind else rows

    async def find(self, text=""):
        """a list of everything on screen that contains these words"""
        await self._enter()
        want = ways_plain(text)
        return [" ".join(n["label"].split()) for n in (await self._c.look())["nodes"] if want in ways_plain(n["label"]) or want in ways_plain(n["value"])]

    async def read(self, target=None):
        """all the text of one thing; without a target, all of the window's main part"""
        await self._enter()
        if target is None:
            got = await self._c.look()
            areas = got.get("areas") or []
            if not areas:
                return "\n".join(n["label"] or n["value"] for n in got["nodes"])
            ref = max(areas, key=lambda a: a["w"] * a["h"])["r"]
        else:
            ref = (await self._one((target,)))["r"]
        return (await self._c.native.call("read", ref=ref, timeout=15))["text"]

    async def selected(self):
        """the text that is marked right now"""
        return (await self._c.native.call("selection"))["selected"]

    async def expect(self, text, secs=6):
        """checks that these words come up; if not, the script stops here and says so"""
        if any(ways_plain(text) in ways_plain(t) for t in self._told) and not await self.see(text):
            raise Refused(f"{str(text)!r} is what you told the user, in realtalk. It is not in the app, so expect() cannot find it there. Leave that check out; to give a result, end the script with the value itself")
        until = time.monotonic() + float(secs)
        while not await self.see(text):
            if time.monotonic() > until:
                raise Refused(f"expected {str(text)!r} on the screen, and it did not come")
            await asyncio.sleep(0.25)

    async def wait(self, for_, secs=20):
        """waits so many seconds, or until these words come up (as long as secs, up to an hour in the background)"""
        if isinstance(for_, (int, float)):
            await asyncio.sleep(max(0, float(for_)))
        else:
            await self.expect(for_, secs)

    async def wait_gone(self, text, secs=60):
        """waits until these words are no longer on the screen"""
        until = time.monotonic() + float(secs)
        while await self.see(text):
            if time.monotonic() > until:
                raise Refused(f"{str(text)!r} is still there after {secs} seconds")
            await asyncio.sleep(0.4)

    async def quick(self, action, *args):
        """any quick action: quick("emoji", "💜"), quick("volume", 30), quick("open_url", "…")"""
        got = await self._quick.run(str(action), [str(a) for a in args])
        if not got["ok"]:
            raise Refused(got["text"])
        return got["text"]

    async def ask_agent(self, who, task):
        """gives an agent work; its answer comes back by itself, later"""
        return await self._agent(str(who), str(task))

    async def tell(self, text):
        """a short line for the user in realtalk while the script goes on. It is not in the app, and it is not the result: the result is the last line of the script"""
        self._told.append(str(text))
        self._tell(str(text)[:300])


def _with_the_hand(word):
    """One word at a time has the mouse, so two scripts can run side by side. Waiting leaves it to others."""
    @functools.wraps(word)
    async def go(self, *a, **k):
        from .computer import hand
        async with hand():
            return await word(self, *a, **k)
    return go


for _name, _word in Words.all().items():
    if _name not in ("expect", "wait", "wait_gone", "quick", "ask_agent", "tell"):
        setattr(Words, _name, _with_the_hand(_word))


def ways_plain(s) -> str:
    from .computer import plain
    return plain(str(s))


# ── reading a script ─────────────────────────────────────────────────────────

NODES = (ast.Module, ast.Expr, ast.Call, ast.Constant, ast.Name, ast.Load, ast.Store, ast.Assign, ast.AugAssign, ast.If, ast.For, ast.While, ast.Break, ast.Continue, ast.Pass, ast.Return, ast.FunctionDef, ast.arguments,
         ast.arg, ast.keyword, ast.Compare, ast.BoolOp, ast.UnaryOp, ast.BinOp, ast.And, ast.Or, ast.Not, ast.USub, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.FloorDiv, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt,
         ast.GtE, ast.In, ast.NotIn, ast.Is, ast.IsNot, ast.JoinedStr, ast.FormattedValue, ast.List, ast.Tuple, ast.Dict, ast.Subscript, ast.Slice, ast.IfExp, ast.Attribute, ast.ListComp, ast.comprehension, ast.Try, ast.ExceptHandler, ast.Raise, ast.Assert)


def parse(code: str) -> ast.Module:
    """The script as a tree, or a ValueError that says what is not part of the language."""
    if len(code) > 12000:
        raise ValueError("that is too long for one script")
    try:
        tree = ast.parse(code)
    except SyntaxError as why:
        raise ValueError(f"line {why.lineno}: {why.msg}") from None
    inside = {id(n) for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) for n in ast.walk(f)}
    for n in ast.walk(tree):
        at = getattr(n, "lineno", "?")
        if not isinstance(n, NODES):
            raise ValueError(f"line {at}: {type(n).__name__} is not part of this language")
        if isinstance(n, ast.FunctionDef) and (n.name in Words.all() or n.name in PLAIN or n.decorator_list):
            raise ValueError(f"line {at}: {n.name} is already a word here")
        if isinstance(n, ast.Return) and id(n) not in inside:
            raise ValueError(f"line {at}: return belongs in a function; the last line of a script is its result")
        if isinstance(n, ast.Attribute) and (n.attr not in TEXT | LISTS or not isinstance(n.ctx, ast.Load)):
            raise ValueError(f"line {at}: .{n.attr} is not part of this language")
        if isinstance(n, ast.Name) and n.id.startswith("_"):
            raise ValueError(f"line {at}: names cannot start with _")
    if tree.body and all(isinstance(n, (ast.FunctionDef, ast.Pass)) or isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) for n in tree.body):
        name = next((n.name for n in tree.body if isinstance(n, ast.FunctionDef)), "")
        raise ValueError(f"nothing was done: this script only says what {name or 'something'} is, and never calls it. Put the call at the end of the same script" if name else "nothing was done: there is no action in this script")
    return tree


class Script:
    """One run. `lines` is what happened, for whoever asked."""

    def __init__(self, code: str, words: Words, secs: float = 120):
        self.code, self.tree, self.words = code, parse(code), words
        self.until, self.steps, self.lines = time.monotonic() + secs, 0, []
        self.source = code.splitlines()
        self.functions = {**macros(), **{f.name: f for f in self.tree.body if isinstance(f, ast.FunctionDef)}}
        self.at = 0

    async def run(self) -> object:
        value = None
        try:
            for stmt in self.tree.body:
                if isinstance(stmt, ast.FunctionDef):
                    continue
                self.at = stmt.lineno
                value = await self.eval(stmt.value, {}) if isinstance(stmt, ast.Expr) else await self.stmt(stmt, self.top)
            return value
        except (_Break, _Next):
            raise Stopped("break and continue belong in a loop") from None
        except (Refused, NativeError, ValueError, TypeError, KeyError, IndexError, ZeroDivisionError, AttributeError) as why:
            line = self.source[self.at - 1].strip() if 0 < self.at <= len(self.source) else ""
            raise Stopped(f"stopped at line {self.at}{f' ({line[:120]})' if line else ''}: {why}") from why

    @property
    def top(self) -> dict:
        return self.__dict__.setdefault("vars", {})

    async def stmt(self, s, v: dict):
        self.at = s.lineno if not getattr(s, "macro", None) else self.at
        if isinstance(s, ast.Expr):
            return await self.eval(s.value, v)
        if isinstance(s, ast.Assign):
            value = await self.eval(s.value, v)
            for t in s.targets:
                self.put(t, value, v)
        elif isinstance(s, ast.AugAssign):
            v[s.target.id] = OPS[type(s.op)](await self.eval(s.target, v), await self.eval(s.value, v))
        elif isinstance(s, ast.If):
            await self.block(s.body if await self.eval(s.test, v) else s.orelse, v)
        elif isinstance(s, (ast.For, ast.While)):
            items = iter(list(await self.eval(s.iter, v))[:LOOPS]) if isinstance(s, ast.For) else None
            for _ in range(LOOPS):
                if items is None:
                    if not await self.eval(s.test, v):
                        break
                else:
                    try:
                        self.put(s.target, next(items), v)
                    except StopIteration:
                        break
                try:
                    await self.block(s.body, v)
                except _Break:
                    break
                except _Next:
                    continue
                await asyncio.sleep(0)
        elif isinstance(s, ast.Try):
            try:
                await self.block(s.body, v)
            except (Refused, NativeError, ValueError, KeyError, IndexError) as why:
                if s.handlers and s.handlers[0].name:
                    v[s.handlers[0].name] = str(why)
                await self.block(s.handlers[0].body if s.handlers else [], v)
            finally:
                await self.block(s.finalbody, v)
        elif isinstance(s, ast.FunctionDef):               # one inside another sees what is around it
            v[s.name] = s
        elif isinstance(s, ast.Raise):
            what = s.exc.args[0] if isinstance(s.exc, ast.Call) and s.exc.args else None
            raise Refused(str(await self.eval(what, v)) if what is not None else "the script gave up here")
        elif isinstance(s, ast.Assert):
            if not await self.eval(s.test, v):
                raise Refused(str(await self.eval(s.msg, v)) if s.msg else f"this is not so: {ast.unparse(s.test)}")
        elif isinstance(s, ast.Return):
            raise _Return(await self.eval(s.value, v) if s.value else None)
        elif isinstance(s, ast.Break):
            raise _Break
        elif isinstance(s, ast.Continue):
            raise _Next
        return None

    async def block(self, body, v) -> None:
        for s in body:
            await self.stmt(s, v)

    @staticmethod
    def put(t, value, v) -> None:
        if isinstance(t, ast.Name):
            v[t.id] = value
        elif isinstance(t, (ast.Tuple, ast.List)):
            for a, b in zip(t.elts, value, strict=True):
                Script.put(a, b, v)
        else:
            raise ValueError("this can only be given to a name")

    async def eval(self, n, v: dict):
        kind = type(n)
        if kind is ast.Constant:
            return n.value
        if kind is ast.Name:
            for where in (v, self.top):
                if n.id in where:
                    return where[n.id]
            raise ValueError(f"nothing is called {n.id}")
        if kind is ast.Call:
            return await self.call(n, v)
        if kind is ast.JoinedStr:
            return "".join([str(await self.eval(x.value if isinstance(x, ast.FormattedValue) else x, v)) for x in n.values])
        if kind in (ast.List, ast.Tuple):
            return [await self.eval(x, v) for x in n.elts]
        if kind is ast.Dict:
            return {await self.eval(k, v): await self.eval(x, v) for k, x in zip(n.keys, n.values)}
        if kind is ast.BoolOp:
            got = None
            for x in n.values:
                got = await self.eval(x, v)
                if bool(got) == isinstance(n.op, ast.Or):
                    break
            return got
        if kind is ast.UnaryOp:
            x = await self.eval(n.operand, v)
            return not x if isinstance(n.op, ast.Not) else -x
        if kind is ast.BinOp:
            a, b = await self.eval(n.left, v), await self.eval(n.right, v)
            if isinstance(n.op, ast.Mult) and (isinstance(a, (str, list)) or isinstance(b, (str, list))) and len(a if isinstance(a, (str, list)) else b) * (b if isinstance(b, int) else a) > 10000:
                raise ValueError("that is too long")
            return OPS[type(n.op)](a, b)
        if kind is ast.Compare:
            a = await self.eval(n.left, v)
            for op, x in zip(n.ops, n.comparators):
                b = await self.eval(x, v)
                if not OPS[type(op)](a, b):
                    return False
                a = b
            return True
        if kind is ast.IfExp:
            return await self.eval(n.body if await self.eval(n.test, v) else n.orelse, v)
        if kind is ast.Subscript:
            x = await self.eval(n.value, v)
            if isinstance(n.slice, ast.Slice):
                a, b, c = [await self.eval(p, v) if p else None for p in (n.slice.lower, n.slice.upper, n.slice.step)]
                return x[a:b:c]
            return x[await self.eval(n.slice, v)]
        if kind is ast.ListComp and len(n.generators) == 1:
            g, out, mine = n.generators[0], [], dict(v)
            for item in list(await self.eval(g.iter, v))[:LOOPS]:
                self.put(g.target, item, mine)
                if all([await self.eval(t, mine) for t in g.ifs]):
                    out.append(await self.eval(n.elt, mine))
            return out
        raise ValueError(f"{kind.__name__} is not part of this language")

    async def call(self, n: ast.Call, v: dict):
        args = [await self.eval(a, v) for a in n.args]
        more = {k.arg: await self.eval(k.value, v) for k in n.keywords if k.arg}
        if isinstance(n.func, ast.Attribute):
            on = await self.eval(n.func.value, v)
            if n.func.attr not in (TEXT if isinstance(on, str) else LISTS if isinstance(on, (list, dict)) else ()) or not hasattr(on, n.func.attr):
                raise ValueError(f".{n.func.attr} does not go with {type(on).__name__}")
            out = getattr(on, n.func.attr)(*args, **more)
            return list(out) if n.func.attr in ("keys", "values", "items") else out
        name = n.func.id if isinstance(n.func, ast.Name) else ""
        here = v.get(name)
        if isinstance(here, ast.FunctionDef):
            return await self.macro(here, args, more, v)
        if name in self.functions:
            return await self.macro(self.functions[name], args, more)
        if name == "print":
            self.lines.append(" ".join(str(a) for a in args)[:300])
            return None
        if name in PLAIN:
            return PLAIN[name](*args, **more)
        if name not in Words.all():
            known = ways.load()
            if name in known:                       # a way learned by watching is a word too
                return await self.words._c.do({"way": name, "params": {**dict(zip(known[name]["params"], args)), **more}, "asked": more.pop("asked", False)})
            raise ValueError(f"there is no {name}(). The words are: {', '.join([*Words.all(), *self.functions])}")
        self.steps += 1
        if self.steps > STEPS or time.monotonic() > self.until:
            raise ValueError("this takes too long. Run it in the background, or in smaller parts")
        said = f"{name}({', '.join([repr(a)[:60] for a in args] + [f'{k}={x!r}'[:60] for k, x in more.items()])})"
        try:
            got = await getattr(self.words, name)(*args, **more)
        except TypeError as why:
            raise ValueError(f"{name}: {str(why).split('.')[-1]}. It is: {signature(name)}") from None
        self.lines.append(said + (f" → {str(got)[:200]!r}" if got not in (None, "") else ""))
        return got

    async def macro(self, f: ast.FunctionDef, args: list, more: dict, around: dict | None = None):
        names, given = [a.arg for a in f.args.args], dict(more)
        if len(args) > len(names) or set(more) - set(names):
            raise ValueError(f"{f.name} takes: {', '.join(names)}")
        mine = dict(zip(names, args)) | given
        for a, d in zip(names[len(names) - len(f.args.defaults):], f.args.defaults):
            if a not in mine:
                mine[a] = await self.eval(d, {})
        missing = [a for a in names if a not in mine]
        if missing:
            raise ValueError(f"{f.name} also needs: {', '.join(missing)}")
        here = self.at
        depth = self.__dict__["depth"] = self.__dict__.get("depth", 0) + 1
        if depth > 12:
            raise ValueError("functions call each other without end")
        try:
            await self.block(f.body, {**(around or {}), **mine})
        except _Return as r:
            return r.value
        except (Refused, NativeError) as why:
            self.at = here
            raise Refused(f"in {f.name}: {why}") from why
        finally:
            self.__dict__["depth"] -= 1
            self.at = here
        return None


OPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b, ast.Mod: lambda a, b: a % b if not isinstance(a, str) else str(a), ast.FloorDiv: lambda a, b: a // b,
       ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b, ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b,
       ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b, ast.Is: lambda a, b: a is b, ast.IsNot: lambda a, b: a is not b}


# ── what it has learned: functions, in a file anybody can read ───────────────

def macros() -> dict[str, ast.FunctionDef]:
    """Every kept function. One that failed three times in a row is not offered until it is written anew."""
    try:
        tree = parse_file(path("macros.py").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    marks = stats()
    return {n: f for n, f in tree.items() if marks.get(n, {}).get("fails", 0) < 3}


def parse_file(text: str) -> dict[str, ast.FunctionDef]:
    return {f.name: f for f in ast.parse(text).body if isinstance(f, ast.FunctionDef)}


def stats() -> dict:
    try:
        return json.loads(path("macros.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def keep(script: Script, ok: bool, secs: float) -> list[str]:
    """After a run: count what was used, and keep the functions that were new and worked. The one before is not lost."""
    marks, new = stats(), []
    try:
        text = path("macros.py").read_text(encoding="utf-8")
    except OSError:
        text = "# What realtalk has learned to do. The language: docs/SCRIPT.md in the realtalk folder.\n"
    old = parse_file(text)
    called = {n.func.id for n in ast.walk(script.tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    mine = {f.name: f for f in script.tree.body if isinstance(f, ast.FunctionDef)}
    for name in called & (set(old) | set(mine)):
        m = marks.setdefault(name, {"uses": 0, "fails": 0})
        if ok:
            m.update(uses=m["uses"] + 1, fails=0, last=now_ms(), best=round(min(secs, m.get("best") or secs), 1))
        elif name not in mine:
            m["fails"] += 1
    if ok:
        for name, f in mine.items():
            if name in called:
                if name in old and ast.dump(old[name]) != ast.dump(f):
                    append("macros-before.jsonl", {"t": now_ms(), "name": name, "code": ast.unparse(old[name])})
                if name not in old or ast.dump(old[name]) != ast.dump(f):
                    new.append(name)
                old[name] = f
        if new:
            write_private(path("macros.py"), text.split("\n\n")[0].rstrip("\n") + "\n" + "".join(f"\n\n{ast.unparse(f)}\n" for f in old.values()))
    if marks:
        write_private(path("macros.json"), json.dumps(marks, ensure_ascii=False, indent=1))
    return new


def signature(name: str) -> str:
    import inspect
    f = Words.all()[name]
    return name + "(" + ", ".join(str(p) for p in list(inspect.signature(f).parameters.values())[1:]) + ")"


def language() -> str:
    """Every word, with how it is used. Made from the words themselves, so it is never out of date."""
    return "\n".join(f"{signature(n)}  {f.__doc__}" for n, f in Words.all().items())


def known() -> str:
    marks = stats()
    return "; ".join(f"{n}({', '.join(a.arg for a in f.args.args)}){': ' + d if (d := ast.get_docstring(f)) else ''}" for n, f in sorted(macros().items(), key=lambda x: -marks.get(x[0], {}).get("uses", 0))[:40])
