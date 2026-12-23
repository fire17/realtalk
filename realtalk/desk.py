"""The agent desk: who is there, giving them work, new agents, their model and effort, and everything they answered.

It works with any harness through agents/base.py and never names one. A task goes one of two ways:
- to an agent that is open somewhere, as a message; its answer is read from its own conversation when it is done;
- to any other agent, or a new one, as a run without a window, in a process of its own that outlives realtalk.
Either way it is one numbered row in ~/.realtalk/mail.jsonl, and its answer comes back to the user by voice.
"""
from __future__ import annotations

import asyncio
import difflib
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import agents, control, events, helper, trace, web
from .agents.base import IDLE, RESTING, WAITING, WORKING, Agent, Unreachable, alive, seconds_ago
from .config import append, now_ms, path, rows, write_private
from .quick import Refused

OPEN = ("queued", "delivered", "working")


# ── the mail file: one row per change, folded into the state of each task ────

_mail: tuple = ((), {})


def mail() -> dict[str, dict]:
    global _mail
    try:
        stat = path("mail.jsonl").stat()
        stamp = (stat.st_size, stat.st_mtime_ns)
    except OSError:
        return {}
    if stamp == _mail[0]:
        return _mail[1]
    out: dict[str, dict] = {}
    for r in rows("mail.jsonl"):
        row = out.setdefault(r["id"], {"t": r["t"]})          # `t` stays the moment the task was given
        row.update({k: v for k, v in r.items() if k != "t"}, changed=r["t"])
    _mail = (stamp, out)
    return out


