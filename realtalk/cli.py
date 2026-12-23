"""realtalk: talk to gpt-realtime-2.1 from the terminal.

  realtalk                     start talking (continues the last conversation)
  realtalk --new               start a clean conversation
  realtalk --muted             start with the mic closed
  realtalk --silent            no sound, text only on screen

While it is open, from any other terminal:
  realtalk say TEXT            read this aloud, word for word
  realtalk text TEXT           a typed turn, exactly as if spoken
  realtalk context TEXT        a fact it should know, without answering
  realtalk event TEXT          something happened; it reacts in its own words
  realtalk mute [on|off]       close or open the mic
  realtalk soft [on|off]       soft mute: it takes nothing in until you say "listen to me again"
  realtalk hold [on|off]       collect turns, answer when released
  realtalk stop | new | reconnect | camera [on|off] | status
  realtalk update [NEWS]       take in the newest code without closing anything; NEWS is shown to the user
  realtalk restart             start again in the same window, with the newest version and the same conversation
  realtalk pin TEXT | clear    a line that stays on screen
  realtalk ask QUESTION A B…   ask on screen; prints the answer chosen

Connect another agent or harness (docs/EVENTS.md):
  realtalk listen --as NAME    print everything you say, as you say it
      --wait                   print what is new and exit, for agents that wake when a command ends
      --only user,assistant,tool   --json   --from start|ID   --timeout SECONDS
  realtalk connect NAME --agent AGENT   put what you say into that agent's own conversation
  realtalk connect NAME -- COMMAND…     run COMMAND for each thing you say
  realtalk hears NAME all|asked|nothing everything you say, only tasks you hand over, or nothing
  realtalk disconnect NAME | listeners
  realtalk event --from NAME TEXT     how it answers you (context, say and ask work too)

Agents in Claude Code, Codex and others (docs/HARNESSES.md):
  realtalk agents [FILTER]            who is there
  realtalk agents send WHO TASK       give one work; the answer lands in the inbox and is read to you
  realtalk agents new TASK [--harness H] [--folder F] [--name N] [--model M] [--effort E]
  realtalk agents set WHO [--model M] [--effort E] [--name N]
  realtalk agents read WHO | inbox [WHO] | stop WHO
  realtalk report [--from NAME] [--task ID] [--details TEXT] TEXT
                                      tell the user something, by voice. Kept until heard, even if realtalk is closed. TEXT or - for stdin
  realtalk skill [install]            how an agent works well with realtalk; install puts it in every harness on this Mac
  realtalk doc PAGE.html|- NAME.docx   a Word document out of plain HTML: right to left where it should be, with links that work
  realtalk engine --profile FILE      realtalk inside another app: its own voice and ear, that app's tools, nothing shared (docs/ENGINE.md)
  realtalk graph                      everything, live, in the browser
  realtalk web open|look|read|click|type|scroll|back|show|hide|close [WHAT…]
                                      a browser out of sight, or the user's own: the same words for both (docs/WEB.md)

Any time:
  realtalk run FILE | SCRIPT | - [--background]   a script (docs/SCRIPT.md): many actions in one go. Any agent can use it
  realtalk jobs [read ID | stop ID]      what runs in the background
  realtalk macros                        the functions it has learned
  realtalk sound [at HH:MM:SS | replay FILE…]   the sound it kept, if you want that (keep_sound), to find out what went wrong
  realtalk errors [test]       what went wrong inside realtalk itself. The listener in the setting errors_to gets it by itself
  realtalk changes             what is new, version by version
  realtalk ship NEWS [--stable]   for whoever builds it: test, check, commit, tag, push, and into the open window
  realtalk asks                what was asked for, and where each thing stands
  realtalk asks add TEXT | ID done|ready|working|open [NOTE]
  realtalk ways [tidy | forget NAME]   what it has learned to do in apps, and how fast
  realtalk quick [TOOL ARGS…]  run a quick tool (alone: list them all)
  realtalk set [KEY VALUE]     change a setting (alone: show them all)
  realtalk revert KEY          put the previous value back
  realtalk history [N]         the last N turns
  realtalk doctor              check that everything it needs is in place
"""
from __future__ import annotations

import sys

if sys.argv[1:2] == ["engine"] and __name__ != "__main__":  # inside another app: a keeper that waits, before anything heavy is loaded (engine_host.py)
    from .engine_host import main as _engine
    sys.exit(_engine(sys.argv[2:]))

import argparse
import asyncio
import json
import os
import shutil
import threading
import time

