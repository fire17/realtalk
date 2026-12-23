"""Reminders: stored in ~/.realtalk/reminders.json, delivered once by a small background process.

The process starts when something is pending and leaves when nothing is, so reminders still arrive after you close
realtalk. They do not survive a reboot by themselves: the next launch picks them up again.
"""
from __future__ import annotations

import fcntl
import json
import random
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta

from . import when
from .config import path, write_private

LATE = timedelta(minutes=30)


class _Store:
    def __enter__(self):
        self.lock = open(path("reminders.lock"), "w")
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        try:
            self.rows = json.loads(path("reminders.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.rows = []
        return self.rows

    def __exit__(self, kind, *_):
        if kind is None:
            write_private(path("reminders.json"), json.dumps(self.rows, ensure_ascii=False, indent=1))
        self.lock.close()


def pending(rows) -> list[dict]:
    return sorted((r for r in rows if r["status"] == "pending"), key=lambda r: datetime.fromisoformat(r["at"]))


def add(words: list[str]) -> str:
    """Either [when, what…] or one whole sentence holding both."""
    words = [w for w in words if w.strip()]
    if not words:
        raise ValueError("say when and what, for example: in 20 minutes, take the cake out")
    got = text = None
    if len(words) >= 2:
        try:
            got, text = when.parse_when(words[0]), " ".join(words[1:])
        except when.Unparsed:
            pass
    if got is None:
        try:
            got = when.parse_when(" ".join(words), strict_number=True)
        except when.Unparsed as why:
            raise ValueError(f"I could not tell the time from that, so nothing was saved ({why})") from None
        text = got["rest"]
    if not text:
        raise ValueError("I have the time but not what to remind you about, so nothing was saved")
    with _Store() as rows:
        taken = {r["id"] for r in rows}
        rid = next(i for i in iter(lambda: "".join(random.choices("abcdefghjkmnpqrstuvwxyz23456789", k=4)), None) if i not in taken)
        rows.append({"id": rid, "at": got["at"].isoformat(timespec="seconds"), "text": text, "recur": got["recur"], "status": "pending"})
    ensure_daemon()
    return (f"reminder {rid}: {text}, {when.human_when(got['at'])}" + (f", repeats {got['recur']}" if got["recur"] else "")
            + (f" ({got['note']})" if got["note"] else ""))


def listing() -> str:
    with _Store() as rows:
        live = pending(rows)
    return " · ".join(f"{r['id']}: {r['text']}, {when.human_when(datetime.fromisoformat(r['at']))}" + (f" ({r['recur']})" if r["recur"] else "")
                      for r in live) or "no reminders"


def cancel(rid: str) -> str:
    rid = rid.strip().lstrip("#")
    with _Store() as rows:
        for r in rows:
            if r["id"] == rid and r["status"] == "pending":
                r["status"] = "cancelled"
                return f"cancelled: {r['text']}"
    raise ValueError(f"no pending reminder {rid}")


def claim_due(now: datetime | None = None) -> list[tuple[dict, bool]]:
    """Take everything due. It is marked before it is delivered, so nothing is ever delivered twice."""
    now, out = now or when.now_tz(), []
    with _Store() as rows:
        for r in pending(rows):
            at = datetime.fromisoformat(r["at"])
            if at > now:
                break
            out.append((dict(r), now - at > LATE))
            if r["recur"]:
                while at <= now:
                    at = when._advance(at, r["recur"])
                r["at"] = at.isoformat(timespec="seconds")
            else:
                r["status"] = "delivered"
    return out


def deliver(row: dict, late: bool) -> None:
    text = ("Missed while the Mac was off: " if late else "") + row["text"]
    from .config import ROOT
    try:       # on screen
        helper = subprocess.Popen([str(ROOT / "native/bin/rtnative")], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        helper.stdin.write((json.dumps({"id": 1, "op": "text", "text": "⏰ " + text, "secs": 12, "typed": False}) + "\n").encode())
        helper.stdin.close()
    except OSError:
        pass
    # the text travels as an argument, never inside the script
    subprocess.Popen(["osascript", "-e", 'on run a\ndisplay notification (item 1 of a) with title "⏰ realtalk" sound name "Glass"\nend run', text],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:       # and by voice, if a conversation is open
        from .control import request
        request({"cmd": "event", "text": f"A reminder the user set is due now. Tell them: {text}"}, timeout=3)
    except (OSError, socket.timeout, ValueError):
        pass


def daemon() -> int:
    lock = open(path("reminders-daemon.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0
    while True:
        for row, late in claim_due():
            deliver(row, late)
        with _Store() as rows:
            if not pending(rows):
                return 0
        time.sleep(2)


def ensure_daemon() -> None:
    with _Store() as rows:
        if not pending(rows):
            return
    subprocess.Popen([sys.executable, "-m", "realtalk.cli", "_reminders"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
