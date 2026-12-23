"""Codex: its threads from every front end (terminal, desktop, headless), and their subagents."""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from pathlib import Path

from .base import IDLE, RESTING, WORKING, Agent, Harness, Step, Unreachable, clean_env, epoch, json_lines, seconds_ago, tail, which

HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


class Codex(Harness):
    name, label = "codex", "Codex"
    efforts = ("low", "medium", "high", "xhigh", "max", "ultra", "persistent")
    default_effort = "high"
    sandbox = "workspace-write"

    def __init__(self, home: Path = HOME):
        self.home = home
        self.skills = str(home / "skills")

    def installed(self) -> bool:
        return bool(which("codex")) or self.home.is_dir()

    def _rows(self, sql: str, args=()) -> list[sqlite3.Row]:
        found = sorted(self.home.glob("state_*.sqlite"), key=lambda p: p.stat().st_mtime)
        if not found:
            return []
        con = sqlite3.connect(f"file:{found[-1]}?mode=ro", uri=True, timeout=2)
        con.row_factory = sqlite3.Row
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    async def list(self) -> list[Agent]:
        return await asyncio.to_thread(self._list)

    def _list(self) -> list[Agent]:
        try:
            rows = self._rows("select * from threads where archived=0 order by updated_at desc limit 40")
        except sqlite3.Error:
            return []
        out = []
        for r in rows:
            r = dict(r)
            parent, nick = "", r.get("agent_nickname") or ""
            if str(r.get("source", "")).startswith("{"):
                try:
                    spawn = json.loads(r["source"])["subagent"]["thread_spawn"]
                    parent, nick = f"{self.name}:{spawn['parent_thread_id']}", nick or spawn.get("agent_nickname") or ""
                except (ValueError, KeyError, TypeError):
                    pass
            t = r["updated_at"]
            file = Path(r.get("rollout_path") or "")
            try:
                t = max(t, file.stat().st_mtime if r.get("rollout_path") else 0)
            except OSError:
                pass
            title = nick or r.get("name") or r.get("title") or r.get("first_user_message") or Path(r.get("cwd") or "?").name
            held = (self.home / "thread-writer-locks" / f"{r['id']}.lock").exists()
            state = WORKING if seconds_ago(t) < 45 else IDLE if held and seconds_ago(t) < 6 * 3600 else RESTING
            out.append(Agent(self.name, r["id"], " ".join(title.split())[:80], r.get("cwd") or "", state, r.get("model") or "", r.get("reasoning_effort") or "", parent, t,
                             live=state != RESTING and not parent, extra={"file": str(file), "subagent": bool(parent)}))
        return out

    async def send(self, agent: Agent, text: str) -> None:
        exe = which("codex")
        if not exe:
            raise Unreachable("Codex is not installed")
        p = await asyncio.create_subprocess_exec(exe, "queue", "--thread", agent.native, "--message", text, "--resume", env=clean_env(),
                                                 stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(p.communicate(), 30)
        if p.returncode:
            raise Unreachable(f"Codex did not take it: {out.decode(errors='replace').strip()[-200:]}")

    async def read(self, agent: Agent, last: int = 10) -> list[dict]:
        return (await self.since(agent, 0.0))[-last:]

    async def since(self, agent: Agent, t: float) -> list[dict]:
        def go():
            out = []
            for d in tail(Path(agent.extra.get("file") or ""), 1_500_000, t):
                p = d.get("payload") or {}
                if p.get("type") == "task_complete" and out and out[-1]["who"] == "assistant":
                    out[-1]["end"] = True
                if d.get("type") == "response_item" and p.get("type") == "message" and p.get("role") in ("user", "assistant"):
                    text = "\n".join(c.get("text", "") for c in p.get("content") or [] if isinstance(c, dict)).strip()
                    if text and not text.startswith(("<environment_context", "<user_instructions", "# AGENTS.md")):
                        out.append({"who": p["role"], "text": text, "t": epoch(d.get("timestamp", "")), **({"end": False} if p["role"] == "assistant" else {})})
            return out
        return await asyncio.to_thread(go)

    async def models(self) -> list[str]:
        try:
            return [m["slug"] for m in json.loads((self.home / "models_cache.json").read_text())["models"] if m.get("slug")]
        except (OSError, ValueError, KeyError):
            return []

    async def start(self, prompt, folder, *, resume="", model="", effort="", name=""):
        exe = which("codex")
        if not exe:
            yield Step("failed", "Codex is not installed")
            return
        options = ["--json", "--skip-git-repo-check", *(["-m", model] if model else []), *(["-c", f'model_reasoning_effort="{effort}"'] if effort else [])]
        argv = [exe, "exec", "-s", self.sandbox, *(["resume", *options, resume, "-"] if resume else [*options, "-"])]
        answer, wrong = "", ""
        async for d in json_lines(argv, folder, prompt):
            kind, item = d.get("type"), d.get("item") or {}
            if kind == "thread.started":
                yield Step("id", d.get("thread_id", ""))
            elif kind == "item.completed" and item.get("type") == "agent_message":
                answer = item.get("text", "").strip()
                yield Step("text", answer)
            elif kind == "item.started" and item.get("type") not in ("agent_message", "reasoning"):
                yield Step("step", f"{item.get('type', '')} {item.get('command') or item.get('query') or item.get('tool') or ''}".strip()[:160])
            elif kind in ("error", "turn.failed"):
                wrong = str(d.get("message") or (d.get("error") or {}).get("message") or "it failed")
            elif "_exit" in d:
                yield Step("done", answer) if d["_exit"] == 0 and answer else Step("failed", wrong or d["_error"] or f"it ended with code {d['_exit']}")
