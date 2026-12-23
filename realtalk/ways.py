"""What it has learned to do in apps, so the second time takes a second.

Every piece of work inside an app is measured (steps, tries, seconds) in actions.jsonl. When one ends well, the steps that
mattered become a "way": a name, what changes from time to time ({who}, {text}…), and the short list of steps, by the words
on screen. It can be used from that moment. Similar ways are merged into more general ones by a tidy-up; when that
happens is a setting (tidy_every, tidy_idle_min), and it can be asked for at any time.
"""
from __future__ import annotations

import json
import re

from .config import append, now_ms, path, write_private

ACTING = ("click", "double_click", "right_click", "type", "key", "scroll", "menu")
KEYS = ("action", "target", "text", "keys", "path", "way", "times", "replace", "enter", "amount", "until")
NAME = re.compile(r"[a-z][a-z0-9_]{2,40}")
SLOT = re.compile(r"\{([a-z_]+)\}")

LEARN = """You turn one finished piece of work in a Mac app into a way to do it again, fast. Answer with JSON only.
{"name": "open_chat", "about": "opens a person's or group's chat", "app": "WhatsApp", "params": {"who": "Dana"}, "steps": [{"action": "click", "target": "Search"}, {"action": "type", "target": "Search", "text": "{who}"}, {"action": "click", "target": "{who}"}]}
Rules: keep only the steps that were needed, in order, and leave out every detour and failed try. Next time the app can be anywhere, so the first steps are the ones that get to the right place (a tab, a list, a section), also when that was
done early or in an earlier try. Whatever belongs to this one time (a person, words to write, a file) becomes a {param}, in every place it appears, and the name and
"about" are general. Refer to controls by the words on them, never by number. Use only these actions: click, double_click, right_click, type, key, scroll, menu. Text that was sent or searched with return is typed with "enter": true, as one step. Never include a password or a private text as a fixed value.
If one of the known ways already does this, answer {"same_as": "its name"}, and add "steps" and "params" only if this time was shorter. If "tried and failed" names a way, answer {"same_as": that name, "steps": [...], "params": {...}}
with steps that work both for the earlier case and for this one (for example, searching for {who} before clicking it). If the work was only looking around, or did not succeed, answer {}."""

TIDY = """These are ways a voice assistant has learned to do things in Mac apps. Make the list better: merge ways that do the same thing into one general way with {params}, give them clear general names, fix clumsy steps, and drop
ones that can never be useful again. Do not invent steps that are not there. Answer with JSON only: {"ways": [{"name", "about", "app", "params", "steps", "from": ["names of the old ways it replaces"]}]}. Every old way must appear in
some "from", or in "dropped": [names]."""


ENTER = re.compile(r"(\s*(⏎|↵|↩|\\n|\n|[\[{<](enter|return)[\]}>]))+\s*$", re.I)          # at the end of a text it means: and press Enter, in the same action
ADDRESS = re.compile(r"address and search bar|smart search field|search or enter (an? )?(address|website|web address)|^address( bar)?$|שורת (ה)?כתובות|שורת הכתובת", re.I)


def and_enter(text: str, target: str = "", said=None) -> tuple[str, bool]:
    """(what to type, whether Enter comes right after it). An address nobody enters opens nothing, so in an address bar it always does."""
    bare = ENTER.sub("", text)
    return bare, bool(said) or bare != text or said is None and bool(ADDRESS.search(target or ""))


def only_an_address(w: dict) -> bool:
    """It opens a website by hand. That is one call without any of this, and faster: `web show`."""
    return bool(w.get("steps")) and all(ADDRESS.search(str(s.get("target") or "")) or s["action"] == "key" and str(s.get("keys") or s.get("target") or "").lower() in ("return", "enter", "cmd+l", "cmd+t") for s in w["steps"]) \
        and any(s["action"] == "type" for s in w["steps"])


def load() -> dict[str, dict]:
    try:
        return {k: w for k, w in json.loads(path("ways.json").read_text(encoding="utf-8")).items() if not only_an_address(w)}
    except (OSError, ValueError):
        return {}


