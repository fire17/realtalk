"""The quick tools: small things done at once. THE LIST IS THE PERMISSION: anything not on it is refused.

The model, the F-key palette and `realtalk quick …` all come through `run()`. Arguments are passed as separate
process arguments, never through a shell, so nothing said or read can become a command.
"""
from __future__ import annotations

import asyncio
import datetime
import difflib
import json
import os
import re
import time
import unicodedata
import urllib.parse
from pathlib import Path

from . import hebrew, reminders, trace
from .config import append, now_ms, path, write_private
from .native import BIN, NativeError

# name → (what it does, what to type after it)
ACTIONS: dict[str, tuple[str, str]] = {
    "heart": ("Pop a heart", "color"),
    "emoji": ("Pop any emoji", "emoji or name"),
    "show_text": ("Put text on screen", "text"),
    "show_element": ("Show a saved element", "name [seconds]"),
    "clear_elements": ("Clear everything shown", ""),
    "screenshot": ("Look at the screen", ""),
    "vision_ask": ("Ask about the screen", "question"),
    "open_app": ("Open an app or project", "name"),
    "close_app": ("Quit an app", "name"),
    "open_url": ("Open a web page in the user's browser, for them to look at; to find something out yourself use the tool `web`", "https://…"),
    "open_file": ("Open a file", "path"),
    "chrome_search": ("Search Google in the user's Chrome, for them to look at", "query"),
    "show_desktop": ("Hide EVERY app and show the desktop. Only for the desktop itself; to go back inside an app, or to its main screen or window, use the computer tool in that app", ""),
    "restore_windows": ("Undo show_desktop: bring back the apps it hid. For nothing else", ""),
    "clipboard_read": ("Read the clipboard", ""),
    "clipboard_copy": ("Copy text", "text"),
    "clipboard_send": ("Copy text (same as copy)", "text"),
    "time": ("What time is it", ""),
    "remind_set": ("Set a reminder", "when, what"),
    "remind_list": ("List reminders", ""),
    "remind_cancel": ("Cancel a reminder", "id"),
    "spotify": ("Control Spotify", "play | pause | next"),
    "volume": ("Set the Mac's volume. ONLY when the user asks to change the volume; never for any other reason, and never because it is hard to hear", "0-100"),
    "desktop_file": ("New file on the Desktop", "name [text]"),
    "ui_list": ("List what is on screen", ""),
    "ui_set": ("Set see-through level", "el1 0.5"),
    "ui_hide": ("Hide an element", "el1"),
    "ui_show": ("Show it again", "el1"),
    "move_element": ("Move an element", "el1 --to top right"),
    "click": ("Click a spot", "center | 30% 70% | 400 300"),
    "right_click": ("Right-click a spot", "center | 30% 70%"),
    "caps_off": ("Close the mic", ""),
    "soft_mute": ("Do not take in what is said, until the user calls you back (\"listen to me again\", \"are you there\"). For when they ask you not to listen for a moment, or are talking with somebody else. Say nothing after it, a sound tells them", ""),
    "answer": ("Give an agent the user's answer to the question it is waiting on. Only what the user really chose", "one of its options"),
    "jessica_on": ("Wake word on", ""),
    "jessica_off": ("Wake word off", ""),
}
MAX_ARGS, MAX_LEN = 40, 4000
SHOTS_KEPT = 30


class Refused(Exception):
    """Something outside what a quick tool may do. The message says why, in words fit to be spoken."""


async def execute(*argv: str, stdin: bytes | None = None, timeout: float = 10) -> str:
    trace.flow(trace.here.get(), f"program:{os.path.basename(argv[0])}", "ran", " ".join(a for a in argv[1:] if "\n" not in a)[:200])
    proc = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(stdin), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError(f"{os.path.basename(argv[0])} did not finish in {timeout:g} seconds") from None
    if proc.returncode:
        raise RuntimeError((err or out).decode(errors="replace").strip()[:200] or f"{os.path.basename(argv[0])} failed")
    return out.decode(errors="replace")


