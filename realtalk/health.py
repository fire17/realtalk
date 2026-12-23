"""Nothing that goes wrong may stop realtalk, and nothing that goes wrong stays unknown.

`report(error, where)` writes it down (errors.jsonl), with the place in our code and what was going on. The same error
again only counts up. Whoever repairs realtalk, the listener named in the setting `errors_to`, gets it by itself, in its
own conversation, once: with the traceback, and how to push the repair into the running program. If nobody can take it
now, it waits, also over a restart. `guard` runs something for ever and starts it again if it dies.
"""
from __future__ import annotations

import asyncio
import collections
import hashlib
import json
import threading
import time
import traceback
from pathlib import Path

from .config import append, now_ms, path, rows, write_private

HERE = Path(__file__).parent
KEEP = ("seen", "note", "recent")
AGAIN = 30 * 60                                    # the same error is sent again after this long, if it still happens
seen: dict[str, dict] = {}                         # signature → {count, first, last, sent}
recent: collections.deque = collections.deque(maxlen=200)
note = lambda text, level="error": None            # realtalk puts its own here: a line on the screen
_lock = threading.RLock()


def place(error: BaseException) -> str:
    """The last line of ours it went through."""
    ours = [f for f in traceback.extract_tb(error.__traceback__) if HERE in Path(f.filename).parents]
    f = (ours or traceback.extract_tb(error.__traceback__) or [None])[-1]
    return f"{Path(f.filename).name}:{f.lineno} {f.name}" if f else "nowhere"


def report(error: BaseException | str, where: str, about: object = "", healed: str = "") -> str:
    """Never raises. Returns the number of this error."""
    try:
        at = place(error) if isinstance(error, BaseException) else where
        what = f"{type(error).__name__}: {error}" if isinstance(error, BaseException) else str(error)
        sign = hashlib.sha1(f"{type(error).__name__}|{at.split(':')[0]}|{at.split(' ')[-1]}|{where}".encode()).hexdigest()[:8]
        trace = "".join(traceback.format_exception(error))[-5000:] if isinstance(error, BaseException) else ""
        with _lock:
            row = seen.setdefault(sign, {"id": sign, "count": 0, "first": now_ms(), "sent": 0, "shown": 0})
            row.update(count=row["count"] + 1, last=now_ms(), what=what[:600], where=where, at=at, about=str(about)[:1500], healed=healed, trace=trace)
            recent.append(time.time())
            if row["count"] in (1, 2, 5, 10, 50) or row["count"] % 100 == 0:
                append("errors.jsonl", {k: v for k, v in row.items() if k not in ("sent", "shown")} | {"t": now_ms()})
            show = now_ms() - row["shown"] > 600_000
            if show:
                row["shown"] = now_ms()
        if show and where != "a test":
            note(f"something went wrong in {where} ({what[:140]}). {healed or 'I go on'}; it is reported by itself", "error")
        return sign
    except Exception:
        return ""


def safe(what, *args, where: str = "", **kw):
    """Call it; if it fails, that is reported and None comes back. For everything a conversation can do without."""
    try:
        return what(*args, **kw)
    except Exception as why:
        report(why, where or getattr(what, "__name__", "something"), args[:2])
        return None


async def guard(name: str, make, closing=lambda: False) -> None:
    """Keep something running. It is started again when it fails, at once the first time, then ever more slowly."""
    wait = 0.2
    while not closing():
        began = time.monotonic()
        try:
            await make()
            return                                 # it ended by itself, as it wanted
        except asyncio.CancelledError:
            raise
        except Exception as why:
            wait = 0.2 if time.monotonic() - began > 60 else min(30, wait * 2)
            report(why, name, healed="I started it again")
            await asyncio.sleep(wait)


# ── to whoever repairs it ────────────────────────────────────────────────────

def letter(row: dict) -> str:
    times = f", {row['count']} times" if row["count"] > 1 else ""
    return (f"[realtalk error {row['id']}] Something went wrong inside realtalk by itself{times}. The user did not ask for this message; they want errors repaired without asking.\n"
            f"Where: {row['where']}, {row['at']}\nWhat: {row['what']}\n" + (f"With: {row['about']}\n" if row.get("about") else "") + (f"Meanwhile: {row['healed']}\n" if row.get("healed") else "") +
            (f"\n{row['trace']}\n" if row.get("trace") else "") +
            f"\nThe code is in {HERE.parent}. Find the cause, cover it with a test, then send it out: realtalk ship \"what is repaired, in one sentence\". That runs all the tests, and puts it into the running program and into every app. All errors: realtalk errors.")


def _from_apps(was: float) -> float:
    """What engines inside other apps wrote into the same list (engine_host.tell_lab). They are other processes, so it is read, when it changed."""
    try:
        at = path("errors.jsonl").stat().st_mtime
    except OSError:
        return was
    if at != was:
        for r in rows("errors.jsonl", 60):
            s = seen.get(r.get("id"))
            if r.get("app") and now_ms() - r["t"] < 86_400_000 and (s is None or r["t"] > s["last"]):
                seen[r["id"]] = {**r, "count": (s or {}).get("count", 0) + 1, "sent": (s or {}).get("sent", 0), "shown": r["t"]}
    return at


def _sent_before() -> None:
    try:
        for sign, sent in json.loads(path("errors-sent.json").read_text(encoding="utf-8")).items():
            seen.setdefault(sign, {"id": sign, "count": 0, "first": sent, "shown": 0, "last": 0})["sent"] = sent
    except (OSError, ValueError):
        pass


async def _round(send, name: str) -> bool:
    for row in [r for r in list(seen.values()) if r["last"] > r["sent"] and now_ms() - r["sent"] > AGAIN * 1000 and r.get("what")][:3]:
        try:
            await send(name, letter(row))
        except Exception:
            return False                           # it cannot take it now; nothing is lost
        row["sent"] = now_ms()
        write_private(path("errors-sent.json"), json.dumps({k: v["sent"] for k, v in seen.items() if v["sent"]}))
    return True


async def deliver_once(send, name: str) -> bool:
    """For an engine inside an app, while the main realtalk is closed."""
    _sent_before()
    _from_apps(0)
    return await _round(send, name) if name else False


async def deliver(send, to=lambda: "") -> None:
    """Goes round while realtalk is open. `send(name, text)` puts it into that listener's own conversation, or raises."""
    _sent_before()
    for r in rows("errors.jsonl", 40):             # what was not sent before the last end
        s = seen.get(r["id"])
        if (s is None or not s["sent"]) and now_ms() - r["t"] < 86_400_000:
            seen[r["id"]] = {**r, "sent": 0, "shown": r["t"]}
    looked = 0.0
    while True:
        await asyncio.sleep(1.5)
        looked = _from_apps(looked)
        name = to()
        if name and not await _round(send, name):
            await asyncio.sleep(20)


def lines(last: int = 20) -> str:
    out = {}
    for r in rows("errors.jsonl"):
        out[r["id"]] = r
    return "\n".join(f"{time.strftime('%d.%m %H:%M', time.localtime(r['t'] / 1000))}  {r['id']}  ×{r['count']}  {r['where']}, {r['at']}: {r['what'][:200]}" for r in list(out.values())[-last:]) or "no errors"