def write(task: str = "", **row) -> str:
    with open(path("mail.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        task = task or f"{'r' if row.get('kind') == 'report' else 't'}{len({r['id'] for r in rows('mail.jsonl')}) + 1}"
        append("mail.jsonl", {"id": task, "t": now_ms(), **row})
    return task


def known() -> dict[str, dict]:
    """What the user decided about agents: names, models, efforts. Agents made here are remembered too."""
    try:
        return json.loads(path("agents.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def remember(agent_id: str, **facts) -> dict:
    with open(path("agents.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        every = known()
        every[agent_id] = {**every.get(agent_id, {}), **facts}
        write_private(path("agents.json"), json.dumps(every, ensure_ascii=False, indent=1))
    return every[agent_id]


def plain(s: str) -> str:
    return " ".join(re.sub(r"[^\w\u0590-\u05ff]+", " ", s.lower()).split())


US = {"lab", "the lab", "המעבדה", "מעבדה", "למעבדה", "realtalk", "real talk", "ריל טוק", "ריאל טוק", "ריל־טוק", "mind", "the mind", "brain", "the brain", "livemind", "live mind", "the livemind", "המוח", "מוח", "למוח", "לייב מיינד", "לייבמיינד"}
MIND = {"mind", "the mind", "brain", "the brain", "livemind", "live mind", "the livemind", "המוח", "מוח", "למוח", "לייב מיינד", "לייבמיינד"}


class Desk:
    def __init__(self, note=lambda text, level="info": None):
        self.harnesses = agents.load(lambda t: note(t, "warn"))
        self.agents: dict[str, Agent] = {}
        self.seen_at = 0.0
        self.read_at: dict[str, int] = {}
        self.quiet: dict[str, tuple] = {}
        self.look_at: dict[str, float] = {}

    # ── who is there ─────────────────────────────────────────────────────────

    async def refresh(self, max_age: float = 0) -> dict[str, Agent]:
        if self.agents and time.monotonic() - self.seen_at < max_age:
            return self.agents
        names = list(self.harnesses)
        got = await asyncio.gather(*(h.list() for h in self.harnesses.values()), return_exceptions=True)
        found: dict[str, Agent] = {}
        for name, result in zip(names, got):
            trace.state(f"harness:{name}", label=self.harnesses[name].label, status="error" if isinstance(result, Exception) else "ok", problem=str(result) if isinstance(result, Exception) else "")
            found |= {a.id: a for a in (result if not isinstance(result, Exception) else [a for a in self.agents.values() if a.harness == name])}
        for aid, facts in known().items():
            harness, _, native = aid.partition(":")
            if aid not in found and facts.get("made") and harness in self.harnesses:
                found[aid] = Agent(harness, native, folder=facts.get("folder", ""), updated=facts.get("made", 0) / 1000)
            if aid in found:
                a = found[aid]
                a.name, a.model, a.effort = facts.get("name") or a.name, facts.get("model") or a.model, facts.get("effort") or a.effort
                a.extra["chosen"] = bool(facts.get("model") or facts.get("effort"))
        for t in mail().values():
            if t.get("state") == "working" and t.get("to") in found and t.get("how") == "run":
                found[t["to"]].state = WORKING
        for gone in set(self.agents) - set(found):
            trace.forget(f"agent:{gone}")
        self.agents, self.seen_at = found, time.monotonic()
        for a in found.values():
            trace.state(f"agent:{a.id}", label=a.name or a.native[:8], status=a.state, model=a.model, effort=a.effort, live=a.live, folder=a.folder, parent=f"agent:{a.parent}" if a.parent else f"harness:{a.harness}")
        return found

    def aliases(self) -> dict[str, str]:
        """Listener names that stand for an agent, like lab."""
        return {r["name"]: r["agent"] for r in events.listeners() if r.get("agent")}

    async def find(self, who: str) -> Agent:
        """Whom the user means. One clear match or a refusal that names the choices."""
        every = await self.refresh(3)
        want = plain(who)
        if not want:
            raise ValueError("say which agent")
        names = self.aliases()
        if want in US and (lab := events.repairer()) in names:         # the lab, realtalk itself, "the brain": never whoever happens to work in a folder of that name
            want = lab
        if want in names:
            if names[want] in every:
                return every[names[want]]
            raise Refused(f"{want} is not on this Mac right now")
        if who.strip() in every:
            return every[who.strip()]
        # asleep subagents and long-closed conversations only match by their full name
        near = [a for a in every.values() if a.state != RESTING or a.extra.get("chosen") or a.id in known()]
        tests = (lambda a: plain(a.name) == want, lambda a: a.native.startswith(want.replace(" ", "-")) and len(want) >= 6,
                 lambda a: set(want.split()) <= set(plain(a.name).split()), lambda a: want in plain(a.name), lambda a: want in plain(Path(a.folder).name),
                 lambda a: difflib.SequenceMatcher(None, want, plain(a.name)).ratio() > 0.75)
        for pool in (near, list(every.values())):
            for test in tests:
                hit = [a for a in pool if test(a)]
                if len(hit) > 1:
                    hit = [a for a in hit if a.live] if len([a for a in hit if a.live]) == 1 else hit
                if len(hit) > 1:
                    raise Refused(f"{who!r} could be: " + "; ".join(f"{a.name} ({a.harness}, {a.state}, id {a.native[:8]})" for a in sorted(hit, key=lambda a: -a.updated)[:6]) + ". Ask which one, or use the id")
                if hit:
                    return hit[0]
        raise Refused(f"no agent is called {who!r}. " + await self.listing())

    async def listing(self, filter_: str = "", limit: int = 25) -> str:
        every = await self.refresh(2)
        want = plain(filter_)
        shown = [a for a in every.values() if (want in plain(f"{a.name} {a.harness} {Path(a.folder).name} {a.model} {a.state}") if want else a.state != RESTING or a.id in known())]
        shown.sort(key=lambda a: ((WAITING, WORKING, IDLE, RESTING).index(a.state) if a.state in (WAITING, WORKING, IDLE, RESTING) else 9, -a.updated))
        names = {v: k for k, v in self.aliases().items()}
        rows_ = [f"{names[a.id] + ' = ' if a.id in names else ''}{a.name or a.native[:8]} ({a.harness}{', ' + a.model if a.model else ''}{', ' + a.effort if a.effort else ''}, {a.state}{', subagent' if a.parent else ''})" for a in shown[:limit]]
        more = len(shown) - limit
        return (f"{len(shown)} agents: " + "; ".join(rows_) + (f"; and {more} more" if more > 0 else "")) if shown else ("nobody matches" if want else "no agent is open right now")

    # ── work ─────────────────────────────────────────────────────────────────

    def shape(self, task: str, text: str) -> str:
        return (f"[realtalk task {task}] The user asked for this by voice, through realtalk:\n\n{text}\n\n"
                "Do it now. They hear you, they do not read you. The last message of this turn is read aloud to them, so end it with the result in a few plain sentences: no code, paths or tables. "
                f"If something finishes only after this turn, or you have news worth interrupting for, tell them then: realtalk report --task {task} \"…\". How to work with realtalk well: realtalk skill")

    async def delegate(self, who: str, text: str, new: bool = False) -> str:
        """`new` = the text holds something the user did not say aloud, so someone who hears everything has not heard it."""
        text = text.strip()
        if not re.search(r"\w", text):                                 # a dash alone was delivered once, in place of a page of words
            raise ValueError("there are no words in it; say what they should do")
        heard = next((r for r in events.listeners() if r["live"] and r["gets"] == "all" and (r["name"] == plain(who).replace(" ", "-") or r.get("agent") and r["agent"] == who.strip()
                                                                                             or r.get("agent") in self.agents and plain(self.agents[r["agent"]].name) == plain(who))), None)
        if heard and not new:
            return f"{heard['name']} heard the user say this directly, word for word, so it was not sent a second time. Tell the user {heard['name']} already heard it and will answer by itself"
        outside = next((r for r in events.listeners() if r["name"] == plain(who).replace(" ", "-") and not r.get("agent")), None)
        if outside:                            # a connected program rather than an agent this Mac can see
            task = write(kind="task", to=f"listener:{outside['name']}", to_name=outside["name"], text=text, how="event", state="delivered")
            events.publish("task", text, to=[outside["name"]], task=task)
            trace.flow(trace.here.get(), f"listener:{outside['name']}", "task", text)
            return f"{outside['name']} has it, as task {task}. The answer will come by itself"
        a = await self.find(who)
        if a.extra.get("subagent"):
            raise Refused(f"{a.name} is a subagent, so only the agent that started it can talk to it. That one is {self.agents[a.parent].name if a.parent in self.agents else 'not open'}")
        if a.live:
            task = write(kind="task", to=a.id, to_name=a.name, text=text, how="message", state="queued")
            try:
                await self.message(a, self.shape(task, text), "task")
            except Unreachable as why:
                await asyncio.sleep(0.7)
                await self.refresh()
                now = self.agents.get(a.id)
                if now is not None and not now.live:             # it closed this very moment: carry it on without its window
                    return self.run(a.harness, text, a.folder, resume=a.native, name=a.name, model=known().get(a.id, {}).get("model", ""), effort=known().get(a.id, {}).get("effort", ""), task=task)
                write(task, state="failed", answer=str(why), told=True)
                raise Refused(str(why)) from None
            write(task, state="delivered")
            name = next((n for n, i in self.aliases().items() if i == a.id), "") or a.name
            return (f"It went to {name}, as task {task}" + ("; it is busy, and will get to it" if a.state == WORKING else "") + ". The answer will come by itself. If you say who has it, say exactly this name (lab is המעבדה in Hebrew)"
                    + (". The brain itself cannot be reached from here: say that the lab has it and passes it on" if plain(who) in MIND else ""))
        return self.run(a.harness, text, a.folder, resume=a.native, name=a.name, model=known().get(a.id, {}).get("model", ""), effort=known().get(a.id, {}).get("effort", ""))

    async def message(self, a: Agent, text: str, what: str = "message") -> None:
        node = f"agent:{a.id}"
        try:
            await self.harnesses[a.harness].send(a, text)
        except Unreachable:
            trace.flow(trace.here.get(), node, what, text, ok=False)
            raise
        trace.flow(trace.here.get(), node, what, text)

    stepped = staticmethod(lambda task, row, kind, text: None)            # told about every step of a helper

    def last_step(self, task: str) -> str:
        try:
            rows_ = [json.loads(x) for x in (path("runs") / f"{task}.jsonl").read_text(encoding="utf-8").splitlines()[-12:]]
        except (OSError, ValueError):
            return "starting"
        return next((helper.step(r["text"]) for r in reversed(rows_) if r["kind"] == "step"), "thinking")

    def same_as(self, text: str) -> dict | None:
        """A helper that is on this already."""
        words = set(plain(text).split())
        return next((t for t in self.helping() if now_ms() - t["t"] < 600_000 and len(words & set(plain(t["text"]).split())) > 0.6 * min(len(words), len(set(plain(t["text"]).split())))), None)

    def helping(self) -> list[dict]:
        """Helpers at work now."""
        return [t for t in mail().values() if t.get("helper") and t.get("state") in ("queued", "working")]

    def run(self, harness: str, text: str, folder: str, *, resume="", name="", model="", effort="", task="", helper=False) -> str:
        """Start a task in its own process. It keeps going if realtalk closes."""
        task = write(task, kind="task", to=f"{harness}:{resume}" if resume else "", to_name=name, text=text, how="run", state="queued", harness=harness, folder=folder, resume=resume, model=model, effort=effort, **({"helper": True} if helper else {}))
        subprocess.Popen([sys.executable, "-m", "realtalk.cli", "_task", task], cwd=str(Path(__file__).parent.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return f"{name or 'a new agent'} is on it, as task {task}. The answer will come by itself"

    async def create(self, harness: str, text: str, folder: str = "", name: str = "", model: str = "", effort: str = "", helper: bool = False) -> str:
        if not self.harnesses:
            raise Refused("no agent program is installed on this Mac")
        harness = plain(harness or "").replace(" ", "")
        kind = self.harnesses.get(harness) or next((h for k, h in self.harnesses.items() if harness and (harness in k or harness in plain(h.label).replace(" ", ""))), None) or (None if harness else next(iter(self.harnesses.values())))
        if kind is None:
            raise Refused(f"there is no {harness}; there is {', '.join(self.harnesses)}")
        if not text.strip():
            raise ValueError("a new agent needs its first task")
        where = self.folder(folder)
        model, effort = await self.model(kind, model), effort.lower()
        kind.check(model, effort)
        return self.run(kind.name, text.strip(), where, name=name.strip()[:60] or " ".join(text.split()[:5])[:40], model=model or kind.default_model, effort=effort or kind.default_effort, helper=helper)

    @staticmethod
    def folder(said: str) -> str:
        """A path, or the name of a project folder."""
        if not said:
            made = Path.home() / "realtalk-agents"
            made.mkdir(exist_ok=True)
            return str(made)
        p = Path(said).expanduser()
        if p.is_absolute() and p.is_dir():
            return str(p)
        choices = {d.name: str(d) for root in (Path.home() / "Creations", Path.home() / "Projects", Path.home() / "code", Path.home()) if root.is_dir() for d in root.iterdir() if d.is_dir() and not d.name.startswith(".")}
        want = plain(said).replace(" ", "")
        hit = [v for k, v in choices.items() if plain(k).replace(" ", "") == want] or [v for k, v in choices.items() if want in plain(k).replace(" ", "")]
        if len(hit) != 1:
            raise Refused(f"no folder is called {said!r}" if not hit else f"{said!r} could be {', '.join(Path(h).name for h in hit[:6])}")
        return hit[0]

    @staticmethod
    async def model(kind, said: str) -> str:
        if not said:
            return ""
        every = await kind.models()
        want = plain(said).replace(" ", "")
        hit = [m for m in every if plain(m).replace(" ", "") == want] or [m for m in every if want in plain(m).replace(" ", "")]
        if every and not hit and "-" not in said:
            raise Refused(f"{kind.label} has no model called {said!r}; it has {', '.join(every[:12])}")
        return hit[0] if hit else said

    async def configure(self, who: str, model: str = "", effort: str = "", name: str = "") -> str:
        a = await self.find(who)
        kind = self.harnesses[a.harness]
        if not (model or effort or name):
            return f"{a.name}: model {a.model or 'its default'}, effort {a.effort or 'its default'}. Models: {', '.join((await kind.models())[:12]) or 'any'}. Efforts: {', '.join(kind.efforts) or 'none'}"
        model, effort = await self.model(kind, model), effort.lower()
        kind.check(model, effort)
        remember(a.id, **{k: v for k, v in (("model", model), ("effort", effort), ("name", name.strip()[:60])) if v})
        await self.refresh()
        said = ", ".join(f"{k} {v}" for k, v in (("name", name), ("model", model), ("effort", effort)) if v)
        window = f" It is open in a window right now, and {kind.label} lets only that window change what it is using; this counts for everything I run with it." if a.live and (model or effort) else ""
        return f"{a.name or a.native[:8]} is set to {said}.{window}"

    async def stop(self, who: str) -> str:
        every = mail()
        hit = [t for i, t in every.items() if t.get("state") in OPEN and (i == who.strip().lower() or plain(who) and plain(who) in plain(t.get("to_name", "")))]
        if not hit:
            raise Refused(f"nothing I started is running for {who!r}")
        for t in hit:
            if t.get("pid") and alive(t["pid"]):
                try:
                    os.killpg(t["pid"], signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    pass
            write(t["id"], state="stopped", answer="stopped on request", told=True)
            if t["how"] == "message":
                try:
                    await self.message(await self.find(t["to"]), f"[realtalk task {t['id']}] The user cancelled this task. Stop working on it.", "cancel")
                except (Unreachable, Refused):
                    pass
        return "stopped " + ", ".join(f"{t['id']} ({t.get('to_name') or 'new agent'})" for t in hit)

    # ── the inbox ────────────────────────────────────────────────────────────

    def inbox(self, who: str = "", limit: int = 12) -> str:
        every = [t for t in mail().values() if not who or plain(who) in plain(f"{t.get('to_name', '')} {t['id']}")]
        every.sort(key=lambda t: (t.get("state") not in OPEN, -t["changed"]))
        ago = lambda ms: f"{max(0, int((now_ms() - ms) / 60000))} min ago"
        say = lambda t: (f"{t['id']} from {self.called(t)}, {ago(t['changed'])}: {t['answer'][:300]}" if t.get("kind") == "report" else
                         f"{t['id']} {self.called(t)}: {t['text'][:100]!r}, {t.get('state')} {ago(t['changed'])}" + (f", answer: {t['answer'][:300]}" if t.get("answer") else ""))
        return " | ".join(say(t) for t in every[:limit]) or "the inbox is empty"

    async def read(self, who: str, last: int = 6) -> str:
        if (t := mail().get(who.strip().lower())):
            return f"task {t['id']} for {t.get('to_name')}: {t['text']}\nstate: {t.get('state')}\nanswer: {t.get('answer') or 'not yet'}"
        a = await self.find(who)
        turns = await self.harnesses[a.harness].read(a, last)
        trace.flow(f"agent:{a.id}", trace.here.get(), "read")
        return f"{a.name}, {a.state}. " + ("\n".join(f"{'to it' if t['who'] == 'user' else 'it said'}: {' '.join(t['text'].split())[:700]}" for t in turns) or "its conversation cannot be read from here")

    def called(self, t: dict) -> str:
        """What the user calls whoever this is from."""
        return next((n for n, a in self.aliases().items() if a == t.get("to")), "") or t.get("to_name") or "The new agent"

    def me(self, folder: str = "") -> tuple[str, str]:
        """(name, agent) of the agent that is running this very program, as far as its harness says."""
        for h in self.harnesses.values():
            native = os.environ.get(h.session_env) if h.session_env else ""
            if native:
                agent = f"{h.name}:{native}"
                name = next((n for n, a in self.aliases().items() if a == agent), "") or known().get(agent, {}).get("name", "")
                return name or f"the agent in {Path(folder or os.getcwd()).name}", agent
        return f"the agent in {Path(folder or os.getcwd()).name}", ""

    def report(self, text: str, who: str = "", task: str = "", details: str = "") -> str:
        """Something the user should hear. It is kept, so it is never lost to realtalk being closed or on hold."""
        text, every = text.strip(), mail()
        if not text:
            raise ValueError("there is nothing to tell")
        if task and task.lower() not in every:
            raise ValueError(f"there is no task {task}")
        name, agent = (who, self.aliases().get(who, "")) if who else self.me()
        if any(t.get("answer") == text and now_ms() - t["changed"] < 600_000 and t.get("state") == "answered" and (t["id"] == task.lower() if task else t.get("to_name") == name) for t in ({"id": i, **t} for i, t in every.items())):
            return "the user already has exactly this, so it was not sent again"
        if task:
            write(task.lower(), state="answered", answer=text, details=details, told=False)
        else:
            write(kind="report", to=agent, to_name=name, text="", how="report", state="answered", answer=text, details=details)
        deaf = next((r["gets"] for r in events.listeners() if r["name"] == name and r["gets"] != "all"), "")
        return ("the user hears it now" if control.running() else "realtalk is closed; the user hears it as soon as it opens") + (f". You do NOT hear them: you are on \"{deaf}\". Do not say that you do" if deaf else "")

    # ── the clock: follow running tasks, notice answers ──────────────────────

    async def follow(self, tell, busy=lambda: False) -> None:
        """Runs while realtalk is open. `tell(task)` says an answer aloud."""
        said_wrong = ""
        while True:
            await asyncio.sleep(0.4)
            try:
                await self._round(tell, busy)
                said_wrong = ""
            except Exception as why:                     # one bad file or harness must not end the watch over the others
                if str(why) != said_wrong:
                    said_wrong = str(why)
                    trace.flow("harness:desk", "realtalk", "problem", f"{type(why).__name__}: {why}", ok=False)

    async def _round(self, tell, busy) -> None:
        if time.monotonic() - self.seen_at > 2:
            await self.refresh()
        for i, t in list(mail().items()):
            node = f"agent:{t.get('to')}" if t.get("to") and not t["to"].startswith("listener:") else t.get("to") or f"task:{i}"
            if t["how"] == "run":
                self.progress(i, node)
            if t.get("state") in ("working", "queued") and t["how"] == "run" and now_ms() - t["changed"] > 15000 and not alive(t.get("pid")):
                write(i, state="failed", answer="its process ended without an answer")
            if t.get("state") == "delivered" and t["how"] == "message" and seconds_ago(t["changed"] / 1000) > 3 and time.monotonic() > self.look_at.get(i, 0):
                began = time.monotonic()
                await self.answer_of(i, t)
                self.look_at[i] = time.monotonic() + max(1.0, 10 * (time.monotonic() - began))          # a very long conversation is read less often
        ready = {i: t for i, t in mail().items() if t.get("state") in ("answered", "failed") and not t.get("told")}
        if ready and not busy():
            await tell(list(ready.values()))             # all of it at once, and only then is it told: an answer is never lost to a bad moment
            for i, t in ready.items():
                write(i, told=True)
                trace.flow(f"agent:{t['to']}" if ":" in t.get("to", "") and not t["to"].startswith("listener:") else t.get("to") or f"task:{i}", "realtalk",
                           ("report" if t.get("kind") == "report" else "answer") if t["state"] == "answered" else "failed", t.get("answer", ""), ok=t["state"] == "answered")

    def progress(self, i: str, node: str) -> None:
        file = path("runs") / f"{i}.jsonl"
        size = file.stat().st_size if file.exists() else 0
        at = self.read_at.get(i)
        if at is None:                       # what happened before this start is history, not news
            self.read_at[i] = size if mail()[i].get("told") else 0
            at = self.read_at[i]
        if size <= at:
            return
        with open(file, "rb") as fh:
            fh.seek(at)
            chunk = fh.read()
        end = chunk.rfind(b"\n") + 1
        self.read_at[i] = at + end
        for line in chunk[:end].splitlines():
            s = json.loads(line)
            trace.flow(node, "realtalk", s["kind"], s["text"], ok=s["kind"] != "failed")
            if (t := mail().get(i, {})).get("helper"):
                self.stepped(i, t, s["kind"], s["text"])

    async def answer_of(self, i: str, t: dict) -> None:
        """An open agent answers in its own conversation: the last thing it said in the turn our message started."""
        a = self.agents.get(t["to"])
        if a is None or now_ms() - t["t"] > 12 * 3600_000:
            write(i, state="failed", answer=f"{t.get('to_name')} closed before answering" if a is None else "no answer came in twelve hours")
            return
        turns = await self.harnesses[a.harness].since(a, t["t"] / 1000 - 5)
        at = max((k for k, x in enumerate(turns) if x["who"] == "user" and f"[realtalk task {i}]" in x["text"]), default=None)
        if at is None:
            return
        rest = turns[at + 1:]
        trace.state(f"agent:{a.id}", task=i)
        ended = next((x["text"] for x in rest if x.get("end")), "")
        if ended:                                                      # the harness itself says where the turn ended
            write(i, state="answered", answer=ended)
            return
        marked = any("end" in x for x in turns)
        until = next((k for k, x in enumerate(rest) if x["who"] == "user" and "[realtalk" not in x["text"]), len(rest))
        said = [x["text"] for x in rest[:until] if x["who"] == "assistant"]
        if said and (a.state != WORKING or until < len(rest) and not marked):
            if self.quiet.get(i, ("",))[0] == said[-1]:           # the same twice: it is really finished
                write(i, state="answered", answer=said[-1])
            else:
                self.quiet[i] = (said[-1],)


async def work(task: str) -> int:
    """The process behind one run: `realtalk _task ID`."""
    t = mail()[task]
    folder = path("runs")
    folder.mkdir(exist_ok=True, mode=0o700)
    write(task, pid=os.getpid())
    kind = agents.load()[t["harness"]]
    me = asyncio.current_task()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, me.cancel)           # stopped: then what it started ends too, and does not go on alone
    lock = open(folder / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', t['resume'] or task)}.lock", "w")
    await asyncio.to_thread(fcntl.flock, lock, fcntl.LOCK_EX)          # one turn at a time for the same agent
    write(task, state="working")

    def step(kind_, text):
        fd = os.open(folder / f"{task}.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": now_ms(), "kind": kind_, "text": text}, ensure_ascii=False) + "\n")
    try:
        plain_ = t["text"] if t["resume"] or t.get("helper") else t["text"] + "\n\n(You were started by voice through realtalk. End with the answer in a few plain sentences; it is read aloud.)"
        more = {"flags": helper.flags(), "env": {"REALTALK_TASK": task, **({"REALTALK_HOME": os.environ["REALTALK_HOME"]} if os.environ.get("REALTALK_HOME") else {})}} if t.get("helper") and kind.name == "claude" else {}
        async for s in kind.start(plain_, t["folder"], resume=t["resume"], model=t["model"], effort=t["effort"], name=t["to_name"], **more):
            if s.kind == "id" and not t["resume"]:
                aid = f"{kind.name}:{s.text}"
                remember(aid, name=t["to_name"], model=t["model"], effort=t["effort"], folder=t["folder"], made=now_ms())
                write(task, to=aid)
            step(s.kind, s.text)
            if s.kind in ("done", "failed"):
                write(task, state="answered" if s.kind == "done" else "failed", answer=s.text or "it finished without saying anything", **({"cost": s.data["cost"]} if s.data.get("cost") else {}))
                return 0
        write(task, state="failed", answer="it stopped without an answer")
    except Exception as why:
        step("failed", str(why))
        write(task, state="failed", answer=str(why)[:500])
    finally:
        if t.get("helper"):
            try:
                await web.Web(task).close()
            except Exception:
                pass
    return 1
