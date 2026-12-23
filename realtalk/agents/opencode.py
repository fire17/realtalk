"""OpenCode sessions."""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from .base import RESTING, Agent, Harness, Step, clean_env, json_lines, which


class OpenCode(Harness):
    name, label = "opencode", "OpenCode"
    skills = str(Path.home() / ".config/opencode/skills")
    efforts = ("minimal", "low", "medium", "high", "max")

    def __init__(self):
        self.seen: tuple[float, list[Agent]] = (0.0, [])

    def installed(self) -> bool:
        return bool(which("opencode"))

    async def list(self) -> list[Agent]:
        if time.monotonic() - self.seen[0] < 60 and self.seen[0]:         # it starts a whole program to answer, so not often
            return self.seen[1]
        out = []
        try:
            p = await asyncio.create_subprocess_exec(which("opencode"), "session", "list", "--format", "json", "-n", "10", env=clean_env(),
                                                     stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            for r in json.loads((await asyncio.wait_for(p.communicate(), 20))[0] or b"[]"):
                out.append(Agent(self.name, r["id"], r.get("title") or r["id"], r.get("directory") or "", RESTING, updated=(r.get("updated") or 0) / 1000))
        except (OSError, ValueError, asyncio.TimeoutError):
            pass
        self.seen = (time.monotonic(), out)
        return out

    async def start(self, prompt, folder, *, resume="", model="", effort="", name=""):
        argv = [which("opencode") or "opencode", "run", "--format", "json", *(["--session", resume] if resume else []), *(["--model", model] if model else []), *(["--variant", effort] if effort else []),
                *(["--title", name] if name and not resume else []), "--", prompt]
        texts, wrong, told = [], "", bool(resume)
        if resume:
            yield Step("id", resume)
        async for d in json_lines(argv, folder):
            part = d.get("part") or {}
            if not told and d.get("sessionID"):
                told = True
                yield Step("id", d["sessionID"])
            if d.get("type") == "text":
                texts.append(part.get("text", ""))
                yield Step("text", part.get("text", ""))
            elif d.get("type") == "tool_use":
                yield Step("step", str(part.get("tool") or "tool"))
            elif d.get("type") == "error":
                wrong = str(((d.get("error") or {}).get("data") or {}).get("message") or (d.get("error") or {}).get("name") or "it failed")
            elif "_exit" in d:
                self.seen = (0.0, self.seen[1])
                yield Step("done", "\n".join(texts).strip()) if texts and not wrong else Step("failed", wrong or d["_error"] or "it gave no answer")
