"""What the model may call. `SPECS` is what it is told; `Tools.run` is what happens.

Tools that lean on another program of yours (Account Tracker, Project Atlas, wa-mind) are offered only when that
program is installed. realtalk itself needs none of them.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
import time
import urllib.request
from pathlib import Path

from . import asks, changes, computer, events, health, helper, script, trace, ways, web
from .jobs import Jobs
from .config import append, now_ms, path, rows
from .native import NativeError
from .quick import ACTIONS, Quick, Refused, execute

TRACKER = Path(os.environ.get("REALTALK_TRACKER") or Path.home() / "Creations/AccountTracker/accounttracker")
ATLAS = os.environ.get("REALTALK_ATLAS") or "http://127.0.0.1:8767"
ATLAS_PY = Path.home() / "Creations/ProjectAtlas/atlas.py"


def _fn(name, description, properties=None, required=()):
    return {"type": "function", "name": name, "description": description,
            "parameters": {"type": "object", "properties": properties or {}, "required": list(required)}}


def _s(description, **more):
    return {"type": "string", "description": description, **more}


OF_THE_WEB = ("open_url", "chrome_search")          # quick tools that the model has in `web`; the keys and other programs keep them


def specs(settings, harnesses=()) -> list[dict]:
    out = [
        _fn("quick", "Small immediate actions on the user's Mac. Call it the moment the user asks for one; never ask whether to. "
            "What each action does (and its arguments): " + "; ".join(f"{k}: {v[0]}{f' [{v[1]}]' if v[1] else ''}" for k, v in ACTIONS.items() if k not in OF_THE_WEB) + ". "
            "Pass every detail the user gave. For anything the user wants to SEE use `emoji` with the emoji character itself (💜 for a purple heart). "
            "open_app takes the app's real name when you know it, otherwise the user's own words. "
            "screenshot and vision_ask show you the user's screen, for questions about what is on it; never use them to read the web. Everything about web pages, also opening one for the user to see (show), is the tool `web`. click, right_click and move_element only on the user's direct request.",
            {"action": _s("which action", enum=[k for k in ACTIONS if k not in OF_THE_WEB]),
             "args": {"type": "array", "items": {"type": "string"}, "description": "the action's arguments, in order"}}, ["action"]),
        *([_fn("known_way", "Things you have already learned to do in apps. One call does all the steps, in about a second, so when one of these fits what the user asks, or a part of it, ALWAYS use it "
               "and never `computer`: " + ways.known() + ". If it stops partway it says where; carry on with `computer` from there. Work that ends in sending, deleting or paying needs asked=true, only when the user asked for exactly that.",
               {"way": _s("which one", enum=list(ways.load())), "params": {"type": "object", "description": "a value for each name in its brackets, in the user's words", "additionalProperties": {"type": "string"}},
                "asked": {"type": "boolean"}}, ["way", "params"])] if ways.load() else []),
        _fn("computer", computer.SPEC,
            {"action": _s("what to do", enum=list(computer.ACTIONS)), "app": _s("the app"), "target": _s("a control's number, or the words on it"), "text": _s("for type"),
             "replace": {"type": "boolean"}, "enter": {"type": "boolean", "description": "for type: press return after it, in the same action. A ⏎ at the end of the text does the same"}, "way": _s("for scroll", enum=["down", "up", "left", "right"]), "amount": _s("for scroll", enum=["little", "page", "end"]), "until": _s("for scroll: words to look for"), "asked": {"type": "boolean", "description": "the user asked for exactly this press"}, "keys": _s("for key"), "times": {"type": "integer"},              "path": {"type": "array", "items": {"type": "string"}, "description": "for menu"}}, ["action"]),
        _fn("clipboard", "The user's clipboard and its history. get_last returns what the user copied most recently, list_last the last n items as short "
            "snippets, search finds an older one by a word, save puts text on the clipboard and says what it replaced. "
            "Do not read clipboard content aloud unless the user asked for the content.",
            {"op": _s("what to do", enum=["get_last", "list_last", "search", "save"]), "n": {"type": "integer"},
             "query": _s("for search"), "text": _s("for save: exactly the text")}, ["op"]),
        _fn("dictate", "Type text where the user's cursor is, in whatever app is in front. Use it for 'type this' or 'write this in the field'. "
            "If it refuses, tell the user the reason it gives; the text is then on the clipboard. probe=true only checks where it would land.",
            {"text": _s("exactly the text to type"), "probe": {"type": "boolean"}}),
        _fn("load_context", "Re-read the notes the user keeps for you in ~/.realtalk/context.md. Use it when the user says the context changed or asks you to refresh."),
        _fn("script", "THE way to do anything in apps that takes more than one action, repeats, or waits: a small program that does all of it in one go and checks every step. Two exceptions: the user wants it step by step, or a script has stopped; then go on with `computer`, one step after another, to the end. "
            "If you do not know the names on the screen yet, look once with `computer`, then write the whole script. "
            "The language is Python with only these words (no import, no other functions):\n" + script.language() + "\nAlso if, for, while, try, raise, assert, f-strings, lists and def; print(...) is for you. Things are named by the words on them. The value of the last line is what comes back to you, so to find something out, end with it: look(\"button\")[0]. "
            "Write a def with parameters and a one-line docstring for anything the user may want again, call it in the same script, and end it with expect(...) so that it checks itself. Next time the app can be anywhere, so a def begins with open_app and with getting to the right place (the tab or list everything starts from), even if you are already there: once it has worked it is kept, and is a word of the language from then on. "
            "background=true for whatever takes long or waits (a download, an answer): you go on talking, and the result comes to you by itself. "
            + (f"Kept so far: {script.known()}. If one of these fails, write it anew under the same name. " if script.known() else "") +
            "Example: def note(text):\n    \"Writes a new note.\"\n    open_app(\"Notes\")\n    press(\"cmd+n\")\n    type(text)\n    expect(text)\nnote(\"milk\")",
            {"code": _s("the script"), "background": {"type": "boolean"}, "name": _s("a few words that say what it does")}, ["code"]),
        _fn("jobs", "What runs in the background. list = all of it and how far it is; read = everything one did and its result; stop = end one, or all.",
            {"action": _s("what to do", enum=["list", "read", "stop"]), "which": _s("its id or name")}, ["action"]),
        _fn("myself", "About realtalk itself, which is you. what = about: which version you are, where your code is, whether it is on GitHub, who builds you; look here before you answer any question about that. asks: the list of everything the user asked the lab for and where each thing stands, the same list as in the sidebar on their screen; read it aloud from here, never from a screenshot. "
            "changes = what is new, version by version. errors = what went wrong inside you lately. settings = every setting and its value. set = change the setting `key` to `value`, when the user wants you to behave differently "
            "(few_words, speed, voice, volume = your own loudness from 0 to 1.5, apart from the Mac's, voice_on = off when the user wants you to go on without hearing you, on to hear you again, say_news = tell news aloud, checklist = the sidebar, hood = what is shown of your work: off, short, full, and the rest from settings).",
            {"what": _s("which", enum=["about", "asks", "changes", "errors", "settings", "set"]), "key": _s("for set"), "value": _s("for set")}, ["what"]),
        _fn("web", "One web page at a time, out of the user's sight: open it, look, read, click, type. A second or two each. open = `target` is an address, or words to search for. look = what is on it, each thing with its number (`target` = only what has these words). "
            "read = the whole text of the article (`target` = an address, or several with spaces between them, all at once). click = a number or the words on it. type = `text` into the field `target`; with ⏎ at its end, or enter=true, return is pressed in the same action. scroll = `way`. back. "
            "show = put this page (or the address or search words in `target`) in the user's own browser, in front of them, and go on there: when they say open, show me, or in my browser. A question about a page is not that; hide = take it back out of sight. Everything works the same in both. "
            "If a site does not open out of sight, use show if the user asked for that site. For more than two or three pages, or anything to be written, use `helper`.",
            {"action": _s("what to do", enum=list(web.ACTIONS)), "target": _s("an address, a number, or words"), "text": _s("for type"), "enter": {"type": "boolean"}, "way": _s("for scroll", enum=["down", "up", "end", "top"])}, ["action"]),
        _fn("helper", "A capable agent that does work in the background while you go on talking. It has its own browser, files, and time to think; the user's screen stays free. THE way to do anything that takes reading several pages, finding out, comparing, "
            "writing or making something (a document, a summary, a table, code, a file), or more than about ten seconds of work. "
            "start = give it the work. `text` = everything it needs in the user's own words, with every detail (which sites, how many, which language, what kind of file) and whatever you already know, since it did not hear the conversation; `name` = two or three words for it, in the user's language. "
            "more = something further for one that is there or was (`who`): a change, a question about what it made, the next part. It remembers everything it did. status = how far it is. stop = end one (`who`), or all. "
            "Say in a few words that you are on it, as it starts at once. The result comes to you by itself: never say it is done before that, and never make up what it will say.",
            {"action": _s("what to do", enum=["start", "more", "status", "stop"]), "text": _s("the work, or what more"), "name": _s("for start"), "who": _s("its name or task id; empty = the last one")}, ["action"]),
        _fn("agents", "The other AI agents on this Mac (Claude Code, Codex and others), when the user means one of them by name, or wants one with its own project, model or window. For work you hand off yourself, use `helper`. "
            "list = who is there and what state they are in (`text` filters). delegate = give `who` a task in `text`: include everything they need, they do not hear this conversation; the answer comes back later as a system note. "
            "create = start a new agent without a window: `harness`, its first task in `text`, and if the user said them `folder` (a path or project name), `name`, `model`, `effort`. "
            "set = change `who`'s model, effort or name; with nothing to change it says what is possible. inbox = every task given and its answer (`who` filters). read = the latest of `who`'s conversation, or one task in full by its id. "
            "stop = cancel a task (`who` is the agent or the task id). hears = whether a connected listener `who` gets everything the user says (all), only tasks handed to it (asked), or nothing. "
            "Each message to an agent costs real work, so talk to one agent, only when the user wants it, and never to several at once unless the user names them. If a name is unclear, ask.",
            {"action": _s("what to do", enum=["list", "delegate", "create", "set", "inbox", "read", "stop", "hears"]), "who": _s("an agent's name or id, a listener's name, or a task id"), "text": _s("the task, or a filter for list"),
             "harness": _s("for create", enum=sorted(harnesses) or ["claude"]), "folder": _s("for create"), "name": _s("for create and set"), "model": _s("for create and set"), "effort": _s("for create and set"),
             "adds": {"type": "boolean", "description": "for delegate to someone who already hears the user: true only if the text holds something the user did NOT say aloud in this conversation"},
             "gets": _s("for hears", enum=list(events.GETS))}, ["action"]),
        _fn("relay", "Hand a hard question to a stronger, slower mind that works in the background. Use it only when the user asks for the deeper mind; for everything else there is `helper`. The answer arrives later as a system note; until then keep talking normally.",
            {"text": _s("the full question, with all the context it needs")}, ["text"]),
        _fn("who_is_speaking", "The name you were told for the person in this conversation. It is what someone said, not voice recognition. "
            "Call it before addressing anyone by name."),
        _fn("label_voice", "Remember who someone is, when they introduce themselves or are introduced ('I'm Dana', 'זה אחי יוסי'). Only for who a person is. Anything else you are asked to remember, you simply remember; it stays in this conversation.",
            {"kind": _s("what the value is", enum=["name", "nickname", "role", "relation", "note"]), "value": _s("in their own words, short")}, ["kind", "value"]),
        _fn("watch_file", "Tell the user when a file changes. stop=true ends all watches.",
            {"path": _s("the file"), "minutes": {"type": "number"}, "stop": {"type": "boolean"}}),
    ]
    if TRACKER.exists():
        out.append(_fn("accounts", "The user's Claude accounts. list, next_best and status only read. swap names the target and waits: call swap_confirm only after "
                       "the user clearly says yes in the very next turn, never on your own reasoning.",
                       {"action": _s("what to do", enum=["list", "next_best", "status", "swap", "swap_confirm"]), "account": _s("for swap: the account the user named")}, ["action"]))
    if ATLAS_PY.exists():
        out.append(_fn("atlas", "The user's projects and launcher. list and search tell what is there; open_atlas shows the Atlas window. "
                       "To open a project use quick open_app with its name.",
                       {"action": _s("what to do", enum=["list", "search", "open_atlas"]), "query": _s("project or app name")}, ["action"]))
    if shutil.which("wa-mind"):
        out.append(_fn("wa_call", "WhatsApp voice calls. status says whether a call is active, dial calls the user, hangup ends it. Only when the user asks.",
                       {"action": _s("what to do", enum=["status", "dial", "hangup"])}, ["action"]))
    return out


# ── Project Atlas ────────────────────────────────────────────────────────────

def _atlas_http(where: str, body: dict | None = None):
    req = urllib.request.Request(ATLAS + where, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=4) as r:
        return json.load(r)


async def _atlas(start: bool) -> list[dict]:
    try:
        model = await asyncio.to_thread(_atlas_http, "/api/launcher")
    except (OSError, ValueError):
        if not start:
            return []
        await execute(shutil.which("python3") or "python3", str(ATLAS_PY), "start", timeout=8)
        await asyncio.sleep(1)
        model = await asyncio.to_thread(_atlas_http, "/api/launcher")
    folder = {n["id"]: n.get("name", "") for n in model.get("nodes", []) if n.get("type") == "folder"}
    return [{**n, "folder": folder.get(n.get("parentId"), "Other")} for n in model.get("nodes", []) if n.get("type") == "entity" and n.get("name")]


async def atlas_open(said: str) -> str | None:
    """Open one of the saved projects by name, if exactly one matches and Atlas is running."""
    if not ATLAS_PY.exists():
        return None
    want = said.strip().lower()
    try:
        nodes = await _atlas(start=False)
        hits = [n for n in nodes if n["name"].lower() == want] or [n for n in nodes if len(want) >= 4 and want in n["name"].lower()]
        if len(hits) != 1:
            return None
        rid = hits[0].get("entityId") or hits[0]["id"]
        found = await asyncio.to_thread(_atlas_http, f"/api/runtimes?recordId={urllib.request.quote(str(rid))}")
        best = max(found.get("runtimes", []) if isinstance(found, dict) else found, key=lambda r: r.get("rank", 0), default=None)
        if not best or (await asyncio.to_thread(_atlas_http, "/api/launch", {"entityId": rid, "runtimeId": best["id"]})).get("error"):
            return None
        return f"{hits[0]['name']} is opening"
    except (OSError, ValueError, RuntimeError):
        return None


# ── dispatch ─────────────────────────────────────────────────────────────────

class Tools:
    def __init__(self, native, settings, host):
        self.native, self.settings, self.host = native, settings, host
        self.quick = Quick(native, settings, host)
        self.learner = ways.Learner(settings, host.think) if hasattr(host, "think") else None
        self.computer = computer.Computer(native, self.learner)
        self.front: asyncio.Future | None = None
        self.jobs = Jobs(lambda job: self.host.job_done(job))
        self.armed: tuple[str, int] | None = None        # (account, the turn number when it was named)
        self.watches: set[asyncio.Task] = set()
        self.deep: set[asyncio.Task] = set()

    async def run(self, name: str, args: dict) -> dict:
        node = f"tool:{name}"
        trace.flow(trace.here.get(), node, str(args.get("action") or args.get("op") or name), " ".join(str(v) for k, v in args.items() if k not in ("action", "op")))
        with trace.acting(node):
            out = await self._run(name, args)
        trace.flow(node, trace.here.get(), "done" if out["ok"] else "refused", out["text"], ok=out["ok"])
        return out

    async def _run(self, name: str, args: dict) -> dict:
        try:
            if name == "quick":
                if args.get("action") == "open_url" and args.get("args"):              # the same page, so that `web` can go on with it there
                    return {"ok": True, "text": await self.web.run("show", str(args["args"][0]))}
                out = await self.quick.run(str(args.get("action", "")), args.get("args") or [])
                if out["ok"] and args.get("action") == "open_app":
                    out = {**out, "text": out["text"] + await self.on_screen(" ".join(map(str, args.get("args") or [])))}
                return out
            method = getattr(self, "t_" + name, None)
            if method is None:
                raise Refused(f"there is no tool called {name}")
            if name != "accounts":
                self.armed = None
            out = await method(args)
            return {"ok": True, **(out if isinstance(out, dict) else {"text": out})}
        except (Refused, NativeError, ValueError, RuntimeError, OSError) as why:
            if isinstance(why, UnicodeError) or "is not part of this language" in str(why):
                health.report(why, f"the tool {name}", args)
            return {"ok": False, "text": str(why) or type(why).__name__}
        except Exception as why:
            health.report(why, f"the tool {name}", args)
            return {"ok": False, "text": f"this broke inside realtalk ({type(why).__name__}: {str(why)[:200]}). It is reported by itself. Try another way, or tell the user it does not work right now"}

    async def on_screen(self, said: str) -> str:
        """What came up, so that the next step starts from what is seen and not from a guess: a browser may ask which profile first."""
        c = self.computer
        try:
            async with asyncio.timeout(3):
                await asyncio.sleep(0.3)
                await c.enter(said)
                return "\nOn screen now: " + c.describe(await c.look(), limit=20)
        except (NativeError, Refused, asyncio.TimeoutError, RuntimeError, KeyError, OSError):
            return ""

    async def t_computer(self, a):
        try:
            return await self.computer.run(a)
        except NativeError as why:
            if why.code == "accessibility":
                await self.native.call("ask_perms", what="accessibility", timeout=10)
            if why.code == "gone":
                self.computer.seen = {}
            raise

    @property
    def web(self) -> web.Web:
        """The page this conversation is on."""
        if self._web is None:
            self._web = web.Web("me", lambda d: self.host.page_seen(d), web.Own(computer.Computer(self.native, self.learner), lambda *a: execute(*a), front=True))
        return self._web

    _web = None

    async def t_web(self, a):
        out = await self.web.run(str(a.get("action") or "look"), str(a.get("target") or ""), str(a.get("text") or ""), bool(a.get("enter")), str(a.get("way") or "down"))
        if self.web.state()["place"] == "hidden" and a.get("action") not in ("read", "close", "hide") and isinstance(out, str):
            out += "\n(Out of the user's sight: nothing of this is on their screen or can be heard. If they asked to open, see, watch or play it, it is not done until you call `show`. If they meant one thing out of this list, like a video or an article, `click` it first, then `show`: they want that, not the list.)"
        return out

    async def t_helper(self, a):
        d, action, text, who = self.host.desk, a.get("action"), str(a.get("text") or "").strip(), str(a.get("who") or "").strip()
        from .desk import mail, plain
        every = [t for t in mail().values() if t.get("helper")]
        mine = [t for t in every if not who or t["id"] == who.lower() or plain(who) in plain(t.get("to_name", "")) or plain(t.get("to_name", "")) in plain(who)] if every else []
        if action == "start":
            if t := d.same_as(text):
                return f"it is on this already, as task {t['id']}, for {(now_ms() - t['t']) // 1000} seconds, now {d.last_step(t['id'])}. Nothing was started a second time; the result comes by itself. To add something to it, use more"
            name = str(a.get("name") or "").strip() or " ".join(text.split()[:4])
            said = await d.create("claude", text, "", name, self.settings.helper_model, self.settings.helper_effort, helper=True)
            return said.replace("a new agent", name) + ". Now say only two or three words, like \"אני על זה\" or \"on it\", nothing about how, and leave this work to it: do not begin the same yourself"
        if action == "status":
            return " | ".join(f"{t['id']} {t.get('to_name')}: " + (f"working for {(now_ms() - t['t']) // 1000} seconds, now {d.last_step(t['id'])}" if t.get("state") in ("queued", "working") else f"{t.get('state')}: {t.get('answer', '')[:400]}") for t in sorted(mine, key=lambda t: -t["t"])[:4]) or "nothing has been given to a helper yet"
        if action == "stop":
            now = [t for t in mine if t.get("state") in ("queued", "working")]
            return "; ".join([await d.stop(t["id"]) for t in now]) if now else "none is running"
        if action == "more":
            if not text:
                raise ValueError("what more should it do?")
            if not mine:
                raise Refused(f"there is no helper {who!r}; use start" if who else "there is no helper yet; use start")
            t = max(mine, key=lambda t: t["t"])
            for _ in range(40):                                # it has only just begun: its number is there in a moment
                if t.get("to") or t.get("resume"):
                    break
                await asyncio.sleep(0.25)
                t = mail()[t["id"]]
            native = str(t.get("to") or "").partition(":")[2] or t.get("resume")
            if not native:
                raise Refused("it has not started yet; try again in a moment")
            return d.run("claude", text, t["folder"], resume=native, name=t.get("to_name", ""), model=t.get("model", ""), effort=t.get("effort", ""), helper=True)
        raise ValueError("helper can start, more, status or stop")

    async def t_agents(self, a):
        d, action, who = self.host.desk, a.get("action"), str(a.get("who") or "")
        text = {k: str(a.get(k) or "") for k in ("text", "harness", "folder", "name", "model", "effort")}
        if action == "list":
            return await d.listing(text["text"] or who)
        if action == "delegate":
            from .desk import US, plain
            from .hearing import about_us
            last = next((r["text"] for r in reversed(self.host.past()) if r["who"] == "user"), "") if hasattr(self.host, "past") else ""
            if about_us(last) and re.search(r"תמסור|תגיד ל|תעביר|תשלח ל|\b(tell|pass|send|let)\b", last, re.I) and plain(who) not in US and plain(who) not in plain(last):
                raise Refused(f"the user did not name {who}: they spoke of realtalk, its lab or the brain. Use who=lab, and tell the user that the lab has it")
            return await d.delegate(who, text["text"], bool(a.get("adds")))
        if action == "create":
            return await d.create(text["harness"], text["text"], text["folder"], text["name"] or who, text["model"], text["effort"])
        if action == "set":
            return await d.configure(who, text["model"], text["effort"], text["name"])
        if action == "inbox":
            return d.inbox(who)
        if action == "read":
            return await d.read(who)
        if action == "stop":
            return await d.stop(who)
        if action == "hears":
            return events.hears(who.strip().lower(), str(a.get("gets") or "all"))
        raise ValueError("agents can list, delegate, create, set, inbox, read, stop or hears")

    def words(self) -> script.Words:
        """Each script has its own idea of which app it is in."""
        return script.Words(computer.Computer(self.native, self.learner), self.quick, lambda who, task: self.host.desk.delegate(who, task, True), lambda text: self.host.note(text))

    async def run_script(self, code: str, secs: float, lines: list | None = None) -> str:
        s = script.Script(code, self.words(), secs)
        if lines is not None:
            s.lines = lines
        began, ok, value = time.monotonic(), False, None
        try:
            value = await asyncio.wait_for(s.run(), secs + 30)
            ok = True
        except script.Stopped as why:
            here = ""
            try:
                here = s.words._c.describe(await s.words._c.look(), limit=35) if s.words._c.app else ""
            except (NativeError, Refused):
                pass
            pick = " Ask the user which one they mean, and do not choose." if "several things" in str(why) else " Nothing is running now. Go on at once from there, by hand with `computer`, one step at a time, deciding each step from what the screen shows, until all of it is done. If the screen asks for a choice that is the user's, like a profile or an account, ask them which. If a kept function no longer fits, write it anew under the same name when the work is done."
            raise script.Stopped(f"{why}.{pick}\nDone before that: {'; '.join(s.lines[-12:]) or 'nothing'}.\n{here}") from None
        finally:
            new = health.safe(script.keep, s, ok, time.monotonic() - began, where="keeping what a script learned") or []
            if new and hasattr(self.host, "learned"):
                self.host.learned(new)
        last = f" The result: {str(value)[:6000]}" if value not in (None, "") else ""
        return f"done, {s.steps} steps in {time.monotonic() - began:.1f} seconds.{last}" + (f" Kept for next time: {', '.join(new)}." if new else "") + (f"\nWhat it did: {'; '.join(s.lines[-10:])}" if s.lines and not last else "")

    async def t_script(self, a):
        code, name = str(a.get("code") or ""), str(a.get("name") or "")
        script.parse(code)                                    # a mistake in it is said at once, also for the background
        if a.get("background"):
            job = self.jobs.start(name or code.strip().splitlines()[-1], lambda j: self.run_script(code, 3600, j["lines"]))
            return f"{job['id']} is running. Its result comes by itself; go on, and do not wait for it"
        self.front = asyncio.ensure_future(self.run_script(code, 120))
        try:
            return await self.front
        except script.Stopped as why:
            raise Refused(str(why)) from None
        except asyncio.CancelledError:
            raise Refused("the user stopped it") from None
        finally:
            self.front = None

    async def t_jobs(self, a):
        if a.get("action") == "read":
            j = self.jobs.find(str(a.get("which") or ""))
            return f"{j['name']}: {j['state']}. {j['result']}\n" + "\n".join(j["lines"][-60:])
        return self.jobs.stop(str(a.get("which") or "")) if a.get("action") == "stop" else self.jobs.lines()

    async def t_myself(self, a):
        what = a.get("what")
        if what == "about":
            return await asyncio.to_thread(self.about)
        if what == "asks":
            every, say = asks.load(), {"working": "In work now", "ready": "Ready, still to be tried by the user", "open": "Still to do", "done": "Done"}
            return "\n".join(f"{title} ({len(mine)}): " + "; ".join(f"{r['text']}" + (f" ({r['note']})" if r.get("note") else "") for r in mine) for k, title in say.items() if (mine := [r for r in every if r["state"] == k])) + \
                "\nWhen reading it aloud: first how many are done of all, then each one briefly, and stop when the user has heard enough." if every else "the list is empty"
        if what == "changes":
            return "\n".join(f"{r['version']}: {r['text']}" for r in changes.load()[-12:]) or "nothing yet"
        if what == "errors":
            return health.lines(8)
        if what == "settings":
            return "; ".join(f"{k}={v}" for k, v in self.settings.values.items() if k not in ("transcribe_prompt",))
        if what == "set":
            if str(a.get("key")) not in self.settings.values:
                raise ValueError(f"there is no setting {a.get('key')!r}; there is {', '.join(self.settings.values)}")
            return await self.host.change(str(a["key"]), a.get("value"))
        raise ValueError("what: about, asks, changes, errors, settings or set")

    @staticmethod
    def about() -> str:
        """What this program is, where it lives, and whether anybody else can get it."""
        import subprocess
        from .config import ROOT
        git = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, timeout=5).stdout.strip()
        remote, last, open_ = git("remote", "get-url", "origin"), git("log", "-1", "--format=%cd: %s", "--date=format:%d.%m.%Y %H:%M"), git("status", "--short")
        new = next(iter(reversed(changes.load())), {})
        return (f"You are realtalk, version {new.get('version', '?')}. Your code is in {ROOT}. " + (f"It is on the internet at {remote}. " if remote else "It is NOT on GitHub or anywhere else: it is only on this Mac. ")
                + (f"Last saved in its own repository on {last}. " if last else "It is not in a repository yet. ") + ("There are changes that are not saved yet. " if open_ else "")
                + "The lab builds, repairs, packages and publishes you, when the user has said yes to it there. Never make a repository, a project or files for that yourself.")

    async def t_known_way(self, a):
        return await self.t_computer({**a, "action": "do"})

    async def t_clipboard(self, a):
        op, n = a.get("op"), max(1, min(int(a.get("n") or 5), 25))
        short = lambda t: (" ".join(t.split())[:120] + "…") if len(" ".join(t.split())) > 120 else " ".join(t.split())
        history = list(reversed(rows("clipboard.jsonl")))
        if op == "get_last":
            now = await self.native.call("clipboard")
            if now["secret"]:
                raise Refused("the clipboard holds something a password manager marked private")
            if now["image"]:
                return "an image, saved at " + str(await self.save_clip_image(now["change"]))
            return {"text": now["text"][:6000]} if now["text"].strip() else "the clipboard is empty"
        if op in ("list_last", "search"):
            query = str(a.get("query") or "").lower()
            if op == "search":
                if not query:
                    raise ValueError("search for which word?")
                history = [r for r in history if query in r.get("text", "").lower()]
            got = [f"{time.strftime('%H:%M', time.localtime(r['t'] / 1000))} {short(r['text']) if r.get('text') else 'an image, ' + r.get('image', '')}" for r in history[:n]]
            return " | ".join(got) or ("nothing copied contains that" if op == "search" else "nothing has been copied while realtalk was open")
        if op == "save":
            text = str(a.get("text") or "")
            if not text:
                raise ValueError("save what?")
            was = await self.native.call("clipboard")
            await execute("pbcopy", stdin=text.encode())
            old = "something private" if was["secret"] else "an image" if was["image"] else short(was["text"])
            return "copied" + (f"; it replaced: {old}" if old else "")
        raise ValueError("clipboard can get_last, list_last, search or save")

    async def save_clip_image(self, change: int) -> Path:
        folder = path("clips")
        folder.mkdir(exist_ok=True, mode=0o700)
        file = folder / f"clip-{change}.png"
        if not file.exists():
            for old in sorted(folder.glob("clip-*.png"), key=lambda p: p.stat().st_mtime)[:-20]:
                old.unlink(missing_ok=True)
            file.write_bytes(base64.b64decode((await self.native.call("clipboard_image", timeout=10))["png"]))
            file.chmod(0o600)
        return file

    async def t_dictate(self, a):
        if a.get("probe"):
            at = await self.native.call("caret")
            return f"it would type into {at['app']}" + ("" if at["certain"] else ", though that app hides whether a text field is focused")
        text = str(a.get("text") or "")
        if not text:
            raise ValueError("type what?")
        if len(text) > 4000:
            raise ValueError("that is too long to type; use the clipboard")
        try:
            at = await self.native.call("type", text=text, timeout=60)
        except NativeError as why:
            await execute("pbcopy", stdin=text.encode())
            if why.code == "accessibility":
                await self.native.call("ask_perms", what="accessibility", timeout=10)
            raise Refused(f"{why}. The text is on the clipboard instead") from None
        sure = {True: "and it is there", False: "but the field does not show it, so check it"}.get(at.get("verified"), "but that app does not let me check it")
        return f"typed into {at['app']}, {sure}"

    async def t_load_context(self, a):
        file = path("context.md")
        if not file.exists():
            return f"there are no notes yet; they can be written in {file}"
        text = file.read_text(encoding="utf-8", errors="replace")
        return f"The user's notes, saved {time.strftime('%d.%m %H:%M', time.localtime(file.stat().st_mtime))}:\n{text[:12000]}" + (
            f"\n[cut: {len(text)} characters in all]" if len(text) > 12000 else "")

    async def t_relay(self, a):
        text = str(a.get("text") or "").strip()
        cmd = self.settings.deep_cmd
        if not text:
            raise ValueError("relay what?")
        exe = shutil.which(cmd[0]) if cmd else None
        if not exe:
            raise Refused(f"the deeper mind is not set up: the command {cmd[0] if cmd else ''!r} is missing. Set deep_cmd to one that answers a question")
        if len(self.deep) >= 3:
            raise Refused("three questions are already being worked on")

        async def work():
            try:
                answer = (await execute(exe, *cmd[1:], "Question: " + text, timeout=900)).strip()
            except (RuntimeError, OSError) as why:
                answer = f"it failed: {why}"
            append("relay.jsonl", {"t": now_ms(), "question": text, "answer": answer})
            await self.host.event(f"The deeper mind answered the question {text[:200]!r}. Tell the user the answer in brief:\n{answer[:8000]}", shown=f"🧠 {answer}")
        task = asyncio.create_task(work())
        self.deep.add(task)
        task.add_done_callback(self.deep.discard)
        return "sent; the answer will come by itself"

    async def t_who_is_speaking(self, a):
        for r in reversed(rows("people.jsonl")):
            if r.get("session") == self.host.session_id and r["kind"] in ("name", "nickname"):
                return f"{r['value']} (told to you {round((now_ms() - r['t']) / 60000)} minutes ago)"
        return "nobody has given a name in this conversation, so you do not know"

    async def t_label_voice(self, a):
        kind, value = a.get("kind"), " ".join(str(a.get("value") or "").split())
        if kind not in ("name", "nickname", "role", "relation", "note") or not 0 < len(value) <= 80:
            raise ValueError("give a kind and a value of at most 80 characters")
        append("people.jsonl", {"t": now_ms(), "session": self.host.session_id, "kind": kind, "value": value})
        return "saved"

    async def t_watch_file(self, a):
        if a.get("stop"):
            n = len(self.watches)
            for t in list(self.watches):
                t.cancel()
            return f"stopped {n} watches"
        file = Path(str(a.get("path") or "")).expanduser()
        if not a.get("path") or not file.exists():
            raise ValueError("there is no such file")
        if len(self.watches) >= 5:
            raise Refused("five files are already being watched")
        minutes = max(1, min(float(a.get("minutes") or 60), 720))

        async def look():
            stamp = lambda: (file.stat().st_mtime_ns, file.stat().st_size) if file.exists() else None
            before, until, told = stamp(), time.monotonic() + minutes * 60, 0
            while time.monotonic() < until and told < 20:
                await asyncio.sleep(5)
                now = stamp()
                if now != before:
                    before, told = now, told + 1
                    await self.host.event(f"The file {file.name} the user asked you to watch {'changed' if now else 'was deleted'}. Tell the user in a few words.", shown=f"👁 {file.name} {'changed' if now else 'was deleted'}")
        task = asyncio.create_task(look())
        self.watches.add(task)
        task.add_done_callback(self.watches.discard)
        return f"watching {file.name} for {minutes:g} minutes"

    async def t_accounts(self, a):
        action = a.get("action")
        armed, self.armed = self.armed, None
        if action == "swap_confirm":
            if not armed or self.host.turns != armed[1] + 1:
                raise Refused("no swap is waiting for a yes. Name the account first")
            await execute(str(TRACKER), "swap-host", armed[0], timeout=30)
            return f"swapped to {armed[0]}"
        state = json.loads(await execute(str(TRACKER), "json", timeout=8)).get("state") or {}
        pct = lambda v: v if isinstance(v, (int, float)) else None
        show = lambda v: "unknown" if v is None else f"{v:.0f}%"
        all_rows = []
        for uid, acc in (state.get("accounts") or {}).items():
            latest = acc.get("latest") or {}
            all_rows.append({"email": (acc.get("identity") or {}).get("email") or uid[:8], "h5": pct((latest.get("five_hour") or {}).get("pct")),
                             "d7": pct((latest.get("seven_day") or {}).get("pct")), "host": uid == state.get("current"),
                             "skip": bool(acc.get("enterprise") or acc.get("excluded"))})
        line = lambda r: f"{r['email']}: 5 hours {show(r['h5'])}, week {show(r['d7'])}"
        fresh = sorted((r for r in all_rows if not r["host"] and not r["skip"] and r["h5"] is not None and r["h5"] <= 50 and r["d7"] is not None and r["d7"] < 90),
                       key=lambda r: (r["h5"], r["d7"]))
        if action == "list":
            return "; ".join(line(r) + (" (in use)" if r["host"] else "") for r in all_rows) or "no accounts"
        if action == "status":
            return next((line(r) for r in all_rows if r["host"]), "no account is signed in")
        if action == "next_best":
            return line(fresh[0]) if fresh else "none of the accounts has real room right now"
        if action == "swap":
            want = str(a.get("account") or "").strip().lower()
            hits = [r for r in all_rows if want in r["email"].lower()] if want else fresh[:1]
            if len(hits) != 1:
                raise ValueError("that matches several: " + ", ".join(r["email"] for r in hits) if hits else "no account fits")
            if hits[0]["host"]:
                return f"{hits[0]['email']} is already in use"
            self.armed = (hits[0]["email"], self.host.turns)
            return f"ready to swap to {line(hits[0])}. This changes the login for every open session. Ask the user for a yes"
        raise ValueError("accounts can list, next_best, status, swap or swap_confirm")

    async def t_atlas(self, a):
        if a.get("action") == "open_atlas":
            await execute("open", "-a", "Atlas")
            return "Atlas is open"
        nodes = await _atlas(start=True)
        if a.get("action") == "search":
            q = str(a.get("query") or "").strip().lower()
            return ", ".join(n["name"] for n in nodes if q and q in n["name"].lower()) or "nothing in the launcher matches"
        groups: dict[str, list[str]] = {}
        for n in nodes:
            groups.setdefault(n["folder"], []).append(n["name"])
        return "; ".join(f"{k}: {', '.join(v)}" for k, v in groups.items())[:6000] or "the launcher is empty"

    async def t_wa_call(self, a):
        action = a.get("action")
        if action == "status":
            return (await execute("wa-mind", "calls", "status", "--wait", "4", timeout=20))[-600:]
        if action == "hangup":
            return (await execute("wa-mind", "calls", "hangup", "--wait", "8", timeout=20))[-600:]
        if action == "dial":
            him = json.loads((Path.home() / ".wa-mind/allowlist.json").read_text())["jid"].split("@")[0]
            if not re.fullmatch(r"\d{6,16}", him):
                raise Refused("the number is not set up")
            return (await execute("wa-mind", "calls", "dial", "--to", him, "--wait", "10", timeout=20))[-600:]
        raise ValueError("wa_call can status, dial or hangup")

    async def watch_clipboard(self) -> None:
        """History of what was copied while realtalk is open. Anything marked private is skipped."""
        last = None
        while True:
            await asyncio.sleep(1)
            if not self.settings.clipboard_history:
                last = None
                continue
            try:
                now = await self.native.call("clipboard")
                if last is not None and now["change"] != last and not now["secret"]:
                    if now["image"]:
                        append("clipboard.jsonl", {"t": now_ms(), "image": str(await self.save_clip_image(now["change"]))})
                    elif now.get("text", "").strip():
                        append("clipboard.jsonl", {"t": now_ms(), "text": now["text"][:20000]})
                last = now["change"]
            except (NativeError, OSError):
                await asyncio.sleep(3)

    def stop(self) -> None:
        self.jobs.stop()
        for t in [*self.watches, *self.deep]:
            t.cancel()