def save(ways: dict) -> None:
    write_private(path("ways.json"), json.dumps(ways, ensure_ascii=False, indent=1))


def valid(w: dict) -> dict:
    """A way as it may be stored, or ValueError. What a model wrote is checked like anything else from outside."""
    if not isinstance(w, dict) or not NAME.fullmatch(str(w.get("name", ""))) or not str(w.get("app", "")).strip():
        raise ValueError("a way needs a name and an app")
    steps = []
    for s in w.get("steps") or []:
        if not isinstance(s, dict) or s.get("action") not in ACTING:
            raise ValueError(f"{s!r} is not a step")
        if s["action"] != "key" and s["action"] != "menu" and s["action"] != "scroll" and not str(s.get("target") or "").strip():
            raise ValueError("a step needs something to act on")
        if re.fullmatch(r"\d+", str(s.get("target") or "")):
            raise ValueError("numbers change every time")
        s = {k: s[k] for k in KEYS if s.get(k) not in (None, "", False)}
        if s["action"] == "type":
            text, enter = and_enter(str(s.get("text") or ""), str(s.get("target") or ""), s.get("enter"))
            s |= {"text": text, **({"enter": True} if enter else {})}
            if steps and steps[-1]["action"] == "click" and steps[-1].get("target") == s.get("target"):
                steps.pop()                                 # typing puts the cursor there itself
        elif s["action"] == "key" and str(s.get("keys") or s.get("target") or "").lower() in ("return", "enter") and steps and steps[-1]["action"] == "type" and int(s.get("times") or 1) == 1:
            steps[-1]["enter"] = True                       # one action, not two
            continue
        steps.append(s)
    if not 1 <= len(steps) <= 15:
        raise ValueError("a way has one to fifteen steps")
    used = set(SLOT.findall(json.dumps(steps)))
    params = {k: str(v)[:60] for k, v in (w.get("params") or {}).items() if k in used}
    if used - set(params):
        raise ValueError(f"nothing says what {used - set(params)} is")
    if only_an_address({"steps": steps}):
        raise ValueError("opening a website needs no way: it is one call")
    return {"name": w["name"], "about": str(w.get("about") or "")[:160], "app": str(w["app"])[:60], "params": params, "steps": steps}


def same_app(a: str, b: str) -> bool:
    return re.sub(r"\W", "", a.lower()) == re.sub(r"\W", "", b.lower())


def fill(way: dict, params: dict) -> list[dict]:
    missing = [p for p in way["params"] if not str(params.get(p) or "").strip()]
    if missing:
        raise ValueError(f"{way['name']} also needs: {', '.join(missing)}")
    put = lambda v: SLOT.sub(lambda m: str(params[m[1]]), v) if isinstance(v, str) else [put(x) for x in v] if isinstance(v, list) else v
    return [{k: put(v) for k, v in s.items()} for s in way["steps"]]


def known(limit: int = 60) -> str:
    """The list the model is given, most used first."""
    ways = sorted(load().values(), key=lambda w: (-w.get("uses", 0), -w.get("made", 0)))[:limit]
    return "; ".join(f"{w['name']}({', '.join(w['params'])}) in {w['app']}: {w['about']}" for w in ways)


def used(name: str, ok: bool, secs: float) -> None:
    ways = load()
    if name in ways:
        w = ways[name]
        w["uses" if ok else "fails"] = w.get("uses" if ok else "fails", 0) + 1
        w["last"] = now_ms()
        if ok:
            w["best"] = round(min(secs, w.get("best") or secs), 1)
        save(ways)


def parse(text: str) -> dict:
    a, b = text.find("{"), text.rfind("}")
    got = json.loads(text[a: b + 1]) if a >= 0 else {}
    if not isinstance(got, dict):
        raise ValueError("not an object")
    return got