_NAMES: dict[str, str] = {}


def find_emoji(query: str) -> tuple[str, str]:
    q = " ".join(query.split())
    if q and ord(q[0]) >= 0x203C and not hebrew.is_hebrew(q):
        return q, "emoji"
    if hebrew.is_hebrew(q):
        q = hebrew.EMOJI.get(q) or next((v for k, v in hebrew.EMOJI.items() if k in q), q)
    if not _NAMES:
        for a, b in ((0x1F300, 0x1FAFF), (0x2600, 0x27BF), (0x2B00, 0x2BFF)):
            for cp in range(a, b + 1):
                name = unicodedata.name(chr(cp), "").lower()
                if name:
                    _NAMES[name] = chr(cp)
        _NAMES["red heart"] = "❤️"
        _NAMES["heart"] = "❤️"
    q = q.lower()
    hits = [n for n in _NAMES if re.search(rf"\b{re.escape(q)}\b", n)] or [n for n in _NAMES if q in n]
    if q and hits:
        best = min(hits, key=len)
        return _NAMES[best], best
    close = difflib.get_close_matches(q, _NAMES, n=1, cutoff=0.6)
    if not close:
        raise ValueError(f"no emoji matches {query!r}")
    return _NAMES[close[0]], close[0]


def installed_apps() -> dict[str, str]:
    out = {}
    for root in ("/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities",
                 "/System/Library/CoreServices", os.path.expanduser("~/Applications")):
        try:
            for entry in os.scandir(root):
                if entry.name.endswith(".app"):
                    out.setdefault(entry.name[:-4], entry.path)
                elif entry.is_dir() and root.endswith("Applications") and not entry.name.startswith("."):
                    for inner in os.scandir(entry.path):
                        if inner.name.endswith(".app"):
                            out.setdefault(inner.name[:-4], inner.path)
        except OSError:
            pass
    return out


def match_app(said: str, apps) -> list[tuple[float, str]]:
    """Best names first, each with how sure the match is (1 = certain)."""
    plain = lambda s: re.sub(r"[^a-z0-9\u0590-\u05ff]+", " ", s.lower()).strip()
    said = " ".join(said.split())
    for k in sorted(hebrew.APPS, key=len, reverse=True):
        if k in said:
            said = hebrew.APPS[k]
            break
    q = re.sub(r"\b(the|app|application|please|open|my)\b", " ", plain(said))
    q = " ".join(q.split())
    if not q:
        return []
    scored = []
    for name in apps:
        n = plain(name)
        if n == q or n.replace(" ", "") == q.replace(" ", ""):
            s = 1.0
        elif set(q.split()) <= set(n.split()):
            s = 0.9 - 0.02 * len(n.split())
        elif len(q) >= 4 and q in n:
            s = 0.75
        else:
            s = 0.8 * difflib.SequenceMatcher(None, q, n).ratio()
        scored.append((round(s, 3), name))
    return sorted(scored, key=lambda t: (-t[0], len(t[1])))[:5]


