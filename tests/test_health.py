"""Things are broken here on purpose. One thing that fails must never stop the rest, and it must reach whoever repairs it by itself."""
import asyncio
import json

import pytest
from test_agents import Fake

from realtalk import agents, config, events, health
from realtalk import engine as engine_mod
from realtalk.config import Settings
from realtalk.engine import Engine


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for f in ("errors.jsonl", "errors-sent.json", "events.jsonl", "history.jsonl", "settings.json", "mail.jsonl"):
        config.path(f).unlink(missing_ok=True)
    for f in (config.HOME / "listeners").glob("*") if (config.HOME / "listeners").exists() else []:
        f.unlink()
    health.seen.clear()
    monkeypatch.setattr(health, "note", lambda *a: None)


class Line:
    """OpenAI, played by a list of messages."""
    def __init__(self, *messages, end=True):
        self.messages, self.end, self.sent, self.closed = list(messages), end, [], False

    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def send(self, raw): self.sent.append(json.loads(raw))
    async def close(self): self.closed = True

    def __aiter__(self): return self

    async def __anext__(self):
        if self.messages:
            await asyncio.sleep(0)
            return self.messages.pop(0)
        while not self.closed and not self.end:
            await asyncio.sleep(0.01)
        raise StopAsyncIteration


@pytest.fixture
def go(monkeypatch):
    """Runs a real engine over pretend lines, one after the other."""
    monkeypatch.setattr(agents, "load", lambda note=None: {"fake": Fake()})
    monkeypatch.setattr(engine_mod.auth, "token", lambda: "t")
    lines = []
    monkeypatch.setattr(engine_mod.websockets, "connect", lambda *a, **k: lines.pop(0) if lines else Line(end=False))
    made = []

    def start(*given):
        lines.extend(given)
        e = Engine(Settings(), silent=True, mic=False)
        e.notes = []
        e.listen(lambda k, d: e.notes.append(d["text"]) if k == "note" else None)
        e.main = asyncio.create_task(e.run())
        made.append(e)
        return e
    yield start
    for e in made:
        e.closing = True
        e.main.cancel()
        [t.cancel() for t in e.jobs]


async def until(test, secs=4):
    for _ in range(int(secs / .01)):
        if test():
            return True
        await asyncio.sleep(.01)
    return False


READY = json.dumps({"type": "session.updated"})
said = lambda t, i="i1": json.dumps({"type": "conversation.item.input_audio_transcription.completed", "item_id": i, "transcript": t})
wrong = lambda: [r["what"] for r in health.seen.values()]


async def test_what_froze_it_for_real(go, monkeypatch):
    """Writing the event of a sentence failed, and that ended the line to OpenAI for good, while the screen said connected."""
    def broken(*a, **k):
        raise UnicodeDecodeError("utf-8", b"\x80", 0, 1, "invalid start byte")
    monkeypatch.setattr(events, "publish", broken)
    line = Line(READY, said("first"), said("second", "i2"), end=False)
    e = go(line)
    assert await until(lambda: len([r for r in e.past() if r["who"] == "user"]) == 2)          # the sentence after it was heard as if nothing had been
    assert not e.main.done() and e.connected and "UnicodeDecodeError" in wrong()[0]


async def test_a_message_that_cannot_be_handled_does_not_end_the_line(go, monkeypatch):
    real = Engine._heard

    async def heard(self, item, text):
        if text == "poison":
            raise KeyError("boom")
        await real(self, item, text)
    monkeypatch.setattr(Engine, "_heard", heard)
    e = go(Line(READY, "this is not json", said("poison"), said("fine", "i2"), end=False))
    assert await until(lambda: any(r["text"] == "fine" for r in e.past())) and not e.main.done() and len(health.seen) == 2


async def test_whatever_ends_the_line_there_is_a_new_one(go, monkeypatch):
    class Bad(Line):
        async def __anext__(self):
            raise ZeroDivisionError("nobody expected this")
    e = go(Bad(), Line(READY, said("still here"), end=False))
    assert await until(lambda: any(r["text"] == "still here" for r in e.past())) and "ZeroDivisionError" in wrong()[0]


async def test_a_loop_that_dies_is_started_again(go, monkeypatch):
    n = []

    async def tick(self):
        n.append(1)
        if len(n) < 3:
            raise AttributeError("gone")
        await asyncio.sleep(99)
    monkeypatch.setattr(Engine, "_tick", tick)
    e = go(Line(READY, end=False))
    assert await until(lambda: len(n) == 3) and not e.loops["the clock"].done()
    assert health.seen and list(health.seen.values())[0]["count"] == 2


async def test_the_model_always_gets_an_answer_from_a_tool(go, monkeypatch):
    call = {"type": "function_call", "status": "completed", "name": "clipboard", "call_id": "c1", "arguments": "{}"}
    line = Line(READY, json.dumps({"type": "response.done", "response": {"id": "r1", "status": "completed", "output": [call]}}), end=False)
    e = go()
    await asyncio.sleep(.05)

    async def broken(a):
        raise LookupError("inside")
    e.tools.t_clipboard = broken
    e.listeners.append(lambda k, d: 1 / 0 if k == "tool" else None)                            # and the screen breaks as well
    monkeypatch.setattr(events, "publish", lambda *a, **k: 1 / 0)
    e.ws = line
    await e._run_tools([call])
    out = next(s["item"] for s in line.sent if s.get("item", {}).get("type") == "function_call_output")
    assert out["call_id"] == "c1" and "broke inside realtalk" in out["output"] and e.working == 0
    assert any(s["type"] == "response.create" for s in line.sent)                              # and it is asked to go on
    assert any("LookupError" in w for w in wrong()) and sum("ZeroDivisionError" in w for w in wrong()) >= 2


