"""What agents tell the user by voice: it always arrives, once, and it is the right words."""
import json
import os
import subprocess
import sys

import pytest
from test_agents import clean, d  # noqa: F401

from realtalk import config, events, skill
from realtalk.agents.base import IDLE, WORKING
from realtalk.agents.claude import Claude
from realtalk.desk import mail, write
from realtalk.engine import Engine


async def heard(d, busy=False):
    """One round of the clock: what would be spoken now."""
    out = []

    async def tell(batch):
        out.extend((t["id"], t["answer"]) for t in batch)
    d.look_at.clear()
    await d._round(tell, lambda: busy)
    return out


async def test_a_report_waits_until_it_can_be_heard_and_is_told_once(d):
    assert "as soon as it opens" in d.report("The build is green.", "lab")
    assert await heard(d, busy=True) == []
    d.report("And it is online.", "lab")
    assert [w for _, w in await heard(d)] == ["The build is green.", "And it is online."]           # together, in one go
    assert await heard(d) == []
    assert "already" in d.report("And it is online.", "lab") and await heard(d) == []
    assert "from lab" in d.inbox()
    with pytest.raises(ValueError):
        d.report("  ")
    with pytest.raises(ValueError, match="no task"):
        d.report("x", task="t99")


async def test_a_task_can_be_reported_again_when_the_rest_of_it_ends(d):
    write(kind="task", to="fake:a1", to_name="Backend", text="deploy", how="message", state="delivered")
    d.report("It is building.", task="t1")
    assert await heard(d) == [("t1", "It is building.")]
    d.report("It is online.", task="T1", details="42 files")
    assert await heard(d) == [("t1", "It is online.")]
    assert mail()["t1"]["details"] == "42 files"


async def test_the_words_the_voice_gets(d, monkeypatch):
    e = Engine(silent=True, mic=False)
    e.desk, got = d, []

    async def event(text, shown=None, who="", act=False):
        got.append((text, shown))
    monkeypatch.setattr(e, "event", event)
    events.connect("lab", agent="fake:a1")
    write(kind="task", to="fake:a1", to_name="A very long session title", text="fix the volume", how="message", state="answered", answer="Fixed.")
    write(kind="task", to="fake:a1", to_name="A very long session title", text="and test it", how="message", state="answered", answer="Fixed.")
    d.report("Not tried on a phone.", "lab", details="the list of phones")
    await e._answered(list(mail().values()))
    (text, shown), = got
    assert text.count("Fixed.") == 1 and "lab finished task t1" in text and "A very long" not in text
    assert "Report from lab" in text and "only if the user asks:\nthe list of phones" in text and "never drop those" in text
    assert "the list of phones" not in shown


def row(kind, text, t, stop=None, **more):
    m = {"role": kind, "content": text if kind == "user" else [{"type": "text", "text": text}]}
    return json.dumps({"type": kind, "timestamp": f"2026-12-23T16:{t:02d}:00Z", "message": m | ({"stop_reason": stop} if stop else {}), **more})


async def test_the_answer_to_a_long_task_is_the_end_of_the_turn_not_something_said_on_the_way(tmp_path):
    """This happened: a task came in the middle of a turn, the conversation grew by megabytes, notices came in between, and the answer was never found."""
    folder = tmp_path / "projects/x"
    folder.mkdir(parents=True)
    def big(t): return [json.dumps({"type": "progress", "timestamp": f"2026-12-23T16:{t}:00Z", "data": "x" * 9000}) for _ in range(300)]
    rows = [row("user", "old", 1), *big(10), row("user", "[realtalk task t1] find the volume bug", 12), row("assistant", "Looking.", 13, "tool_use"), *big(13),
            row("user", "This session is being continued from a previous conversation", 14, isCompactSummary=True), row("user", "[SYSTEM NOTIFICATION - NOT USER INPUT] a test ended", 15),
            row("user", "Tool loaded.", 16), row("assistant", "Two leads.", 17, "tool_use"), *big(18)]
    file = folder / "s.jsonl"
    file.write_text("\n".join(rows) + "\n")
    from realtalk.agents.base import Agent
    c, a = Claude(tmp_path), Agent("claude", "s", state=WORKING, live=True)
    since = 1798042320.0 - 5                                            # 16:12
    from datetime import datetime
    since = datetime.fromisoformat("2026-12-23T16:12:00+00:00").timestamp() - 5
    assert not [t for t in await c.since(a, since) if t.get("end")]
    file.write_text(file.read_text() + row("assistant", "It was my own test. Fixed.", 30, "end_turn") + "\n" + row("user", "thanks", 31) + "\n" + row("assistant", "Sure.", 32, "end_turn") + "\n")
    said = await c.since(a, since)
    assert any("[realtalk task t1]" in t["text"] for t in said) and next(t["text"] for t in said if t.get("end")) == "It was my own test. Fixed."
    assert not any("continued from" in t["text"] or "SYSTEM NOTIF" in t["text"] for t in said)


async def test_a_middle_line_is_never_read_out_as_the_answer(d):
    h = d.harnesses["fake"]
    await d.delegate("backend", "big job")
    h.here[0].state = WORKING
    h.talk["a1"] += [{"who": "assistant", "text": "Two leads.", "t": 0, "end": False}, {"who": "user", "text": "a notice", "t": 0}, {"who": "assistant", "text": "Checking.", "t": 0, "end": False}]
    await d.refresh()
    for _ in range(3):
        await d.answer_of("t1", mail()["t1"])
    assert mail()["t1"]["state"] == "delivered"
    h.talk["a1"].append({"who": "assistant", "text": "All fixed.", "t": 0, "end": True})
    await d.answer_of("t1", mail()["t1"])
    assert (mail()["t1"]["state"], mail()["t1"]["answer"]) == ("answered", "All fixed.")
    h.here[0].state = IDLE


