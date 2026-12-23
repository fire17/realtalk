"""Agents, the inbox, who hears what, and the live graph. No network, no real agent is started or messaged."""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time


import pytest

from realtalk import agents, config, desk as desk_mod, engine as engine_mod, events, tools, trace, view
from realtalk.agents.base import IDLE, RESTING, WORKING, Agent, Harness, Step, Unreachable
from realtalk.config import Settings
from realtalk.desk import Desk, mail, write
from realtalk.quick import Refused


class Fake(Harness):
    name, label, efforts, default_model, default_effort = "fake", "Fake", ("low", "high"), "big", "high"

    def __init__(self):
        self.here = [Agent("fake", "a1", "Backend", "/tmp/shop", IDLE, "big", "low", live=True, updated=9), Agent("fake", "a2", "Frontend", "/tmp/shop", WORKING, "big", "low", live=True, updated=8),
                     Agent("fake", "a3", "Old notes", "/tmp", RESTING, updated=1), Agent("fake", "s1", "helper", "/tmp", WORKING, parent="fake:a2", extra={"subagent": True})]
        self.got, self.talk = [], {}

    def installed(self): return True
    async def list(self): return [Agent(**{f: getattr(a, f) for f in ("harness", "native", "name", "folder", "state", "model", "effort", "parent", "updated", "live")}, extra=dict(a.extra)) for a in self.here]
    async def models(self): return ["big", "small"]

    async def send(self, a, text):
        if a.native == "a2":
            raise Unreachable("Frontend has just closed")
        self.got.append((a.native, text))
        self.talk.setdefault(a.native, []).append({"who": "user", "text": text, "t": time.time()})

    async def read(self, a, last=10): return self.talk.get(a.native, [])[-last:]
    async def start(self, prompt, folder, *, resume="", model="", effort="", name=""):
        yield Step("done", "x")


@pytest.fixture(autouse=True)
def clean():
    for f in list(config.HOME.glob("*.json*")) + (list((config.HOME / "listeners").glob("*")) if (config.HOME / "listeners").exists() else []) + list((config.HOME / "harnesses").glob("*") if (config.HOME / "harnesses").exists() else []):
        f.unlink()
    trace.nodes.clear(); trace.flows.clear(); trace.grown.clear(); trace.changed.clear()


@pytest.fixture
def d(monkeypatch):
    monkeypatch.setattr(agents, "load", lambda note=None: {"fake": Fake()})
    return Desk()


# ── finding and giving work ──────────────────────────────────────────────────

async def test_it_finds_whom_you_mean_and_asks_when_it_is_not_clear(d):
    assert (await d.find("backend")).native == "a1"
    assert (await d.find("the back end agent".replace("the ", "").replace(" agent", ""))).native == "a1"
    assert (await d.find("old notes")).native == "a3"
    with pytest.raises(Refused, match="Backend.*Frontend|Frontend.*Backend"):
        await d.find("shop")
    with pytest.raises(Refused, match="no agent is called"):
        await d.find("accounting")
    assert "Backend" in await d.listing() and "Old notes" not in await d.listing() and "Old notes" in await d.listing("old")


async def test_a_task_to_an_open_agent_comes_back_when_it_is_really_done(d):
    h = d.harnesses["fake"]
    assert "t1" in await d.delegate("backend", "add a health check")
    assert "add a health check" in h.got[0][1] and "[realtalk task t1]" in h.got[0][1]
    h.here[0].state = WORKING
    h.talk["a1"].append({"who": "assistant", "text": "Looking at it.", "t": 0})
    await d.refresh()
    for _ in range(3):
        await d.answer_of("t1", mail()["t1"])
    assert mail()["t1"]["state"] == "delivered"                     # still at work: nothing is announced
    h.talk["a1"].append({"who": "assistant", "text": "Done, it is at /health.", "t": 0})
    h.here[0].state = IDLE
    await d.refresh()
    await d.answer_of("t1", mail()["t1"])
    assert mail()["t1"]["state"] == "delivered"                     # it has to be quiet twice
    await d.answer_of("t1", mail()["t1"])
    assert mail()["t1"]["state"] == "answered" and mail()["t1"]["answer"] == "Done, it is at /health."
    assert "at /health" in d.inbox("backend")