class Learner:
    """Follows the work in apps. `think(instructions, text)` asks the model something outside the conversation."""

    def __init__(self, settings, think):
        self.settings, self.think = settings, think
        self.trail: list[dict] = []

    def step(self, args: dict, label: str, ok: bool, changed: bool, secs: float) -> None:
        self.trail.append({"t": now_ms(), "did": {k: args[k] for k in KEYS if args.get(k)}, "on": label, "app": args.get("app") or "", "ok": ok, "changed": changed, "secs": round(secs, 1)})

    def drop(self) -> None:
        self.trail = []

    async def finish(self, asked: str) -> str:
        """The work is over. Writes down what it took, and learns it. Returns the name of what is new or better, or ''."""
        trail, self.trail = self.trail, []
        acts = [s for s in trail if s["did"].get("action") in ACTING]
        good = [s for s in acts if s["ok"] and s["changed"]]
        if not trail:
            return ""
        took = round((trail[-1]["t"] - trail[0]["t"]) / 1000 + trail[0]["secs"], 1)
        append("actions.jsonl", {"t": now_ms(), "text": asked[:200], "app": trail[-1]["app"], "tried": len(trail), "needed": len(good), "secs": took, "way": next((s["did"].get("way") for s in trail if s["did"].get("way")), "")})
        if not self.settings.learn or len(good) < 2 or not acts[-1]["ok"] or any(s["did"].get("action") == "do" and s["ok"] for s in trail):
            return ""
        ways = load()
        failed = next((s["did"]["way"] for s in trail if s["did"].get("action") == "do" and not s["ok"] and s["did"].get("way") in ways), "")
        story = {**({"tried and failed": failed} if failed else {}), "the user asked": asked[-600:], "app": trail[-1]["app"], "known ways": [{k: w[k] for k in ("name", "about", "app", "steps")} for w in ways.values() if same_app(w["app"], trail[-1]["app"])],
                 "what was done": [{**s["did"], "on": s["on"], "worked": s["ok"] and s["changed"]} for s in trail]}
        got = parse(await self.think(LEARN, json.dumps(story, ensure_ascii=False)))
        if got.get("same_as") in ways:
            old = ways[got["same_as"]]
            if got.get("steps"):
                better = valid({**old, **got, "name": old["name"], "app": old["app"]})
                if len(better["steps"]) < len(old["steps"]) or failed == old["name"]:
                    ways[old["name"]] = {**old, **better, "fails": 0}
                    save(ways)
                    return old["name"]
            return ""
        if not got.get("name"):
            return ""
        way = valid(got)
        while way["name"] in ways and ways[way["name"]]["app"] != way["app"]:
            way["name"] += "_" + re.sub(r"[^a-z0-9]", "", way["app"].lower())[:12]
        ways[way["name"]] = {**ways.get(way["name"], {}), **way, "made": now_ms(), "uses": 0, "first": {"tried": len(trail), "secs": took}}
        for name in sorted(ways, key=lambda n: (ways[n].get("uses", 0), ways[n].get("made", 0)))[: max(0, len(ways) - self.settings.ways_max)]:
            del ways[name]
        save(ways)
        self.settings.count_new_way()
        return way["name"]

    async def tidy(self) -> str:
        """Merge and generalise. The list as it was stays in ways-before-tidy.json."""
        ways = load()
        self.settings.count_new_way(reset=True)
        if len(ways) < 2:
            return "there is nothing to tidy yet"
        got = parse(await self.think(TIDY, json.dumps([{k: w[k] for k in ("name", "about", "app", "params", "steps")} for w in ways.values()], ensure_ascii=False)))
        new, covered = {}, set(got.get("dropped") or [])
        for w in got.get("ways") or []:
            made = valid(w)
            olds = [ways[n] for n in w.get("from") or [] if n in ways]
            covered |= {o["name"] for o in olds}
            new[made["name"]] = {**made, "made": min([o.get("made", 0) for o in olds] or [now_ms()]), "uses": sum(o.get("uses", 0) for o in olds), "best": min([o["best"] for o in olds if o.get("best")], default=None)}
        lost = set(ways) - covered
        if lost or not new:                      # nothing may vanish without being accounted for
            new |= {n: ways[n] for n in lost}
        write_private(path("ways-before-tidy.json"), json.dumps(ways, ensure_ascii=False, indent=1))
        save(new)
        return f"tidied: {len(ways)} ways became {len(new)}"