from . import config, control
from .config import Settings, rows

LIVE = {"say", "text", "context", "event", "mute", "soft", "hold", "stop", "new", "reconnect", "restart", "update", "camera", "status", "pin", "clear", "ask"}


def out(answer: dict) -> int:
    print(answer.get("text", ""), file=sys.stdout if answer.get("ok") else sys.stderr)
    return 0 if answer.get("ok") else 1


def onoff(words: list[str]):
    if not words:
        return None
    if words[0] not in ("on", "off"):
        raise SystemExit("say on or off")
    return words[0] == "on"


def live(cmd: str, rest: list[str]) -> int:
    sender = ""
    if len(rest) > 1 and rest[0] == "--from":
        sender, rest = rest[1], rest[2:]
    if rest == ["-"] and cmd in ("say", "text", "context", "event", "update", "pin"):
        rest = [sys.stdin.read()]
    message: dict = {"cmd": "type" if cmd == "text" else cmd, "text": " ".join(rest), "from": sender}
    timeout = 60 if cmd in ("tidy", "update") else 20
    if cmd in ("mute", "soft", "hold", "camera"):
        message = {"cmd": cmd, "on": onoff(rest)}
    elif cmd == "ask":
        if len(rest) < 2:
            raise SystemExit("realtalk ask QUESTION ANSWER [ANSWER…]")
        message, timeout = {"cmd": "ask", "text": rest[0], "options": rest[1:], "from": sender}, 610
    try:
        answer = control.request(message, timeout)
    except (OSError, ValueError):
        print("realtalk is not open. Start it with: realtalk", file=sys.stderr)
        return 1
    if cmd == "status" and answer.get("ok"):
        answer.pop("ok")
        print("\n".join(f"{k:15} {v}" for k, v in answer.items()))
        return 0
    return out(answer)


def report(rest: list[str]) -> int:
    from .desk import Desk
    p = argparse.ArgumentParser(prog="realtalk report", add_help=False)
    p.add_argument("--from", dest="who", default="")
    p.add_argument("--task", default="")
    p.add_argument("--details", default="")
    p.add_argument("text", nargs="*")
    try:
        a = p.parse_args(rest)
        words, details = " ".join(a.text), a.details
        if "-" in (words, details):
            piped = sys.stdin.read()
            words, details = (piped if x == "-" else x for x in (words, details))
        return out({"ok": True, "text": Desk().report(words, a.who, a.task, details)})
    except ValueError as why:
        return out({"ok": False, "text": str(why)})


def browse(rest: list[str]) -> int:
    """`realtalk web …`. A page out of sight needs no realtalk; the user's own browser is read by the one that is open."""
    import asyncio
    from . import web
    p = argparse.ArgumentParser(prog="realtalk web", add_help=False)
    p.add_argument("action", nargs="?", default="look")
    p.add_argument("what", nargs="*")
    p.add_argument("--enter", action="store_true")
    p.add_argument("--session", default=os.environ.get("REALTALK_TASK", "") or "cli")
    p.add_argument("--most", type=int, default=16000)
    a = p.parse_args(rest)
    words = a.what
    args = {"target": words[0] if a.action in ("type", "write") and words else " ".join(words), "text": " ".join(words[1:]) if a.action in ("type", "write") else "", "enter": a.enter, "links": True, "most": a.most, "limit": 110}
    if a.action == "scroll":
        args.update(way=words[0] if words else "down", target="")

    def told(what):
        try:
            control.request({"cmd": "page", **what}, 2)
        except (OSError, ValueError):
            pass
    w = web.Web(a.session, told)
    try:
        if a.action in ("show", "real") or w.state()["place"] == "real" and a.action not in ("close",):
            if not control.running():
                raise web.Refused("realtalk is not open, and only realtalk can use the user's own browser")
            return out(control.request({"cmd": "web", "session": a.session, "action": a.action, "args": args}, 60))
        print(asyncio.run(w.run(a.action, **args)))
        return 0
    except (web.Refused, OSError) as why:
        print(why, file=sys.stderr)
        return 1