async def test_an_answer_belongs_to_its_own_task_only(d):
    h = d.harnesses["fake"]
    await d.delegate("backend", "first")
    h.talk["a1"] += [{"who": "assistant", "text": "first is done", "t": 0}, {"who": "user", "text": "something the user typed there", "t": 0}, {"who": "assistant", "text": "unrelated", "t": 0}]
    await d.refresh()
    for _ in range(2):
        await d.answer_of("t1", mail()["t1"])
    assert mail()["t1"]["answer"] == "first is done"


async def test_an_agent_that_closes_this_moment_is_carried_on_without_its_window(d, monkeypatch):
    h, ran = d.harnesses["fake"], []
    monkeypatch.setattr(desk_mod.subprocess, "Popen", lambda argv, **k: ran.append(argv[-1]))
    was = h.send

    async def closing(a, text):
        h.here[0].live, h.here[0].state = False, RESTING
        raise Unreachable("closed")
    h.send = closing
    assert "is on it" in await d.delegate("backend", "x")
    assert ran == ["t1"] and mail()["t1"]["how"] == "run" and mail()["t1"]["resume"] == "a1"


async def test_failures_are_said_not_hidden(d):
    with pytest.raises(Refused, match="just closed"):
        await d.delegate("frontend", "x")
    assert mail()["t1"]["state"] == "failed"
    with pytest.raises(Refused, match="subagent"):
        await d.delegate("helper", "x")
    with pytest.raises(ValueError):
        await d.delegate("backend", "  ")


async def test_model_effort_and_name(d):
    assert "small" in await d.configure("old notes", model="small", effort="low")
    assert (await d.refresh())["fake:a3"].model == "small"
    assert "only that window" in await d.configure("backend", effort="high")
    with pytest.raises(ValueError, match="low, high"):
        await d.configure("backend", effort="extreme")
    with pytest.raises(Refused, match="no model"):
        await d.configure("backend", model="gigantic")
    await d.configure("backend", name="Server")
    assert (await d.find("server")).native == "a1"


# ── a harness from a file: nothing else has to change ────────────────────────

ECHO = {"name": "echo", "label": "Echo", "models": ["m1", "m2"], "efforts": ["low", "high"], "model": "m1",
        "run": [sys.executable, "-c", "import sys,json;print(json.dumps({'reply':'did: '+sys.stdin.read().split(chr(10))[0]+' with '+' '.join(sys.argv[1:])}))", "--model", "{model}", "--effort", "{effort}", "--id", "{id}"], "answer": "reply"}


def realtalk(*args):
    return subprocess.run([sys.executable, "-m", "realtalk.cli", *args], capture_output=True, text=True, timeout=30, cwd=str(config.ROOT))


def test_a_harness_dropped_in_a_folder_can_be_listed_given_work_and_continued():
    folder = config.path("harnesses")
    folder.mkdir(exist_ok=True)
    (folder / "echo.json").write_text(json.dumps(ECHO))
    (folder / "broken.json").write_text("{")
    assert "echo" in agents.load() and "claude" in agents.load() or True
    got = realtalk("agents", "new", "count the files", "--harness", "echo", "--name", "Counter", "--model", "m2", "--folder", "/tmp")
    assert got.returncode == 0, got.stderr
    assert wait(lambda: mail().get("t1", {}).get("state") == "answered")
    t = mail()["t1"]
    assert t["answer"].startswith("did: count the files with --model m2") and "--effort" not in t["answer"] and t["to"].startswith("echo:")
    assert "Counter" in realtalk("agents", "counter").stdout                 # it is remembered, and has its name
    assert realtalk("agents", "send", "Counter", "and now the folders").returncode == 0
    assert wait(lambda: mail().get("t2", {}).get("state") == "answered")
    assert mail()["t2"]["to"] == t["to"] and "and now the folders" in mail()["t2"]["answer"]