def test_the_command_and_who_is_speaking(d, monkeypatch):
    run = lambda *a, stdin="": subprocess.run([sys.executable, "-m", "realtalk.cli", *a], capture_output=True, text=True, input=stdin, cwd=str(config.ROOT), env={**os.environ, "CLAUDE_CODE_SESSION_ID": "s-1"})
    events.connect("lab", agent="claude:s-1")
    assert run("report", "Done,", "all of it.", "--details", "-", stdin="line one\nline two").returncode == 0
    r = mail()["r1"]
    assert (r["to_name"], r["answer"], r["details"], r["to"]) == ("lab", "Done, all of it.", "line one\nline two", "claude:s-1")
    assert run("report", "--from", "night shift", "-", stdin="from a pipe").returncode == 0 and mail()["r2"]["to_name"] == "night shift"
    assert run("report").returncode == 1 and run("report", "--task", "t9", "x").returncode == 1
    guide = run("skill").stdout
    assert guide.startswith("# Working with realtalk") and "realtalk report" in guide


def test_the_guide_goes_to_every_harness_and_never_over_something_else(d, tmp_path, monkeypatch, capsys):
    h = d.harnesses["fake"]
    h.skills = str(tmp_path / "home/skills")
    monkeypatch.setattr(skill.agents, "load", lambda note=None: {"fake": h})
    assert skill.install() == 1                                        # that harness has never been set up here
    (tmp_path / "home").mkdir()
    assert skill.install() == 0 and skill.install() == 0
    for name in ("realtalk", "rtalk"):
        assert "Working with realtalk" in (tmp_path / "home/skills" / name / "SKILL.md").read_text()
    (tmp_path / "home/skills/realtalk").unlink()
    (tmp_path / "home/skills/realtalk").mkdir()
    skill.install()
    assert "left alone" in capsys.readouterr().out and not (tmp_path / "home/skills/realtalk/SKILL.md").exists()


def test_the_guide_only_names_commands_that_exist():
    import re
    from realtalk import cli
    text = (skill.HERE / "SKILL.md").read_text()
    for cmd in set(re.findall(r"(?<!\[)realtalk ([a-z]+)(?= |`|\n)", "\n".join(re.findall(r"`[^`]+`|```bash.*?```", text, re.S)))):
        assert f"realtalk {cmd}" in cli.__doc__ or f"{cmd} |" in cli.__doc__ or f"| {cmd}" in cli.__doc__, cmd


@pytest.mark.parametrize("said,phantom", [("הדיבור הוא באנגלית", True), ("הדיבור הוא בעברית או באנגלית", True), ("The speech is in English.", True), ("הדיבור שלה באנגלית מצוין", False), ("תגיד לו שהדיבור הוא באנגלית", False), ("השיחה הייתה טובה", False)])
def test_the_hint_said_by_nobody(said, phantom):
    from realtalk.hearing import not_speech
    assert bool(not_speech(said, config.DEFAULTS["transcribe_prompt"])) == phantom


async def test_a_question_can_be_answered_by_voice(monkeypatch):
    import asyncio
    from realtalk.quick import Refused
    e, got = Engine(silent=True, mic=False), []

    async def event(text, shown=None, who="", act=False):
        got.append(text)
    monkeypatch.setattr(e, "event", event)
    with pytest.raises(Refused, match="no question"):
        e.chosen("yes")
    asked = asyncio.create_task(e.command({"cmd": "ask", "text": "Which database?", "options": ["Small and cheap", "Big one"], "from": "lab"}))
    await asyncio.sleep(0.05)
    assert "lab is waiting" in got[0] and "Small and cheap; Big one" in got[0]
    with pytest.raises(Refused, match="do not guess"):
        e.chosen("the middle")
    assert "passed on" in e.chosen("big") and (await asked)["text"] == "Big one"


def test_run_takes_a_file_or_the_script_itself(tmp_path, monkeypatch, capsys):
    """`realtalk run "1 + 1"` ended in a traceback: it took the script for the name of a file."""
    import pytest

    from realtalk import cli, control
    sent = []
    def leave(code):
        raise SystemExit(code)
    monkeypatch.setattr(cli.os, "_exit", leave)                # it leaves at once, and would take the tests with it
    monkeypatch.setattr(control, "running", lambda: True)
    monkeypatch.setattr(control, "request", lambda message, *_: sent.append(message["args"]) or {"ok": True, "text": "done"})
    kept = tmp_path / "hello.txt"
    kept.write_text("say('hi')", encoding="utf-8")
    for given in ([str(kept)], ["1 + 1"], ["--background", "wait(2)"]):
        monkeypatch.setattr("sys.argv", ["realtalk", "run", *given])
        with pytest.raises(SystemExit) as end:
            cli.main()
        assert not end.value.code
    assert [(a["code"], a["background"], a["name"]) for a in sent] == [("say('hi')", False, "hello.txt"), ("1 + 1", False, ""), ("wait(2)", True, "")], sent
    monkeypatch.setattr("sys.argv", ["realtalk", "run", "not-there.py"])
    with pytest.raises(SystemExit) as end:
        cli.main()
    assert end.value.code == 1 and "there is no file" in capsys.readouterr().err and len(sent) == 3