async def test_an_answer_that_never_comes_opens_a_new_line_and_asks_again(go, monkeypatch):
    monkeypatch.setattr(Engine, "STUCK", 0.3)
    first, second = Line(READY, end=False), Line(READY, end=False)
    e = go(first, second)
    assert await until(lambda: e.connected)
    await e.type("are you there?")
    assert await until(lambda: any(s["type"] == "response.create" for s in second.sent)), "the question was not asked again"
    assert first.closed and any("no answer from OpenAI" in w for w in wrong())


async def test_a_broken_addon_does_not_stop_it_from_opening(monkeypatch):
    config.path("harnesses").mkdir(exist_ok=True)
    (config.path("harnesses") / "bad.json").write_text("{not json")
    try:
        e, seen = Engine(Settings(), silent=True, mic=False), []
        e.listen(lambda k, d: seen.append(d["text"]))
        assert any("bad.json was not loaded" in t for t in seen)
    finally:
        (config.path("harnesses") / "bad.json").unlink()


def test_the_same_error_is_one_error():
    shown = []
    health.note = lambda t, level: shown.append(t)

    def fail(n):
        try:
            {}[n]
        except KeyError as why:
            return health.report(why, "a place", {"n": n})
    assert len({fail(i) for i in range(30)}) == 1 and len(shown) == 1
    assert list(health.seen.values())[0]["count"] == 30 and len(config.rows("errors.jsonl")) == 4 and "×30" not in health.lines() and "a place" in health.lines()
    assert health.report("only words", "elsewhere") and len(health.seen) == 2
    assert health.report(None, None) is not None                                              # and reporting itself never fails


async def test_an_error_reaches_whoever_repairs_it_once_and_is_kept_until_then(go):
    events.connect("lab", agent="fake:a1")
    e = go(Line(READY, end=False))
    fake = e.desk.harnesses["fake"]
    fake.here[0].live = False                                                                  # it is not there now
    health.report(ValueError("the first"), "somewhere", "what was going on")
    await asyncio.sleep(1.8)
    assert not fake.got
    fake.here[0].live = True
    assert await until(lambda: fake.got, 6)
    (who, text), = fake.got
    assert who == "a1" and "[realtalk error" in text and "the first" in text and "what was going on" in text and "realtalk update" in text
    health.report(ValueError("the first"), "somewhere")
    await asyncio.sleep(2)
    assert len(fake.got) == 1 and json.loads(config.path("errors-sent.json").read_text())       # not twice, also after a restart
    e.settings.set("errors_to", "")
    health.report(KeyError("x"), "elsewhere")
    await asyncio.sleep(1.8)
    assert len(fake.got) == 1


async def test_what_fails_on_the_screen_does_not_close_it(monkeypatch):
    from realtalk.tui import Main, RealTalk
    monkeypatch.setattr(agents, "load", lambda note=None: {"fake": Fake()})

    async def quiet(self): await asyncio.sleep(99)
    monkeypatch.setattr(Engine, "run", quiet)
    e = Engine(Settings(), silent=True, mic=False)
    app = RealTalk(e)
    async with app.run_test() as pilot:
        real, n = Main.tick, []

        def tick(self):
            n.append(1)
            if len(n) in (3, 5):
                raise IndexError("a drawing mistake")
            real(self)
        monkeypatch.setattr(Main, "tick", tick)
        assert await until(lambda: len(n) > 12), len(n)
        await pilot.press("u")
        assert app.is_running and e.settings.hood == "full" and any("IndexError" in w for w in wrong())


async def test_a_line_that_ended_for_good_is_opened_again(go, monkeypatch):
    """Also one that was opened by the code from before an update, which an update cannot reach."""
    monkeypatch.setattr(Engine, "_keep_line", lambda self: asyncio.sleep(0))
    e = go()
    await until(lambda: e.lining == "ended")
    monkeypatch.undo()
    monkeypatch.setattr(engine_mod.auth, "token", lambda: "t")
    monkeypatch.setattr(engine_mod.websockets, "connect", lambda *a, **k: Line(READY, end=False))
    assert await until(lambda: e.connected) and e.lining == "open"
    e.lining = "old"                                                       # as after an update, with the old task gone
    e.connected = False
    assert await until(lambda: e.connected and e.lining == "open")


async def test_the_list_of_what_was_asked_for_is_beside_the_conversation(monkeypatch):
    from realtalk import asks
    from realtalk.tui import RealTalk
    monkeypatch.setattr(agents, "load", lambda note=None: {"fake": Fake()})

    async def quiet(self): await asyncio.sleep(99)
    monkeypatch.setattr(Engine, "run", quiet)
    config.path("asks.json").unlink(missing_ok=True)
    asks.put(None, "done", text="The first thing")
    asks.put(None, "working", text="משהו בעברית")
    e = Engine(Settings(), silent=True, mic=False)
    app = RealTalk(e)
    async with app.run_test(size=(150, 40)) as pilot:
        await pilot.pause(.3)
        pane = lambda: str(app.screen.query_one("#asks-list").render())
        assert app.screen.query_one("#asks").display and "The first thing" in pane() and "IN WORK NOW" in pane()
        asks.put(2, "done", "tried")
        await pilot.pause(.3)
        assert "IN WORK NOW" not in pane() and "DONE  2" in pane()                       # by itself
        await pilot.press("c")
        await pilot.pause(.2)
        assert not app.screen.query_one("#asks").display
        await pilot.press("c")
        await pilot.resize_terminal(90, 30)
        await pilot.pause(.3)
        assert not app.screen.query_one("#asks").display                                 # a narrow window is for the conversation
    assert not health.seen, health.seen
    with pytest.raises(ValueError):
        asks.put(1, "perfect")
    config.path("asks.json").unlink()
