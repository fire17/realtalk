"""What realtalk needs from a harness. This is the whole contract: docs/HARNESSES.md explains it, desk.py uses it.

Only `list` and `start` are really needed. Everything else has a sensible default, so a new harness can begin small.
"""
from __future__ import annotations

import abc
import asyncio
import dataclasses
import json
import os
import shutil
import signal
import time
from pathlib import Path

WORKING, IDLE, WAITING, RESTING = "working", "idle", "waiting", "resting"      # waiting = it needs its user; resting = closed, can be continued


class Unreachable(Exception):
    """This agent cannot take a message that way. The text says why, in words fit to be spoken."""


@dataclasses.dataclass
class Agent:
    harness: str
    native: str                       # the harness's own id for it
    name: str = ""
    folder: str = ""
    state: str = RESTING
    model: str = ""
    effort: str = ""
    parent: str = ""                  # id of the agent that started it
    updated: float = 0.0
    live: bool = False                # open somewhere right now, so it can be handed a message
    extra: dict = dataclasses.field(default_factory=dict)

    @property
    def id(self) -> str:
        return f"{self.harness}:{self.native}"


@dataclasses.dataclass
class Step:
    """Something that happened during a headless run: id | step | text | done | failed."""
    kind: str
    text: str = ""
    data: dict = dataclasses.field(default_factory=dict)


class Harness(abc.ABC):
    name = ""
    label = ""
    efforts: tuple = ()
    default_model = ""
    default_effort = ""
    skills = ""                       # the folder this harness reads skills from, if it has one
    session_env = ""                  # the variable that tells a program run by one of its agents which agent that is

    @abc.abstractmethod
    def installed(self) -> bool: ...

    @abc.abstractmethod
    async def list(self) -> list[Agent]:
        """Every agent worth showing, live ones first. Cheap: it is called every few seconds."""

    @abc.abstractmethod
    def start(self, prompt: str, folder: str, *, resume: str = "", model: str = "", effort: str = "", name: str = ""):
        """Run one turn without a window. An async generator of Steps, ending with done (the answer) or failed."""

    async def send(self, agent: Agent, text: str) -> None:
        """Hand a message to a live agent, as another agent would. Returns only once it was taken."""
        raise Unreachable(f"{self.label} has no way to reach an open session")

    async def read(self, agent: Agent, last: int = 10) -> list[dict]:
        """Its latest turns, oldest first: {who: user|assistant, text, t}."""
        return []

    async def since(self, agent: Agent, t: float) -> list[dict]:
        """Everything said from the moment `t` on, however much it is. If the harness knows where a turn ended, each assistant entry also
        has `end`: true for the last words of a turn, false for something said on the way."""
        return await self.read(agent, 400)

    async def models(self) -> list[str]:
        return []

    def check(self, model: str, effort: str) -> None:
        if effort and self.efforts and effort not in self.efforts:
            raise ValueError(f"{self.label} efforts are: {', '.join(self.efforts)}")


def which(name: str) -> str:
    """Programs started from an app often have a bare PATH, so the usual places are checked too."""
    extra = [str(Path.home() / d) for d in (".bun/bin", ".local/bin", ".opencode/bin", ".npm-global/bin")] + ["/opt/homebrew/bin", "/usr/local/bin"]
    return shutil.which(name) or shutil.which(name, path=os.pathsep.join(extra)) or ""


def clean_env() -> dict:
    """A new agent starts like one opened by hand: none of the settings of whatever realtalk itself was started from."""
    drop = ("CLAUDE", "ANTHROPIC_", "CODEX_", "OPENCODE", "AI_AGENT", "REALTALK_", "VIRTUAL_ENV")
    return {k: v for k, v in os.environ.items() if not k.startswith(drop)}


async def json_lines(argv: list[str], folder: str, stdin: str = "", env: dict | None = None):
    """Run a program that prints JSON lines. Yields each one, then {"_exit": code, "_error": text}. Stopping early stops it."""
    p = await asyncio.create_subprocess_exec(*argv, cwd=folder or None, env=clean_env() | (env or {}), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                             stderr=asyncio.subprocess.PIPE, limit=64 << 20, start_new_session=True)
    errors = asyncio.create_task(p.stderr.read())
    try:
        p.stdin.write(stdin.encode())
        await p.stdin.drain()
        p.stdin.close()
        while line := await p.stdout.readline():
            try:
                yield json.loads(line)
            except ValueError:
                yield {"_text": line.decode(errors="replace").rstrip("\n")}
        await p.wait()
        yield {"_exit": p.returncode, "_error": (await errors).decode(errors="replace").strip()[-600:]}
    except (BrokenPipeError, ConnectionResetError):
        await p.wait()
        yield {"_exit": p.returncode, "_error": (await errors).decode(errors="replace").strip()[-600:]}
    finally:
        if p.returncode is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        errors.cancel()


def tail(file: Path, size: int = 400_000, since: float = 0.0) -> list[dict]:
    """The last JSON lines of a file that may be huge. With `since`, at least everything from that moment on."""
    if since:
        whole = file.stat().st_size if file.is_file() else 0
        while size < whole:
            got = tail(file, size)
            stamps = [t for t in (epoch(d.get("timestamp", "")) for d in got[:60]) if t][:5]
            if stamps and max(stamps) < since:             # one old row is not enough: a row can carry an earlier time than the one before it
                return got
            size *= 4
    try:
        with open(file, "rb") as fh:
            end = fh.seek(0, 2)
            fh.seek(max(0, end - size))
            lines = fh.read().splitlines()[1 if end > size else 0:]
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def epoch(iso: str) -> float:
    from datetime import datetime
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return 0.0


def seconds_ago(t: float) -> float:
    return time.time() - t