def sounds(rest: list[str]) -> int:
    """`realtalk sound`: what is kept, a moment of it, or the same sound through the ear as it is now."""
    from . import sound
    files = sorted(sound.folder().glob("*.wav"))
    if rest[:1] == ["at"] and len(rest) == 2:
        hit = sound.when(rest[1])
        print(f"{hit[0]} at {hit[1]:.1f} seconds" if hit else "nothing is kept of that moment")
        return 0 if hit else 1
    if rest[:1] == ["replay"]:
        chosen = [Path(f) for f in rest[1:]] or files
        print("\n".join(f"{r['file']} {r['at']:6.2f}s  {'takes it for a person' if r['open'] else 'no longer'}  {r['score']}" for r in sound.replay(chosen)) or "it takes nobody for a person in that")
        return 0
    for f in files[-20:]:
        got = sound.marks(f.name)
        print(f.name, "|", "; ".join(f"{m['at']:.1f}s {m['what']}" + (f" {m['text'][:60]!r}{' = ' + m['noise'] if m.get('noise') else ''}" if m["what"] == "heard" else "") for m in got)[:400])
    print(f"{len(files)} files, {sum(f.stat().st_size for f in files) // 1_000_000} MB" + ("" if config.Settings().keep_sound else ". Nothing new is kept: realtalk set keep_sound true"))
    return 0


def quick(rest: list[str]) -> int:
    from .quick import ACTIONS, Quick
    if not rest:
        for name, (what, args) in ACTIONS.items():
            print(f"{name:17} {what}{f'  [{args}]' if args else ''}")
        return 0
    if control.running():
        return out(control.request({"cmd": "quick", "action": rest[0], "args": rest[1:]}, 40))

    async def alone():
        from .native import Native
        native = Native()
        answer = await Quick(native, Settings()).run(rest[0], rest[1:])
        if answer.get("image"):
            answer["text"] = f"picture saved: {answer['image']}\nOpen realtalk to have it looked at."
        code = out(answer)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)      # the overlay helper finishes what it shows by itself
    asyncio.run(alone())


def listening(cmd: str, rest: list[str]) -> int:
    from . import events
    if cmd == "listeners":
        if any(r.get("agent") for r in events.listeners()):
            from .desk import Desk
            here = asyncio.run(Desk().refresh())
            events.is_open = lambda agent: agent in here and here[agent].live
        got = events.listeners()
        for r in got:
            how = "runs " + " ".join(r["command"]) if r.get("command") else f"is {r['agent']}" if r.get("agent") else "listening" if r["live"] else "away"
            print(f"{'●' if r['live'] else '○'} {r['name']:14} {how}, gets {r['gets']}, {r['waiting']} waiting" + (f", failed {r['failures']} times" if r.get("failures") else ""))
        if not got:
            print("nobody is connected. Any harness can be: realtalk listen --as NAME")
        return 0
    if cmd == "disconnect":
        if not rest:
            raise SystemExit("realtalk disconnect NAME")
        return out({"ok": True, "text": "disconnected"} if events.disconnect(rest[0]) else {"ok": False, "text": f"{rest[0]} was not connected"})
    command = []
    if "--" in rest:
        i = rest.index("--")
        rest, command = rest[:i], rest[i + 1:]
    import argparse
    p = argparse.ArgumentParser(prog=f"realtalk {cmd}", add_help=False)
    p.add_argument("name", nargs="?" if cmd == "listen" else None, default="")
    p.add_argument("--as", dest="named", default="")
    p.add_argument("--only", default="user")
    p.add_argument("--from", dest="start", default="")
    p.add_argument("--timeout", type=float, default=0)
    p.add_argument("--wait", action="store_true")
    p.add_argument("--json", action="store_true")
    p.add_argument("--agent", default="")
    a = p.parse_args(rest)
    kinds = tuple(k for k in a.only.split(",") if k)
    if set(kinds) - set(events.KINDS):
        raise SystemExit(f"--only takes: {', '.join(events.KINDS)}")
    try:
        if cmd == "listen":
            return events.listen(a.named or a.name, kinds, a.start, a.wait, a.json, a.timeout)
        agent = ""
        if a.agent:
            from .desk import Desk
            from .quick import Refused
            try:
                agent = asyncio.run(Desk().find(a.agent)).id
            except Refused as why:
                raise ValueError(str(why)) from None
        events.connect(a.name, command, kinds, agent)
    except ValueError as why:
        return out({"ok": False, "text": str(why)})
    return out({"ok": True, "text": f"connected: {a.name} gets everything you say while realtalk is open"})


async def send_errors() -> int:
    from . import events, health
    from .desk import Desk
    want = Settings().errors_to
    row = events.load(want) if want else None                  # whether it is `live` only an open realtalk knows; here the agent itself is looked at
    if not row or not row.get("agent"):
        return 1
    d = Desk()

    async def send(name: str, text: str) -> None:
        a = (await d.refresh()).get(row["agent"])
        if a is None or not a.live:
            raise RuntimeError("it is not open")
        await d.message(a, text, "an error")
    return 0 if await health.deliver_once(send, want) else 1


