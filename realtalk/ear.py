"""Who has the microphone. Two realtalks that hear the same room would both answer, so exactly one on this Mac listens at a time.

Everybody who wants it leaves a claim: one small file each, in a folder they all share, held locked for as long as they live. The newest claim has the
ear, because it is what the user opened or touched last; when it goes, the one before it has it again. Whoever dies, also from `kill -9`, loses the lock with its last breath, and the next look finds that out. No server, and nothing in it that anybody said.
"""
from __future__ import annotations

import fcntl
import json
import os
import time
from pathlib import Path


def folder() -> Path:
    """The same for all of them, whatever home each one has for itself."""
    d = Path(os.environ.get("REALTALK_SHARED") or os.path.join(os.environ.get("REALTALK_HOME") or os.path.expanduser("~/.realtalk"), "ear"))
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


class Ear:
    def __init__(self, name: str, main: bool = False):
        self.name, self.main, self.fd, self.file = name[:60], main, None, None
        self.since = 0.0

    def take(self, since: float = 0, **facts) -> None:
        """Ask for it. Whoever had it is on hold until we let go. `since`: when the user asked for it, if that was not now."""
        if self.fd is None:
            self.file = folder() / f"{os.getpid()}-{id(self) & 0xffff:x}.json"
            self.fd = os.open(self.file, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
            fcntl.flock(self.fd, fcntl.LOCK_EX)
        self.since = since or time.time()
        self.row = {"name": self.name, "pid": os.getpid(), "since": self.since, "main": self.main, **facts}
        data = json.dumps(self.row, ensure_ascii=False).encode()
        os.pwrite(self.fd, data + b" " * 8, 0)
        os.ftruncate(self.fd, len(data))

    def leave(self) -> None:
        if self.fd is not None:
            self.file.unlink(missing_ok=True)
            os.close(self.fd)
            self.fd = self.file = None

    def claims(self) -> tuple[list[dict], list[dict]]:
        """(the living, those who died without letting go). A dead one is seen once, and its claim taken away."""
        living, dead = [], []
        for f in folder().glob("*.json"):
            mine = f == self.file
            try:
                fd = self.fd if mine else os.open(f, os.O_RDWR | os.O_CLOEXEC)
            except OSError:
                continue
            try:
                try:
                    row = json.loads(os.pread(fd, 2000, 0).decode("utf-8", "replace").strip() or "{}")
                except ValueError:
                    row = {}                                    # it is being written this very moment
                if not mine:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)       # nobody holds it any more
                        f.unlink(missing_ok=True)
                        if row:
                            dead.append(row)
                        continue
                    except OSError:
                        pass
                if row:
                    living.append({**row, "mine": mine})
            finally:
                if not mine:
                    os.close(fd)
        return living, dead

    def look(self) -> tuple[dict | None, list[dict]]:
        """(who has it, those who were found dead)."""
        living, dead = self.claims()
        return max(living, key=lambda r: r.get("since", 0), default=None), dead