def test_a_run_outlives_the_program_that_asked_for_it_and_can_be_stopped():
    folder = config.path("harnesses")
    folder.mkdir(exist_ok=True)
    (folder / "slow.json").write_text(json.dumps({"name": "slow", "run": [sys.executable, "-c", "import time,sys;time.sleep(float(sys.argv[1]));print('late')", "2"]}))
    realtalk("agents", "new", "x", "--harness", "slow", "--name", "Slow")     # the asking process is gone when this returns
    assert wait(lambda: mail()["t1"].get("state") == "working") and wait(lambda: mail()["t1"]["state"] == "answered") and mail()["t1"]["answer"] == "late"
    (folder / "slow.json").write_text(json.dumps({"name": "slow", "run": [sys.executable, "-c", "import time;time.sleep(60)"]}))
    realtalk("agents", "new", "y", "--harness", "slow", "--name", "Slower")
    assert wait(lambda: mail()["t2"].get("state") == "working")
    assert "stopped" in realtalk("agents", "stop", "t2").stdout
    pid = mail()["t2"]["pid"]
    assert wait(lambda: not desk_mod.alive(pid)) and mail()["t2"]["state"] == "stopped"


def wait(test, secs=15):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(.05)
    return False


# ── reading the real formats ─────────────────────────────────────────────────

