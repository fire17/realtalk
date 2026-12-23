"""What was said, for anyone who wants it. The contract is docs/EVENTS.md; nothing here knows who is listening.

Every finished turn becomes one JSON line in ~/.realtalk/events.jsonl, numbered without gaps. A listener is just a
name with a bookmark: it gets every event once, in order, and carries on where it stopped after a restart.

What a listener gets is the user's choice, like a mute switch: `all` (everything said), `asked` (only tasks given to it)
or `nothing`. It is decided at the moment something is said and written into the event, so words said while a listener
was switched off never reach it later.
"""
from __future__ import annotations

import asyncio
import contextlib
import fcntl
import json
import os
import re
import shutil
import sys
import time

from . import trace
from .config import now_ms, path, write_private

VERSION = 1
KEEP = ("is_open",)
KINDS = ("user", "assistant", "tool", "state")
GETS = ("all", "asked", "nothing")
NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,39}", re.I)


@contextlib.contextmanager
def _locked(name: str):
    with open(path(name), "a+", encoding="utf-8", errors="replace") as fh:
        os.chmod(fh.name, 0o600)
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield fh


def _last_id(fh) -> int:
    """In bytes, and only whole lines: a place in the middle of the file can be the middle of a letter."""
    raw = fh.buffer
    size, take = raw.seek(0, 2), 65536
    while True:
        raw.seek(max(0, size - take))
        lines = raw.read().split(b"\n")
        for line in reversed(lines if take >= size else lines[1:]):
            try:
                return json.loads(line.decode("utf-8"))["id"]
            except (ValueError, KeyError, TypeError):
                continue
        if take >= size:
            return 0
        take *= 8


def publish(kind: str, text: str, to: list[str] | None = None, **more) -> dict:
    if to is None:
        from .hearing import about_us
        ours = kind == "user" and about_us(text)           # about realtalk, or to its lab: whoever repairs it gets that, also when they get nothing else
        to = [r["name"] for r in _rows() if r.get("gets", "all") == "all" or ours and r["name"] == repairer() and r.get("gets") == "asked"]
    with _locked("events.jsonl") as fh:
        event = {"v": VERSION, "id": _last_id(fh) + 1, "t": now_ms(), "from": "realtalk", "kind": kind, "text": text, "to": to, **more}
        raw = fh.buffer
        size = raw.seek(0, 2)
        if size:
            raw.seek(size - 1)
            broken = raw.read(1) != b"\n"              # it ended in the middle of a line once: start a new one
        fh.seek(0, 2)
        fh.write(("\n" if size and broken else "") + json.dumps(event, ensure_ascii=False) + "\n")
    trace.flow(trace.here.get(), "memory:events.jsonl", "published", text)
    return event