class Quick:
    """`host` is the running conversation, or None when used from the command line on its own."""

    def __init__(self, native, settings, host=None):
        self.native, self.settings, self.host = native, settings, host

    async def run(self, action: str, args=()) -> dict:
        """Never raises. {ok, text} plus image/question when the model should be shown something."""
        began = time.monotonic()
        if isinstance(args, str):
            args = [args]
        try:
            args = [str(a) for a in (args or [])]
            if action not in ACTIONS:
                raise Refused(f"{action!r} is not a quick tool. The list: {', '.join(ACTIONS)}")
            if len(args) > MAX_ARGS or any(len(a) > MAX_LEN or "\0" in a for a in args):
                raise Refused("those arguments are too long")
            node = f"quick:{action}"
            trace.flow(trace.here.get(), node, action, " ".join(args))
            with trace.acting(node):
                out = await getattr(self, "do_" + action)(args)
            out = {"ok": True, **(out if isinstance(out, dict) else {"text": out})}
        except (Refused, NativeError, ValueError, RuntimeError, OSError) as why:
            out = {"ok": False, "text": f"{action} did not happen: {why}"}
        if action in ACTIONS:
            trace.flow(f"quick:{action}", trace.here.get(), "done" if out["ok"] else "refused", out["text"], ok=out["ok"])
        try:
            append("quick.jsonl", {"t": now_ms(), "action": action, "ok": out["ok"], "ms": int((time.monotonic() - began) * 1000)})
        except OSError:
            pass
        return out

    # ── on screen ────────────────────────────────────────────────────────────

    async def do_heart(self, a):
        color = (a[0].strip().lower() if a else "red") or "red"
        color = hebrew.COLORS.get(color, color)
        if color not in hebrew.HEARTS:
            raise ValueError(f"hearts come in {', '.join(hebrew.HEARTS)}")
        await self.native.call("pop", text=hebrew.HEARTS[color], name=f"{color} heart", secs=1.4)
        return f"{color} heart shown"

    async def do_emoji(self, a):
        if not a:
            raise ValueError("say which emoji")
        char, name = find_emoji(" ".join(a))
        await self.native.call("pop", text=char, name=name, secs=2)
        return f"{char} shown"

    async def do_show_text(self, a):
        text = " ".join(a).strip()
        if not text:
            raise ValueError("no text to show")
        await self.native.call("text", text=text, typed=self.settings.text_animation)
        return "text shown on screen"

    async def do_show_element(self, a):
        """Colours are hearts; more elements can be saved in ~/.realtalk/elements.json as {name: {emoji, secs}}."""
        name = (a[0].strip().lower() if a else "")
        name = hebrew.COLORS.get(name, name)
        try:
            saved = json.loads(path("elements.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        everything = {**{k: {"emoji": v} for k, v in hebrew.HEARTS.items()}, **saved}
        if name not in everything:
            raise ValueError(f"no element called {name!r}; there is {', '.join(everything)}")
        secs = float(a[1]) if len(a) > 1 else float(everything[name].get("secs", 2.5))
        await self.native.call("pop", text=everything[name].get("emoji", "✨"), name=name, secs=max(0.3, min(secs, 3600)))
        return f"{name} shown for {secs:g} seconds"

    async def do_clear_elements(self, a):
        return f"cleared {(await self.native.call('clear'))['closed']} from the screen"

    async def do_ui_list(self, a):
        rows = (await self.native.call("list"))["elements"]
        return "; ".join(f"{r['id']} {r['name']}{'' if r['visible'] else ' (hidden)'} at {r['x']},{r['y']}" for r in rows) or "nothing on screen"

    async def _element(self, words) -> dict:
        want = " ".join(words).strip().lower()
        rows = (await self.native.call("list"))["elements"]
        hits = [r for r in rows if want in (r["id"], r["name"].lower())] or [r for r in rows if want and want in r["name"].lower()]
        if len(hits) != 1:
            names = ", ".join(f"{r['id']} {r['name']}" for r in rows) or "nothing is on screen"
            raise Refused(f"{want!r} matches {'several' if hits else 'nothing'}: {names}")
        return hits[0]

    async def do_ui_set(self, a):
        if len(a) != 2 or not re.fullmatch(r"0(\.\d+)?|1(\.0+)?", a[1]):
            raise ValueError("give an element and a level from 0 to 1")
        e = await self._element(a[:1])
        await self.native.call("opacity", el=e["id"], value=float(a[1]))
        return f"{e['name']} set to {a[1]}"

    async def do_ui_hide(self, a):
        e = await self._element(a)
        await self.native.call("hide", el=e["id"])
        return f"{e['name']} hidden"

    async def do_ui_show(self, a):
        e = await self._element(a)
        await self.native.call("show", el=e["id"])
        return f"{e['name']} shown"

    async def _point(self, words, w=0, h=0) -> tuple[int, int]:
        """A described place → screen coordinates. Anything it cannot resolve is refused, never guessed."""
        b = await self.native.call("bounds")
        t = " ".join(words).strip().lower().replace(",", " ")
        if m := re.fullmatch(r"(?:next to|ליד)\s+(.+)", t):
            e = await self._element([m[1]])
            x = e["x"] + e["w"] + 24
            return (x if x + w <= b["w"] else max(0, e["x"] - w - 24)), min(max(e["y"], 0), max(0, b["h"] - h))
        if m := re.fullmatch(r"(\d{1,3})%\s+(\d{1,3})%", t):
            fx, fy = min(100, int(m[1])) / 100, min(100, int(m[2])) / 100
            return min(int(fx * (b["w"] - w)), b["w"] - 1), min(int(fy * (b["h"] - h)), b["h"] - 1)
        if m := re.fullmatch(r"(\d+)\s+(\d+)", t):
            return max(0, min(int(m[1]), b["w"] - 1 - w)), max(0, min(int(m[2]), b["h"] - 1 - h))
        words = re.split(r"[\s\-]+", t)
        horizontal = {"left": .03, "right": .97, "שמאל": .03, "שמאלית": .03, "ימין": .97, "ימנית": .97}
        vertical = {"top": .05, "up": .05, "bottom": .95, "down": .95, "למעלה": .05, "עליונה": .05, "למטה": .95, "תחתונה": .95}
        middle = {"center", "middle", "מרכז", "אמצע", "באמצע", "למרכז"} & set(words)
        fx = next((horizontal[x] for x in words if x in horizontal), None)
        fy = next((vertical[x] for x in words if x in vertical), None)
        if fx is None and fy is None and not middle:
            raise Refused(f"I cannot tell where {t!r} is. Say a corner, an edge, the center, percentages like 30% 70%, or coordinates")
        return int((.5 if fx is None else fx) * (b["w"] - w)), int((.5 if fy is None else fy) * (b["h"] - h))

    async def do_move_element(self, a):
        joined = " ".join(a)
        if " --to " not in f" {joined} ":
            raise ValueError("say what to move and where: el1 --to top right")
        what, where = (s.strip() for s in f" {joined} ".split(" --to ", 1))
        e = await self._element([what])
        x, y = await self._point([where], e["w"], e["h"])
        now = await self.native.call("move", el=e["id"], x=x, y=y)
        if abs(now["x"] - x) > 2 or abs(now["y"] - y) > 2:
            raise RuntimeError(f"{e['name']} is at {now['x']},{now['y']}, not where it was sent")
        return f"moved {e['name']}"

    async def _click(self, a, right):
        if not a:
            raise ValueError("say where to click")
        try:
            e = await self._element(a)
            x, y = e["x"] + e["w"] // 2, e["y"] + e["h"] // 2
        except Refused:
            x, y = await self._point(a)
        # you always see where a click is about to land
        await self.native.call("pop", text="⭕", name="click", size=42, x=max(0, x - 42), y=max(0, y - 42), secs=0.9)
        await asyncio.sleep(0.25)
        await self.native.call("click", x=x, y=y, right=right)
        return f"{'right-clicked' if right else 'clicked'} at {x},{y}"

    async def do_click(self, a):
        return await self._click(a, False)

    async def do_right_click(self, a):
        return await self._click(a, True)

    # ── seeing ───────────────────────────────────────────────────────────────

    async def _shot(self) -> str:
        folder = path("screens")
        folder.mkdir(exist_ok=True, mode=0o700)
        shots = sorted(folder.glob("screen-*.jpg"))
        if shots and time.time() - shots[-1].stat().st_mtime < 3:
            return str(shots[-1])
        for old in shots[:-SHOTS_KEPT + 1]:
            old.unlink(missing_ok=True)
        if not (await self.native.call("perms"))["screen"]:
            await self.native.call("ask_perms", what="screen", timeout=10)
            raise Refused("Screen Recording permission is missing for the terminal app. macOS just asked for it; "
                          "allow it, then restart the terminal")
        await self.native.call("glow")          # a capture is never silent
        await asyncio.sleep(0.15)
        file = str(folder / f"screen-{now_ms()}.jpg")
        await execute("screencapture", "-x", "-m", "-t", "jpg", file, timeout=15)
        await execute("sips", "-Z", "1600", "-s", "formatOptions", "70", file, timeout=15)
        os.chmod(file, 0o600)
        return file

    async def do_screenshot(self, a):
        file = await self._shot()
        return {"text": f"this is the user's screen right now ({file})", "image": file}

    async def do_vision_ask(self, a):
        question = " ".join(a).strip()
        if not question:
            raise ValueError("what should I look for?")
        file = await self._shot()
        return {"text": f"this is the user's screen right now. Answer from it: {question}", "image": file}

    # ── apps, files, web ─────────────────────────────────────────────────────

    async def do_open_app(self, a):
        said = " ".join(a).strip()
        if not said:
            raise ValueError("which app?")
        apps = installed_apps()
        try:
            learned = json.loads(path("app-names.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            learned = {}
        found = match_app(learned.get(said.lower(), said), apps)
        sure = [n for s, n in found if s >= 0.7]
        if not found or found[0][0] < 0.99:          # not an exact app name: it may be a saved project
            from . import tools
            opened = await tools.atlas_open(said)
            if opened:
                return opened
        for name in sure[:3]:
            try:
                await execute("open", apps[name])
            except RuntimeError:
                continue
            for _ in range(12):
                running = (await self.native.call("apps"))["apps"]
                if any(r["path"] == apps[name] or r["name"].lower() == name.lower() for r in running):
                    if said.lower() != name.lower() and learned.get(said.lower()) != name:
                        learned[said.lower()] = name
                        write_private(path("app-names.json"), json.dumps(learned, ensure_ascii=False, indent=1))
                    return f"{name} is open"
                await asyncio.sleep(0.25)
            return f"{name} was started, but has not shown up yet"
        near = ", ".join(n for s, n in found[:3] if s > 0.4)
        raise ValueError(f"no app here is called {said!r}" + (f". Close names: {near}" if near else ""))

    async def do_close_app(self, a):
        said = " ".join(a).strip()
        running = {r["name"]: r for r in (await self.native.call("apps"))["apps"]}
        found = match_app(said, running)
        if not found or found[0][0] < 0.7:
            raise ValueError(f"no running app is called {said!r}")
        name = found[0][1]
        if name == "Finder" or name.lower().replace(" ", "") == os.environ.get("TERM_PROGRAM", "").lower().removesuffix(".app").replace("_", ""):
            raise Refused(f"{name} is not something I close" + ("" if name == "Finder" else ", because this conversation runs in it"))
        await execute("osascript", "-e", "on run a\ntell application (item 1 of a) to quit\nend run", name, timeout=6)
        return f"asked {name} to quit"

    async def do_open_url(self, a):
        url = a[0].strip() if a else ""
        if not re.match(r"^[a-z]+:", url) and re.match(r"^[\w-]+(\.[\w-]+)+", url):
            url = "https://" + url
        if len(a) != 1 or not re.fullmatch(r"https?://[^\s]+", url):
            raise ValueError("give one web address")
        await execute("open", url)
        return f"opened {url}"

    async def do_open_file(self, a):
        file = Path(" ".join(a).strip()).expanduser()
        if not a or not file.exists():
            raise ValueError("there is no such file")
        await execute("open", str(file.resolve()))
        return f"opened {file.name}"

    async def do_chrome_search(self, a):
        q = " ".join(a).strip()
        if not q:
            raise ValueError("search for what?")
        await execute("open", "-a", "Google Chrome", "https://www.google.com/search?q=" + urllib.parse.quote_plus(q))
        return f"searching for {q}"

    async def do_desktop_file(self, a):
        name = a[0].strip() if a else ""
        if not re.fullmatch(r"[\w .+-]{1,80}", name) or name.startswith("."):
            raise ValueError("give a plain file name")
        file = Path.home() / "Desktop" / name
        try:
            with open(file, "x", encoding="utf-8") as fh:
                fh.write(" ".join(a[1:]) + ("\n" if len(a) > 1 else ""))
        except FileExistsError:
            raise Refused(f"{name} is already on the Desktop, and I do not overwrite") from None
        return f"created {name} on the Desktop"

    async def do_show_desktop(self, a):
        apps = [r["name"] for r in (await self.native.call("apps"))["apps"] if not r["hidden"] and r["name"] != "Finder"]
        script = 'on run a\ntell application "System Events"\nrepeat with n in a\ntry\nset visible of process n to {}\nend try\nend repeat\nend tell\nend run'
        await execute("osascript", "-e", script.format("false"), *apps, timeout=15)
        try:
            before = json.loads(path("hidden-apps.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            before = []
        write_private(path("hidden-apps.json"), json.dumps(list(dict.fromkeys(before + apps)), ensure_ascii=False))
        return f"desktop shown, {len(apps)} apps hidden"

    async def do_restore_windows(self, a):
        try:
            apps = json.loads(path("hidden-apps.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return "there was nothing to bring back"
        script = 'on run a\ntell application "System Events"\nrepeat with n in a\ntry\nset visible of process n to true\nend try\nend repeat\nend tell\nend run'
        await execute("osascript", "-e", script, *apps, timeout=15)
        path("hidden-apps.json").unlink(missing_ok=True)
        return f"brought back {len(apps)} apps"

    # ── clipboard, time, reminders, sound ────────────────────────────────────

    async def do_clipboard_copy(self, a):
        text = " ".join(a)
        if not text:
            raise ValueError("copy what?")
        await execute("pbcopy", stdin=text.encode())
        return f"copied {len(text)} characters"

    do_clipboard_send = do_clipboard_copy

    async def do_clipboard_read(self, a):
        c = await self.native.call("clipboard")
        if c["secret"]:
            raise Refused("the clipboard holds something a password manager marked private")
        if c["image"]:
            return "the clipboard holds an image"
        return ("the clipboard says: " + c["text"][:2000]) if c["text"].strip() else "the clipboard is empty"

    async def do_time(self, a):
        now = datetime.datetime.now()
        return f"{now:%H:%M}, {hebrew.spoken_time(now.hour, now.minute)} ({now:%A %d.%m})"

    async def do_remind_set(self, a):
        return await asyncio.to_thread(reminders.add, a)

    async def do_remind_list(self, a):
        return await asyncio.to_thread(reminders.listing)

    async def do_remind_cancel(self, a):
        return await asyncio.to_thread(reminders.cancel, a[0] if a else "")

    async def do_spotify(self, a):
        verb = {"play": "play", "pause": "pause", "stop": "pause", "next": "next track"}.get(a[0].strip().lower() if a else "")
        if not verb:
            raise ValueError("Spotify can play, pause or go to the next song")
        await execute("osascript", "-e", f'tell application "Spotify" to {verb}')
        return f"Spotify: {verb}"

    async def do_volume(self, a):
        if not a or not re.fullmatch(r"\d{1,3}%?", a[0].strip()) or int(a[0].strip().rstrip("%")) > 100:
            raise ValueError("volume goes from 0 to 100")
        v = int(a[0].strip().rstrip("%"))
        await execute("osascript", "-e", f"set volume output volume {v}")
        return f"volume {v}"

    # ── the microphone ───────────────────────────────────────────────────────

    def _need_host(self):
        if self.host is None:
            raise Refused("no conversation is open")
        return self.host

    async def do_answer(self, a):
        return self._need_host().chosen(" ".join(a))

    async def do_soft_mute(self, a):
        await self._need_host().set_soft(True)
        return "you are no longer taking in what is said. Say nothing now"

    async def do_caps_off(self, a):
        await self._need_host().set_muted(True, "asked")
        return "the mic is closed"

    async def do_jessica_on(self, a):
        await self._need_host().set_wake(True)
        return "say Jessica to open the mic when it is closed"

    async def do_jessica_off(self, a):
        await self._need_host().set_wake(False)
        return "the wake word is off"


async def set_caps(on: bool) -> None:
    await execute(str(BIN / "caps"), "on" if on else "off", timeout=6)