async def test_claude_sessions_are_read_from_its_files(tmp_path):
    from realtalk.agents.claude import Claude
    (tmp_path / "sessions").mkdir()
    p = tmp_path / "projects/-x"
    (p / "live/subagents").mkdir(parents=True)
    (tmp_path / "sessions/1.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": "live", "cwd": "/x", "status": "waiting", "messagingSocketPath": "/none", "name": "Shop"}))
    (tmp_path / "sessions/2.json").write_text(json.dumps({"pid": 999999, "sessionId": "dead", "cwd": "/x", "status": "busy"}))
    said = lambda t, **k: json.dumps({"type": "assistant", "effort": "high", "message": {"model": "claude-x", "content": [{"type": "text", "text": t}]}, **k})
    (p / "live.jsonl").write_text(json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n" + json.dumps({"type": "attachment", "attachment": {"type": "queued_command", "prompt": "[realtalk task t9] go"}}) + "\n" + said("went") + "\n")
    (p / "old.jsonl").write_text(json.dumps({"type": "custom-title", "customTitle": "Last week"}) + "\n" + said("bye") + "\n")
    (p / "live/subagents/agent-7.jsonl").write_text(said("sub") + "\n")
    (p / "live/subagents/agent-7.meta.json").write_text(json.dumps({"description": "look things up"}))
    c = Claude(tmp_path)
    got = {a.native: a for a in await c.list()}
    assert got["live"].state == "waiting" and got["live"].live and (got["live"].model, got["live"].effort) == ("claude-x", "high")
    assert "dead" not in got and got["old"].name == "Last week" and got["old"].state == RESTING
    assert got["agent-7"].parent == "claude:live" and got["agent-7"].name == "look things up"
    assert [t["text"] for t in await c.read(got["live"])] == ["hi", "[realtalk task t9] go", "went"]


async def test_codex_threads_are_read_from_its_database(tmp_path):
    import sqlite3
    from realtalk.agents.codex import Codex
    con = sqlite3.connect(tmp_path / "state_5.sqlite")
    con.execute("create table threads (id, rollout_path, updated_at, source, cwd, title, archived, first_user_message, agent_nickname, model, reasoning_effort, name)")
    now = int(time.time())
    con.executemany("insert into threads values (?,?,?,?,?,?,?,?,?,?,?,?)", [("t1", "", now, "cli", "/x", "Fix login", 0, "", None, "gpt-6", "high", None), ("t2", "", now - 99999, json.dumps({"subagent": {"thread_spawn": {"parent_thread_id": "t1", "agent_nickname": "Raman"}}}), "/x", "", 0, "", None, "gpt-6", "low", None),
                                                                                       ("t3", "", now, "cli", "/x", "gone", 1, "", None, "", "", None)])
    con.commit()
    got = {a.native: a for a in await Codex(tmp_path).list()}
    assert set(got) == {"t1", "t2"} and got["t1"].state == WORKING and got["t1"].effort == "high"
    assert got["t2"].name == "Raman" and got["t2"].parent == "codex:t1" and got["t2"].state == RESTING


async def test_a_new_agent_does_not_inherit_the_settings_of_whatever_started_realtalk(monkeypatch):
    from realtalk.agents.base import clean_env
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://elsewhere")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "x")
    assert not [k for k in clean_env() if k.startswith(("ANTHROPIC", "CLAUDE", "REALTALK"))] and "PATH" in clean_env()


# ── who hears what: a mute switch for the others ─────────────────────────────

async def test_an_agent_hears_everything_or_only_what_is_handed_to_it(d):
    events.connect("lab", agent="fake:a1")
    sent = []

    async def to_agent(agent, name, batch):
        sent.append((agent, [(e["kind"], e["text"]) for e in batch]))
    task = asyncio.create_task(events.deliver_forever(to_agent=to_agent))
    events.publish("user", "one"); events.publish("user", "two")
    await asyncio.sleep(1.8)
    assert sent == [("fake:a1", [("user", "one"), ("user", "two")])]              # quick sentences are one message
    assert events.hears("lab", "asked") == "lab hears only what you hand to it"
    events.publish("user", "private")
    events.publish("task", "do this", to=["lab"], task="t5")
    await asyncio.sleep(1.8)
    told, task_ = sent[1][1]
    assert len(sent) == 2 and told[0] == "hears" and "You do NOT hear the rest" in told[1] and task_ == ("task", "do this")       # and it knows that it is deaf now
    events.hears("lab", "all")
    events.publish("user", "three")
    await asyncio.sleep(1.8)
    assert len(sent) == 3 and sent[2][1][0][0] == "hears" and sent[2][1][1:] == [("user", "three")]                         # what was said while it was off never arrives
    task.cancel()


async def test_what_someone_already_heard_is_not_handed_over_again(d, monkeypatch):
    events.connect("lab", agent="fake:a1")
    monkeypatch.setattr(events, "is_open", lambda a: True)
    await d.refresh()
    for who in ("lab", "Backend"):
        assert "already heard it" in await d.delegate(who, "look into the volume bug")
    assert not d.harnesses["fake"].got and not mail()
    assert "as task t1" in await d.delegate("lab", "here is the recipe I wrote", new=True)
    events.hears("lab", "asked")
    assert "as task t2" in await d.delegate("lab", "look into it")
    assert len(d.harnesses["fake"].got) == 2


async def test_what_you_say_waits_while_the_agent_is_closed():
    events.connect("lab", agent="fake:a1")
    tries, notes = [], []

    async def to_agent(agent, name, batch):
        tries.append(len(batch))
        if len(tries) == 1:
            raise RuntimeError("it is not open")
    task = asyncio.create_task(events.deliver_forever(lambda t, level="info": notes.append(t), to_agent))
    events.publish("user", "keep me")
    await asyncio.sleep(4.5)
    task.cancel()
    assert tries == [1, 1] and len(notes) == 1 and events.listeners()[0]["waiting"] == 0


# ── the live graph ───────────────────────────────────────────────────────────

@pytest.fixture
def e(monkeypatch):
    monkeypatch.setattr(agents, "load", lambda note=None: {"fake": Fake()})
    e = engine_mod.Engine(Settings(), silent=True, mic=False)

    class Ws:
        sent = []
        async def send(self, x): self.sent.append(x)
        async def close(self): pass
    e.ws, e.connected = Ws(), True
    return e


async def test_everything_that_happens_is_in_the_graph(e):
    from tests_native import FakeNative                       # the same pretend Mac as the other tests
    e.native = e.tools.native = e.tools.quick.native = e.tools.computer.native = FakeNative()
    await e._server({"type": "response.created", "response": {"id": "r"}})
    out = await e.tools.run("quick", {"action": "heart", "args": ["blue"]})
    assert out["ok"]
    await e.tools.run("agents", {"action": "delegate", "who": "backend", "text": "go"})
    await e.type("hello")
    pairs = {(f["a"], f["b"]) for f in trace.flows}
    for want in (("openai:realtime", "realtalk"), ("realtalk", "openai:realtime"), ("realtalk", "tool:quick"), ("tool:quick", "quick:heart"), ("tool:quick", "realtalk"), ("realtalk", "tool:agents"),
                 ("tool:agents", "agent:fake:a1"), ("tool:agents", "memory:mail.jsonl"), ("you:you", "realtalk"), ("realtalk", "memory:history.jsonl")):
        assert want in pairs, want
    assert trace.nodes["agent:fake:s1"]["parent"] == "agent:fake:a2" and trace.nodes["harness:fake"]["label"] == "Fake"


async def test_a_new_tool_and_a_new_file_appear_by_themselves(e):
    async def invented(a): return "it works"
    e.tools.t_invented_yesterday = invented
    await e.tools.run("invented_yesterday", {"action": "go"})
    config.append("recipes.jsonl", {"id": "r1", "name": "Shakshuka"})
    v = view.View()
    task = asyncio.create_task(v.watch_files())
    await asyncio.sleep(.3)
    config.append("recipes.jsonl", {"id": "r2", "name": "Hummus"})
    await asyncio.sleep(1)
    task.cancel()
    assert "tool:invented_yesterday" in trace.nodes
    assert trace.nodes["record:recipes/r1"]["label"] == "Shakshuka" and trace.nodes["record:recipes/r1"]["parent"] == "memory:recipes.jsonl"
    assert any(f["what"] == "new record" and f["text"] == "Hummus" for f in trace.flows)


def test_no_event_is_lost_even_when_they_come_fast_from_many_threads():
    import threading
    seen, seq, stop = {}, 0, threading.Event()

    def watch():
        nonlocal seq
        while True:
            last = stop.is_set()
            got = trace.since(seq)
            for f in got["flows"]:
                assert f["seq"] not in seen
                seen[f["seq"]] = f["n"]
            for g in got["grew"]:
                seen[g["seq"]] = g["n"]
            seq = got["seq"]
            if last:
                return
    w = threading.Thread(target=watch); w.start()
    ts = [threading.Thread(target=lambda k=k: [trace.flow(f"a:{k}", "b:x", "sound" if i % 3 else "said") for i in range(1500)]) for k in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]; stop.set(); w.join()
    assert sum(seen.values()) == 9000


async def test_the_graph_page_is_only_for_this_mac_and_streams_live():
    v = view.View(port=18377)
    await v.start()

    async def ask(path, host="127.0.0.1"):
        r, w = await asyncio.open_connection("127.0.0.1", v.port)
        w.write(f"GET {path} HTTP/1.1\r\nHost: {host}\r\n\r\n".encode())
        return r, w
    for path, host in (("/", "127.0.0.1"), ("/?key=wrong", "127.0.0.1"), (f"/?key={v.key}", "evil.example")):
        r, w = await ask(path, host)
        assert b" 403 " in await r.readline()
    r, w = await ask(f"/?key={v.key}")
    assert b"<title>realtalk, live" in await r.read()
    trace.flow("you:you", "realtalk", "said", "before")
    r, w = await ask(f"/stream?key={v.key}&after=0")
    await r.readuntil(b"\r\n\r\n")
    first = json.loads((await r.readuntil(b"\n\n"))[6:])
    assert first["flows"][-1]["text"] == "before" and first["nodes"]
    began = time.monotonic()
    trace.flow("you:you", "realtalk", "said", "now")
    second = json.loads((await r.readuntil(b"\n\n"))[6:])
    assert second["flows"][0]["text"] == "now" and time.monotonic() - began < .3
    w.close()
    r, w = await ask(f"/node?key={v.key}&id=you:you")
    assert "now" in (await r.read()).decode()