def after(cursor: int, kinds=None, name: str = "") -> list[dict]:
    """Events past the bookmark. For a named listener: of the kinds it wants, and addressed to it."""
    out = []
    try:
        with open(path("events.jsonl"), encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e["id"] > cursor and (not kinds or e["kind"] in kinds or name and e["kind"] in ("task", "hears")) and (not name or name in e.get("to", [name])):
                    out.append(e)
    except FileNotFoundError:
        pass
    return out


def newest() -> int:
    with _locked("events.jsonl") as fh:
        return _last_id(fh)


# ── listeners ────────────────────────────────────────────────────────────────

def _check(name: str) -> str:
    if not NAME.fullmatch(name):
        raise ValueError("a listener's name is letters, digits, dots and dashes")
    return name.lower()


def listener_file(name: str):
    folder = path("listeners")
    folder.mkdir(exist_ok=True, mode=0o700)
    return folder / f"{_check(name)}.json"


def load(name: str) -> dict:
    try:
        return json.loads(listener_file(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(name: str, **changes) -> dict:
    row = {"name": _check(name), "cursor": 0, "kinds": ["user"], "gets": "all", **load(name), **changes}
    write_private(listener_file(name), json.dumps(row, ensure_ascii=False))
    return row


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def _rows() -> list[dict]:
    folder = path("listeners")
    return [r for r in (load(f.stem) for f in sorted(folder.glob("*.json"))) if r] if folder.exists() else []


is_open = lambda agent: False                # set by realtalk while it runs: whether an agent can take a message now


def listeners() -> list[dict]:
    """Everyone who has connected. `live` means it would get your next sentence right now."""
    out = []
    for row in _rows():
        # one that waits, returns and is started again counts as live between two waits
        live = _alive(row.get("pid")) or bool(row.get("command")) or bool(row.get("agent")) and is_open(row["agent"]) or now_ms() - row.get("seen", 0) < 90_000 and row.get("mode") == "wait"
        out.append({**row, "gets": row.get("gets", "all"), "live": live, "waiting": len(after(row["cursor"], row["kinds"], row["name"]))})
    return out


def repairer() -> str:
    """The listener that repairs realtalk."""
    from .config import Settings
    return Settings().errors_to


def hears(name: str, gets: str) -> str:
    if gets not in GETS:
        raise ValueError(f"choose one of: {', '.join(GETS)}")
    if not load(name):
        raise ValueError(f"nobody called {name} is connected")
    was = load(name).get("gets", "all")
    save(name, gets=gets)
    if gets != was:                                        # once one key took the lab's ears away, and it went on telling the user that it heard them
        publish("hears", {"all": "From now on you get everything the user says again.", "asked": "The user switched it: from now on you get only what they hand to you, and what is about realtalk itself. You do NOT hear the rest. Never tell them that you do.",
                          "nothing": "The user switched it: from now on you get nothing they say. Never tell them that you hear them."}[gets], to=[name])
    return {"all": f"{name} hears everything you say", "asked": f"{name} hears only what you hand to it", "nothing": f"{name} hears nothing"}[gets]


def show(e: dict, as_json: bool) -> str:
    if as_json:
        return json.dumps(e, ensure_ascii=False)
    stamp = time.strftime("%H:%M:%S", time.localtime(e["t"] / 1000))
    return f"[realtalk {e['id']} {stamp}] {e['kind']}{' ' + e['task'] if e.get('task') else ''}: {' '.join(e['text'].split())}"


def listen(name: str = "", kinds=("user",), start: str = "", wait: bool = False, as_json: bool = False, timeout: float = 0) -> int:
    """Print events as they happen. With a name, nothing said while it was away is lost."""
    known = load(name) if name else {}
    if start == "start":
        cursor = 0
    elif start.isdigit():
        cursor = int(start)
    else:
        cursor = known.get("cursor", newest())
    lock = None
    if name:
        lock = open(listener_file(name).with_suffix(".lock"), "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print(f"{name} is already listening in another process", file=sys.stderr)
            return 1
        save(name, cursor=cursor, kinds=list(kinds), pid=os.getpid(), mode="wait" if wait else "stream", seen=now_ms(), command=None, agent=None)
    until = time.monotonic() + timeout if timeout else None
    file, seen = path("events.jsonl"), None
    try:
        while True:
            stat = file.stat() if file.exists() else None
            stamp = (stat.st_size, stat.st_mtime_ns) if stat else None
            if stamp != seen:
                seen = stamp
                got = after(cursor, kinds, name.lower())
                for e in got:
                    print(show(e, as_json), flush=True)
                    cursor = e["id"]
                    if name:                       # the bookmark moves only after the line is out
                        save(name, cursor=cursor, seen=now_ms())
                if got and wait:
                    return 0
            if until and time.monotonic() > until:
                return 3
            if os.getppid() == 1:                  # whoever started us is gone
                return 0
            time.sleep(0.15)
    except (KeyboardInterrupt, BrokenPipeError):
        return 0
    finally:
        if name:
            save(name, pid=None, seen=now_ms())
            lock.close()


def connect(name: str, command: list[str] | None = None, kinds=("user",), agent: str = "") -> dict:
    """realtalk delivers by itself: to an agent's own conversation, or by running `command` with the event on its stdin."""
    if command:
        if not shutil.which(command[0]):
            raise ValueError(f"there is no command {command[0]!r}")
        command = [shutil.which(command[0]), *command[1:]]
    elif not agent:
        raise ValueError("say what to connect: an agent, or a command after --")
    return save(name, cursor=load(name).get("cursor", newest()), kinds=list(kinds), command=command or None, agent=agent or None, pid=None, mode="push", failures=0)


def disconnect(name: str) -> bool:
    file = listener_file(name)
    was = file.exists()
    file.unlink(missing_ok=True)
    file.with_suffix(".lock").unlink(missing_ok=True)
    return was


async def _by_command(row: dict, batch: list[dict]) -> int:
    e = batch[0]
    p = await asyncio.create_subprocess_exec(*row["command"], stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
                                             env={**os.environ, "REALTALK_EVENT_ID": str(e["id"]), "REALTALK_TEXT": e["text"]})
    _, err = await asyncio.wait_for(p.communicate((json.dumps(e, ensure_ascii=False) + "\n").encode()), 30)
    if p.returncode:
        raise RuntimeError(err.decode(errors="replace").strip()[-150:] or f"it ended with code {p.returncode}")
    return e["id"]


async def deliver_forever(note=lambda text, level="info": None, to_agent=None) -> None:
    """Runs inside realtalk: pushes events to every connection it has to deliver to, in order, until each is taken.
    `to_agent(agent id, listener, events)` hands several at once to an agent, so a few quick sentences are one message."""
    retry: dict[str, float] = {}
    while True:
        await asyncio.sleep(0.25)
        for row in listeners():
            name = row["name"]
            if not (row.get("command") or row.get("agent")) or not row["waiting"] or retry.get(name, 0) > time.monotonic():
                continue
            batch = after(row["cursor"], row["kinds"], name)
            try:
                if row.get("command"):
                    for e in batch:
                        save(name, cursor=await _by_command(row, [e]), seen=now_ms(), failures=0)
                elif to_agent and now_ms() - batch[-1]["t"] > 900:          # a breath after the last word
                    await to_agent(row["agent"], name, batch)
                    save(name, cursor=batch[-1]["id"], seen=now_ms(), failures=0)
            except Exception as why:
                n = load(name).get("failures", 0) + 1
                save(name, failures=n)
                if n == 1:
                    note(f"{name} is not reachable ({why}); what you say is kept for it", "warn")
                retry[name] = time.monotonic() + min(60, 2 ** n)
                trace.flow("realtalk", f"listener:{name}", "not delivered", str(why), ok=False)
            else:
                if load(name).get("cursor") != row["cursor"]:
                    for e in batch:
                        trace.flow("realtalk", f"listener:{name}", "your words" if e["kind"] == "user" else e["kind"], e["text"])
