"""A harness described in a JSON file instead of code: ~/.realtalk/harnesses/NAME.json (docs/HARNESSES.md)."""
from __future__ import annotations

import asyncio
import json
import os
import uuid

from .base import RESTING, Agent, Harness, Step, Unreachable, clean_env, json_lines, which


def dig(d, path: str):
    for key in path.split("."):
        d = d.get(key) if isinstance(d, dict) else None
    return d


class Command(Harness):
    def __init__(self, spec: dict):
        if not spec.get("name") or not isinstance(spec.get("run"), list):
            raise ValueError('a harness file needs "name" and "run"')
        self.spec, self.name, self.label = spec, spec["name"], spec.get("label") or spec["name"]
        self.efforts, self.default_model, self.default_effort = tuple(spec.get("efforts") or ()), spec.get("model", ""), spec.get("effort", "")
        self.skills, self.session_env = os.path.expanduser(spec.get("skills", "")), spec.get("session_env", "")

    def installed(self) -> bool:
        return bool(which(self.spec["run"][0]))

    def _argv(self, template: list, **values) -> list[str]:
        """Each element is filled in on its own. An element naming something empty is dropped, with the flag before it."""
        out: list[str] = []
        for part in template:
            names = [n for n in values if "{" + n + "}" in part]
            if names and not all(values[n] for n in names):
                if out and out[-1].startswith("-") and part == "{" + names[0] + "}":
                    out.pop()
                continue
            for n in names:
                part = part.replace("{" + n + "}", str(values[n]))
            out.append(part)
        return [which(out[0]) or out[0], *out[1:]]

    async def _output(self, template: list, **values) -> str:
        p = await asyncio.create_subprocess_exec(*self._argv(template, **values), env=clean_env(), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(p.communicate(), 30)
        if p.returncode:
            raise Unreachable(err.decode(errors="replace").strip()[-200:] or f"{self.label} refused")
        return out.decode(errors="replace")

    async def list(self) -> list[Agent]:
        if not self.spec.get("list"):
            return []
        keys = {"id": "id", "name": "name", "folder": "folder", "state": "state", "model": "model", **(self.spec.get("fields") or {})}
        try:
            got = json.loads(await self._output(self.spec["list"]))
        except (ValueError, OSError, Unreachable, asyncio.TimeoutError):
            return []
        return [Agent(self.name, str(dig(r, keys["id"])), str(dig(r, keys["name"]) or ""), str(dig(r, keys["folder"]) or ""), str(dig(r, keys["state"]) or RESTING), str(dig(r, keys["model"]) or ""),
                      live=bool(self.spec.get("send")) and dig(r, keys["state"]) not in (None, RESTING)) for r in got if dig(r, keys["id"])]

    async def send(self, agent: Agent, text: str) -> None:
        if not self.spec.get("send"):
            raise Unreachable(f"{self.label} has no way to reach an open session")
        await self._output(self.spec["send"], id=agent.native, text=text)

    async def models(self) -> list[str]:
        return list(self.spec.get("models") or [])

    async def start(self, prompt, folder, *, resume="", model="", effort="", name=""):
        inline = any("{prompt}" in p for p in self.spec["run"])
        sid = resume or str(uuid.uuid4())
        yield Step("id", sid)
        texts, found = [], ""
        async for d in json_lines(self._argv(self.spec.get("resume") if resume and self.spec.get("resume") else self.spec["run"], prompt=prompt, id=sid, model=model, effort=effort, name=name, folder=folder), folder, "" if inline else prompt):
            if "_text" in d:
                texts.append(d["_text"])
            elif "_exit" in d:
                answer = found or "\n".join(texts).strip()
                yield Step("done", answer) if d["_exit"] == 0 else Step("failed", d["_error"] or answer or f"it ended with code {d['_exit']}")
            elif self.spec.get("answer") and dig(d, self.spec["answer"]):
                found = str(dig(d, self.spec["answer"]))
                yield Step("text", found)