def agents(rest: list[str]) -> int:
    from .desk import Desk
    from .quick import Refused
    import argparse
    verb, words = (rest[0], rest[1:]) if rest and rest[0] in ("send", "new", "set", "read", "inbox", "stop") else ("list", rest)
    p = argparse.ArgumentParser(prog=f"realtalk agents {verb}")
    p.add_argument("words", nargs="*")
    for o in ("harness", "folder", "name", "model", "effort"):
        p.add_argument(f"--{o}", default="")
    a = p.parse_args(words)
    if verb in ("send", "new") and a.words[-1:] == ["-"]:
        a.words[-1] = sys.stdin.read()
    who, text = (a.words[0] if a.words else ""), " ".join(a.words[1:])
    d = Desk(lambda t, level="info": print(t, file=sys.stderr))

    async def go():
        if verb == "list":
            return (await d.listing(" ".join(a.words), 60)).replace("; ", "\n  ").replace(": ", ":\n  ", 1)
        if verb == "inbox":
            return d.inbox(who, 40).replace(" | ", "\n")
        if verb == "new":
            return await d.create(a.harness, " ".join(a.words), a.folder or os.getcwd(), a.name, a.model, a.effort)
        if not who:
            raise ValueError(f"realtalk agents {verb} WHO")
        return await {"send": lambda: d.delegate(who, text), "set": lambda: d.configure(who, a.model, a.effort, a.name), "read": lambda: d.read(who, 12), "stop": lambda: d.stop(who)}[verb]()
    try:
        return out({"ok": True, "text": asyncio.run(go())})
    except (Refused, ValueError) as why:
        return out({"ok": False, "text": str(why)})


def doctor() -> int:
    from . import auth, native
    bad = 0

    def row(ok, name, detail):
        nonlocal bad
        bad += ok is False
        print(f"{'✓' if ok else '✗' if ok is False else '·'} {name:22} {detail}")
    try:
        t = auth.token()
        row(True, "ChatGPT login", f"good for {auth.hours_left(t) / 24:.1f} more days" if auth.hours_left(t) else "found")
    except auth.LoginError as why:
        row(False, "ChatGPT login", str(why))
    row(native.built(), "macOS helpers", "built" if native.built() else "missing; realtalk builds them when it starts")
    if native.built():
        async def ask():
            n = native.Native()
            got = await n.call("perms")
            n.close()
            await n.proc.wait()
            return got
        p = asyncio.run(ask())
        row(True if p["screen"] else None, "Screen Recording", "allowed" if p["screen"] else "not allowed yet (needed to look at the screen)")
        row(True if p["accessibility"] else None, "Accessibility", "allowed" if p["accessibility"] else "not allowed yet (needed to type and click for you)")
    import sounddevice as sd
    for kind in ("input", "output"):
        try:
            row(True, f"sound {kind}", sd.query_devices(kind=kind)["name"])
        except Exception as why:
            row(False, f"sound {kind}", str(why))
    row(bool(shutil.which("ffmpeg")) or None, "ffmpeg", shutil.which("ffmpeg") or "missing (needed for the camera)")
    free = shutil.disk_usage(config.HOME.parent).free / 1e9
    row(free > 1, "free disk", f"{free:.1f} GB")
    row(None, "now running", "yes" if control.running() else "no")
    return min(bad, 1)


