"""Claude Code: open windows, background sessions, their subagents, and past conversations."""
from __future__ import annotations

import asyncio
import json
import os
import re
import socket
import struct
import uuid
from pathlib import Path

from .base import IDLE, RESTING, WAITING, WORKING, Agent, Harness, Step, Unreachable, alive, epoch, json_lines, seconds_ago, tail, which

HOME = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


class Claude(Harness):
    name, label = "claude", "Claude Code"
    efforts = ("low", "medium", "high", "xhigh", "max")
    default_model, default_effort = "opus", "high"
    permission = "auto"
    session_env = "CLAUDE_CODE_SESSION_ID"

    def __init__(self, home: Path = HOME):
        self.home = home
        self.skills = str(home / "skills")
        self.files: dict[str, tuple] = {}          # transcript → (stamp, facts), so an unchanged file is read once

    def installed(self) -> bool:
        return bool(which("claude")) or self.home.is_dir()

    async def list(self) -> list[Agent]:
        return await asyncio.to_thread(self._list)

    def _open(self) -> dict[str, dict]:
        out = {}
        for f in (self.home / "sessions").glob("*.json"):
            try:
                row = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if row.get("sessionId") and alive(row.get("pid")):
                out[row["sessionId"]] = row
        return out

    def _facts(self, file: Path) -> dict:
        """Name, model and effort, from the end of a transcript."""
        try:
            stat = file.stat()
        except OSError:
            return {}
        stamp = (stat.st_size, stat.st_mtime_ns)
        known = self.files.get(str(file))
        if known and known[0] == stamp:
            return known[1]
        facts = {"updated": stat.st_mtime, **({k: v for k, v in known[1].items() if k != "updated"} if known else {})}
        for d in tail(file, 150_000):
            if d.get("type") == "custom-title":
                facts["name"] = d.get("customTitle") or facts.get("name", "")
            elif d.get("type") == "agent-name" and d.get("agentName"):
                facts["name"] = d["agentName"]
            elif d.get("type") == "ai-title" and not facts.get("name"):
                facts["name"] = d.get("aiTitle") or ""
            elif d.get("type") == "assistant":
                facts["model"] = (d.get("message") or {}).get("model") or facts.get("model", "")
                facts["effort"] = d.get("effort") if isinstance(d.get("effort"), str) else facts.get("effort", "")
                facts["folder"] = d.get("cwd") or facts.get("folder", "")
        if facts.get("model") == "<synthetic>":
            facts["model"] = ""
        self.files[str(file)] = (stamp, facts)
        return facts

    def _transcripts(self) -> list[Path]:
        found = []
        for folder in os.scandir(self.home / "projects") if (self.home / "projects").is_dir() else []:
            if folder.is_dir():
                for f in os.scandir(folder.path):
                    if f.name.endswith(".jsonl"):
                        found.append((f.stat().st_mtime, f.path))
        return [Path(p) for _, p in sorted(found, reverse=True)]

    def _list(self) -> list[Agent]:
        opened, out = self._open(), []
        files = self._transcripts()
        by_id = {f.stem: f for f in files}
        states = {"busy": WORKING, "idle": IDLE, "waiting": WAITING}
        for sid, row in opened.items():
            f = self._facts(by_id[sid]) if sid in by_id else {}
            out.append(Agent(self.name, sid, row.get("name") or f.get("name") or Path(row.get("cwd") or "?").name, row.get("cwd", ""), states.get(row.get("status"), IDLE), f.get("model", ""), f.get("effort", ""),
                             updated=f.get("updated", 0), live=bool(row.get("messagingSocketPath")), extra={"pid": row["pid"], "kind": row.get("kind", "")}))
            if sid in by_id:                         # its subagents, while they are at work or just finished
                for sub in (by_id[sid].parent / sid / "subagents").glob("agent-*.jsonl"):
                    try:
                        age = seconds_ago(sub.stat().st_mtime)
                        meta = json.loads(sub.with_suffix(".meta.json").read_text()) if age < 600 else {}
                    except (OSError, ValueError):
                        continue
                    if age < 600:
                        s = self._facts(sub)
                        done = meta.get("finished") or age > 180
                        out.append(Agent(self.name, sub.stem, meta.get("description") or meta.get("agentType") or "subagent", s.get("folder", ""), RESTING if done else WORKING, s.get("model") or meta.get("model", ""),
                                         s.get("effort", ""), parent=f"{self.name}:{sid}", updated=s.get("updated", 0), extra={"file": str(sub), "subagent": True}))
        for f in [f for f in files if f.stem not in opened][:25]:
            s = self._facts(f)
            out.append(Agent(self.name, f.stem, s.get("name") or Path(s.get("folder") or f.parent.name).name, s.get("folder", ""), RESTING, s.get("model", ""), s.get("effort", ""), updated=s.get("updated", 0)))
        return out

    async def send(self, agent: Agent, text: str) -> None:
        row = self._open().get(agent.native)
        if not row or not row.get("messagingSocketPath"):
            raise Unreachable(f"{agent.name} is not open right now")

        def deliver():
            me = f"uds:{Path(row['messagingSocketPath']).parent}/realtalk.sock"
            frame = {"msgV": 1, "msg_id": str(uuid.uuid4()), "type": "user", "from": me, "priority": "next",
                     "message": {"role": "user", "content": f'<cross-session-message from="{me}" from-name="realtalk">\n{text}\n</cross-session-message>'}}
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(5)
                s.connect(row["messagingSocketPath"])
                owner = struct.unpack("i", s.getsockopt(0, 2, 4))[0]          # a reused socket path must not leak words to a stranger
                if owner != row["pid"]:
                    raise Unreachable(f"{agent.name} has just closed")
                s.sendall((json.dumps(frame, ensure_ascii=False) + "\n").encode())
                s.shutdown(socket.SHUT_WR)
                s.recv(1)
        try:
            await asyncio.to_thread(deliver)
        except OSError as why:
            raise Unreachable(f"{agent.name} did not take the message ({why})") from None

    def _said(self, agent: Agent, since: float = 0.0) -> list[dict]:
        file = Path(agent.extra["file"]) if agent.extra.get("file") else next(iter((self.home / "projects").glob(f"*/{agent.native}.jsonl")), None)
        return self.turns(tail(file, 1_500_000, since)) if file else []

    async def read(self, agent: Agent, last: int = 10) -> list[dict]:
        return (await asyncio.to_thread(self._said, agent))[-last:]

    async def since(self, agent: Agent, t: float) -> list[dict]:
        return await asyncio.to_thread(self._said, agent, t)

    @staticmethod
    def turns(rows: list[dict]) -> list[dict]:
        out = []

        def add(who, text, t, **more):
            text = re.sub(r"</?cross-session-message[^>]*>", "", text).strip()
            if text.startswith(("<task-notification", "<system-reminder", "<command-name", "<local-command", "[SYSTEM NOTIFICATION")):
                return                                   # the harness talking to itself, not the conversation
            if text and out and out[-1]["text"] == text:
                out[-1].update(more)
            elif text:
                out.append({"who": who, "text": text, "t": t, **more})
        for d in rows:
            if d.get("isCompactSummary") or d.get("isSidechain"):
                continue
            t = epoch(d.get("timestamp", ""))
            if d.get("type") == "attachment" and (d.get("attachment") or {}).get("type") == "queued_command":
                prompt = d["attachment"].get("prompt")
                add("user", prompt if isinstance(prompt, str) else " ".join(b.get("text", "") for b in prompt or [] if isinstance(b, dict)), t)
            elif d.get("type") in ("user", "assistant") and not d.get("isMeta"):
                c = (d.get("message") or {}).get("content")
                add(d["type"], c if isinstance(c, str) else "\n".join(b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text"), t, **({"end": d["message"].get("stop_reason") == "end_turn"} if d["type"] == "assistant" else {}))
        return out

    async def models(self) -> list[str]:
        return ["opus", "sonnet", "haiku", "fable"]

    async def start(self, prompt, folder, *, resume="", model="", effort="", name="", flags=(), env=None):
        exe = which("claude")
        if not exe:
            yield Step("failed", "Claude Code is not installed")
            return
        sid = resume or str(uuid.uuid4())
        argv = [exe, "-p", "--output-format", "stream-json", "--verbose", "--permission-mode", self.permission, *(["--resume", sid] if resume else ["--session-id", sid]),
                *(["--model", model] if model else []), *(["--effort", effort] if effort else []), *(["--name", name] if name and not resume else []), *flags]
        yield Step("id", sid)
        async for d in json_lines(argv, folder, prompt, env):
            kind = d.get("type")
            if kind == "assistant":
                for b in (d.get("message") or {}).get("content") or []:
                    if b.get("type") == "text" and b["text"].strip():
                        yield Step("text", b["text"].strip())
                    elif b.get("type") == "tool_use":
                        i = b.get("input") or {}
                        yield Step("step", f"{b.get('name')} {i.get('description') or i.get('file_path') or i.get('pattern') or i.get('command') or ''}".strip()[:160])
            elif kind == "result":
                text = str(d.get("result") or "").strip()
                yield Step("failed" if d.get("is_error") else "done", text or str(d.get("subtype") or "no answer"), {"cost": d.get("total_cost_usd"), "turns": d.get("num_turns")})
                return
            elif "_exit" in d:
                yield Step("failed", d["_error"] or f"it ended with code {d['_exit']}")