def start(flags: list[str]) -> int:
    unknown = set(flags) - {"--new", "--muted", "--silent"}
    if unknown:
        raise SystemExit(f"unknown option {' '.join(unknown)}; see realtalk --help")
    if control.running():
        print("realtalk is already open in another terminal. `realtalk status` shows it.", file=sys.stderr)
        return 1
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise SystemExit("realtalk needs a terminal")
    from . import auth, native, reminders
    try:
        auth.token()
        if not native.built():
            print("Building the macOS helpers, once…")
            native.build()
    except (auth.LoginError, native.NativeError) as why:
        raise SystemExit(str(why))
    reminders.ensure_daemon()
    from .engine import Engine
    from .tui import RealTalk
    from . import health
    sys.excepthook = lambda kind, why, tb: health.report(why, "the program")
    threading.excepthook = lambda a: health.report(a.exc_value, f"a thread, {a.thread.name if a.thread else ''}")
    life = config.rows("life.jsonl", 1)
    if life and life[-1]["what"] == "began" and not os.environ.get("REALTALK_TRIES"):
        health.report("the last time it ended without closing: the window was closed over it, the Mac went down, or something killed it", "the program", f"it had begun at {time.strftime('%d.%m %H:%M:%S', time.localtime(life[-1]['t'] / 1000))}")
    config.append("life.jsonl", {"t": config.now_ms(), "what": "began", "pid": os.getpid()})
    app = RealTalk(Engine(muted="--muted" in flags, silent="--silent" in flags, fresh="--new" in flags))
    began, how = time.monotonic(), "again"
    try:
        how = app.run()
    except Exception as why:                                       # it went down whole: it comes back by itself, with the same conversation
        health.report(why, "the program", healed="I started again")
    again = how in ("restart", "again")
    config.append("life.jsonl", {"t": config.now_ms(), "what": "ended", "how": str(how or app.how or "closed")})
    if how == "again":
        tries = int(os.environ.get("REALTALK_TRIES", "0")) + 1 if time.monotonic() - began < 60 else 1
        os.environ["REALTALK_TRIES"] = str(tries)
        if tries > 4:                                              # not for ever: something is really wrong
            print("realtalk went down five times in a row. What happened: realtalk errors", file=sys.stderr)
            again = False
    config.path("run.sock").unlink(missing_ok=True)
    if app.engine.gated and not again:                    # nobody is listening any more, so the light goes off
        import subprocess
        from .engine import caps_is_on
        if caps_is_on():
            subprocess.run([str(config.ROOT / "native/bin/caps"), "off"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=6)
    sys.stdout.flush()
    if again:
        keep = [f for f in flags if f == "--silent"] + (["--muted"] if app.engine.muted else [])
        os.execv(sys.executable, [sys.executable, "-m", "realtalk.cli", *keep])
    os._exit(app.return_code or 0)          # nothing may keep the mic open once the screen is gone


def main() -> None:
    argv = sys.argv[1:]
    cmd, rest = (argv[0], argv[1:]) if argv else ("", [])
    if cmd == "engine":                                    # first of all: it is meant to cost nothing (engine_host.py)
        from .engine_host import main as engine_host
        code = engine_host(rest)
    elif cmd in ("-h", "--help", "help"):
        print(__doc__.strip())
        code = 0
    elif not cmd or cmd.startswith("--"):
        code = start(argv)
    elif cmd in LIVE:
        code = live(cmd, rest)
    elif cmd == "ways":
        from . import ways
        every = ways.load()
        if rest[:1] == ["tidy"]:
            code = live("tidy", [])
        elif rest[:1] == ["forget"] and len(rest) > 1:
            code = 0 if every.pop(rest[1], None) else 1
            ways.save(every)
        else:
            for w in every.values():
                print(f"{w['name']}({', '.join(w['params'])})  {w['app']}: {w['about']}\n    {len(w['steps'])} steps, {w.get('uses', 0)} uses" + (f", best {w['best']}s" if w.get("best") else "") + (f", the first time took {w['first']['secs']}s and {w['first']['tried']} tries" if w.get("first") else ""))
            if not every:
                print("nothing learned yet")
            code = 0
    elif cmd == "changes":
        from . import changes
        print("\n".join(f"{r['version']:5} {time.strftime('%d.%m %H:%M', time.localtime(r['t'] / 1000))}  {r['text']}" for r in changes.load()))
        code = 0
    elif cmd == "errors":
        from . import health
        if rest[:1] == ["test"]:
            code = out(control.request({"cmd": "error_test"}, 10)) if control.running() else 1
        elif rest[:1] == ["send"]:                          # from an engine inside an app; an open realtalk does it itself
            code = 0 if control.running() else asyncio.run(send_errors())
        else:
            print(health.lines())
            code = 0
    elif cmd == "web":
        code = browse(rest)
    elif cmd == "ship":
        from . import ship
        code = ship.ship(rest)
    elif cmd == "sound":
        code = sounds(rest)
    elif cmd == "doc":
        from . import doc
        if len(rest) != 2:
            raise SystemExit("realtalk doc PAGE.html|- NAME.docx")
        try:
            page = sys.stdin.read() if rest[0] == "-" else open(os.path.expanduser(rest[0]), encoding="utf-8").read()
            print(doc.make(page, rest[1]))
            code = 0
        except (OSError, ValueError) as why:
            print(why, file=sys.stderr)
            code = 1
    elif cmd in ("run", "jobs"):
        back = "--background" in rest
        rest = [r for r in rest if r != "--background"]
        if cmd == "run":
            text, given = "", " ".join(rest)
            if rest == ["-"]:
                text = sys.stdin.read()
            elif os.path.isfile(os.path.expanduser(given)):
                with open(os.path.expanduser(given), encoding="utf-8") as f:
                    text = f.read()
            elif given.endswith((".py", ".txt")) or given.startswith(("/", "~", "./")):
                print(f"there is no file {given}", file=sys.stderr)
                sys.exit(1)
            else:
                text = given                               # the script itself, not a file with one
            message = {"cmd": "tool", "name": "script", "args": {"code": text, "background": back, "name": os.path.basename(given) if text and text != given and rest != ["-"] else ""}}
        else:
            message = {"cmd": "tool", "name": "jobs", "args": {"action": rest[0] if rest else "list", "which": " ".join(rest[1:])}}
        if control.running():
            code = out(control.request(message, 180))
        else:
            print("realtalk is not open. Start it with: realtalk", file=sys.stderr)
            code = 1
    elif cmd == "macros":
        print(config.path("macros.py").read_text(encoding="utf-8") if config.path("macros.py").exists() else "nothing learned yet")
        code = 0
    elif cmd == "asks":
        from . import asks
        try:
            if rest[:1] == ["add"]:
                asks.put(None, text=" ".join(rest[1:]))
            elif rest:
                asks.put(int(rest[0]), rest[1] if len(rest) > 1 else "", " ".join(rest[2:]) if len(rest) > 2 else None)
            print(asks.lines())
            code = 0
        except ValueError as why:
            code = out({"ok": False, "text": str(why)})
    elif cmd == "agents":
        code = agents(rest)
    elif cmd == "hears":
        from . import events
        try:
            code = out({"ok": True, "text": events.hears(rest[0].lower(), rest[1])} if len(rest) == 2 else {"ok": False, "text": "realtalk hears NAME all|asked|nothing"})
        except ValueError as why:
            code = out({"ok": False, "text": str(why)})
    elif cmd in ("report", "reply"):
        code = report(["--task", *rest] if cmd == "reply" else rest)
    elif cmd == "skill":
        from . import skill
        code = skill.install() if rest[:1] == ["install"] else skill.show()
    elif cmd == "graph":
        import subprocess
        code = 1
        if control.running():
            code = subprocess.run(["open", json.loads(config.path("view.json").read_text())["url"]]).returncode
        else:
            print("the graph shows realtalk while it is open. Start it with: realtalk", file=sys.stderr)
    elif cmd == "_task":
        from .desk import work
        code = asyncio.run(work(rest[0]))
    elif cmd in ("listen", "listeners", "connect", "disconnect"):
        code = listening(cmd, rest)
    elif cmd == "quick":
        code = quick(rest)
    elif cmd in ("set", "revert"):
        code = change(cmd, rest)
    elif cmd == "history":
        n = int(rest[0]) if rest and rest[0].isdigit() else 20
        for r in [r for r in rows("history.jsonl", n * 2 + 20) if r["who"] != "new"][-n:]:
            print(f"{time.strftime('%d.%m %H:%M', time.localtime(r['t'] / 1000))}  {({'user': 'you', 'reply': 'talk'}).get(r['who'], r['who']):5} {r['text']}")
        code = 0
    elif cmd == "doctor":
        code = doctor()
    elif cmd == "_reminders":
        from .reminders import daemon
        code = daemon()
    else:
        print(f"no command called {cmd!r}\n\n{__doc__.strip()}", file=sys.stderr)
        code = 2
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)          # the overlay helper outlives us on purpose, until what it shows has faded


def change(cmd: str, rest: list[str]) -> int:
    settings = Settings()
    if cmd == "set" and not rest:
        for k, v in settings.values.items():
            was = f"   (was {settings.previous[k]})" if k in settings.previous else ""
            print(f"{k:19} {json.dumps(v, ensure_ascii=False)}{was}")
        return 0
    if (cmd == "set" and len(rest) < 2) or not rest:
        raise SystemExit("realtalk set KEY VALUE" if cmd == "set" else "realtalk revert KEY")
    if control.running():
        return out(control.request({"cmd": cmd, "key": rest[0], "value": " ".join(rest[1:])}))
    try:
        value = settings.set(rest[0], " ".join(rest[1:])) if cmd == "set" else settings.revert(rest[0])
    except ValueError as why:
        return out({"ok": False, "text": str(why)})
    return out({"ok": True, "text": f"{rest[0]}: {value}"})


if __name__ == "__main__":
    main()
