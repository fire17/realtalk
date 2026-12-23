"""Seeing it through, stopping when told to, and agents that can only speak."""
import asyncio
import json

import pytest

from realtalk import upkeep
from realtalk.config import Settings
from realtalk.engine import Engine
from tests_native import FakeNative


@pytest.fixture
def e(monkeypatch):
    e = Engine(Settings(), silent=True, mic=False)
    e.sent, e.connected, e.verdict, e.asked_about = [], True, "done", []

    async def send(kind, **body):
        e.sent.append((kind, body))
        return True

    async def think(instructions, text, timeout=40):
        e.asked_about.append(text)
        return e.verdict
    e.send, e.think = send, think
    e.native = e.tools.native = e.tools.quick.native = e.tools.computer.native = FakeNative()          # not the real screen
    monkeypatch.setattr(e, "past", lambda: [{"t": 1, "who": "user", "text": "five articles in a document"}])
    return e


def reply(text="", calls=()):
    return {"id": "r1", "status": "completed", "conversation_id": "c", "output": [{"id": "i1", "type": "message", "content": [{"transcript": text}]}] if text else [
        {"id": n, "type": "function_call", "status": "completed", "call_id": n, "name": n, "arguments": json.dumps(a)} for n, a in calls]}


async def settle(e):
    for _ in range(20):
        await asyncio.sleep(0)
    await asyncio.sleep(.02)
    for _ in range(100):                                         # a busy Mac takes longer; what is started here ends by itself
        if not [t for t in e.jobs if not t.done()]:
            break
        await asyncio.sleep(.01)


def asked_for(e):
    return [b.get("response") or {} for k, b in e.sent if k == "response.create"]


async def test_a_promise_without_an_action_is_not_left_there(e):
    """"I am starting it again, step by step", and then nothing."""
    e.verdict = "unfinished: nothing has been read yet; open cnn.com"
    await e._response_done(reply("בסדר, אני מתחיל את זה מחדש, צעד צעד"))
    await settle(e)
    assert len(asked_for(e)) == 1 and any("open cnn.com" in json.dumps(b) for k, b in e.sent if k == "conversation.item.create")
    for _ in range(2):                                           # it only talks, and does nothing
        e.asked = False
        await e._response_done(reply("אני ממשיך"))
        await settle(e)
    e.asked = False
    await e._response_done(reply("עדיין רץ"))
    await settle(e)
    assert asked_for(e)[-1] == {"tool_choice": "none"} and e.work is None and len(asked_for(e)) == 4      # then the user is told, and it ends
    assert "several tries brought nothing new" in json.dumps(e.sent[-2][1])


async def test_ordinary_talk_is_left_alone(e):
    await e._response_done(reply("עכשיו שמונה וחצי"))
    await settle(e)
    assert not e.asked_about and not asked_for(e) and e.work is None


async def test_a_word_from_the_user_does_not_end_the_work(e, monkeypatch):
    async def run(name, args):
        e.turns += 1                                             # the user says "okay" while it clicks
        return {"ok": True, "text": "clicked"}
    monkeypatch.setattr(e.tools, "run", run)
    await e._run_tools(reply(calls=[("computer", {"action": "click", "target": "Israel"})])["output"])
    assert e.work and not asked_for(e)                           # the answer to "okay" comes first
    e.verdict = "unfinished: four more articles; open the next one"
    await e._response_done(reply("מצוין"))
    await settle(e)
    assert len(asked_for(e)) == 1 and "tool click Israel: worked" in e.asked_about[0]
    e.asked, e.verdict = False, "done"
    await e._response_done(reply("סיימתי"))
    await settle(e)
    assert e.work is None and len(asked_for(e)) == 1


async def test_a_question_to_the_user_is_waited_for(e):
    e.work, e.verdict = {"did": [], "idle": 0, "looks": 0}, "waiting: which profile"
    await e._response_done(reply("לאיזה פרופיל להיכנס?"))
    await settle(e)
    assert e.work and not asked_for(e)


async def test_stop_means_stop(e, monkeypatch):
    began, go = asyncio.Event(), asyncio.Event()

    async def run(name, args):
        began.set()
        await go.wait()
        return {"ok": True, "text": "clicked"}
    monkeypatch.setattr(e.tools, "run", run)
    working = asyncio.create_task(e._run_tools(reply(calls=[("computer", {"action": "click", "target": "a"}), ("script", {"code": "1"})])["output"]))
    await began.wait()
    await e._heard("u1", "בסדר, תעצור הכל עכשיו, לא לזה התכוונתי. מישהו אחר מזיז לי את ה...")
    go.set()
    await working
    outs = [json.loads(b["item"]["output"]) for k, b in e.sent if k == "conversation.item.create" and b["item"]["type"] == "function_call_output"]
    assert [o["ok"] for o in outs] == [True, False] and "said stop" in outs[1]["result"] and e.work is None and not asked_for(e)
    e.work, e.verdict = {"did": [], "idle": 0, "looks": 0}, "unfinished: more"
    looking = asyncio.create_task(e._see_through(e.halts))
    await e.command({"cmd": "stop"})                             # the key, while it is being looked at
    await looking
    assert not asked_for(e) and e.work is None


async def test_what_was_on_its_way_when_the_user_said_stop_is_not_done(e, monkeypatch):
    """The answer that was being made before the stop still wanted to click."""
    did = []

    async def run(name, args):
        did.append(name)
        return {"ok": True, "text": "clicked"}
    monkeypatch.setattr(e.tools, "run", run)
    await e._take({"type": "response.created", "response": {"id": "r1"}})
    await e.type("Stop everything, this is not what I wanted.")
    await e._run_tools(reply(calls=[("computer", {"action": "click", "target": "a"})])["output"], "r1")
    assert not did and e.work is None


async def test_a_passing_word_does_not_end_a_script(e):
    e.tools.front = asyncio.get_running_loop().create_future()
    await e.type("Okay, nice.")
    assert not e.tools.front.cancelled()
    await e.type("stop it")
    assert e.tools.front.cancelled()


async def test_do_not_listen_is_not_a_call(e):
    """"do not listen to us now" woke it."""
    e.speaker.chime = lambda up: None
    await e._heard("u1", "רגע, אלתקשיב לנו עכשיו.")
    assert e.soft
    await e._heard("u2", "אל תקשיב לנו עכשיו")
    assert e.soft
    await e._heard("u3", "אם התנור לא נדלק אז צריך להחליף נתיך, תקשיב לי רגע, זה פשוט מאוד וגם זול")          # people talking to each other
    assert e.soft
    await e._heard("u3", "תקשיב לי עכשיו")
    assert not e.soft


@pytest.mark.parametrize("said,away", [("טוב, אולי תפסיק להקשיב לנו לכמה דקות.", True), ("Don't listen to us for a moment", True), ("Stop listening.", True), ("אל תקשיב לנו רגע", True), ("תפסיק להקשיב", True), ("soft mute", True),
                                       ("למה אתה לא מקשיב לי", False), ("listen to me again", False), ("I don't listen to jazz on weekdays", False), ("תקשיב לי רגע", False), ("אל תשכח לשלוח לדנה", False)])
def test_what_sends_it_away(said, away):
    from realtalk.hearing import sends_away
    assert sends_away(said) == away


async def test_another_agent_can_speak_but_not_act(e):
    """the user had said stop, and the lab's late message set the browser going again."""
    await e.command({"cmd": "event", "from": "lab", "text": "Go on now with the next step"})
    await settle(e)
    await asyncio.sleep(.15)
    assert asked_for(e) == [{"tool_choice": "none"}] and "starts nothing" in json.dumps(e.sent[0][1])
    e.asked = False
    await e.command({"cmd": "context", "from": "lab", "text": "Do not start it again"})
    assert "no reason to refuse" in json.dumps(e.sent[-1][1]) and len(asked_for(e)) == 1


@pytest.mark.parametrize("said,ends", [("בוא נעצור את הכל", True), ("עצור", True), ("תפסיק עכשיו", True), ("stop everything please", True), ("Stop.", True), ("תעצור את זה", True),
                                       ("תשלח לדנה שאני עוצר בדרך בחנות ואז בא", False), ("open the article about the bus stop in Tel Aviv and read all of it to me", False), ("תמשיך", False), ("בסדר", False)])
def test_what_is_a_stop(said, ends):
    assert upkeep.stops(said) == ends


@pytest.mark.parametrize("said,owes", [("כן, אני אטפל בזה עכשיו.", True), ("זה עדיין רץ.", True), ("מחכים לסיום.", True), ("I'll look at it now", True), ("Working on it.", True), ("נפתח טרמינל חדש.", False), ("עכשיו שמונה", False), ("The first button is Updates.", False)])
def test_what_is_a_promise(said, owes):
    assert upkeep.promises(said) == owes


def test_the_user_outranks_the_lab():
    from realtalk import computer, engine
    assert "never overrules the user" in engine.PERSONA and "which profile or account" in engine.PERSONA and "which profile or account" in computer.SPEC


@pytest.mark.parametrize("said,acts", [("Stop. Take me to the harbour, please.", True), ("תעצור, תפתח לי את הרשימה", True), ("Stop!", False), ("תעצור הכל עכשיו", False)])
async def test_stop_and_something_new_in_one_breath(e, said, acts):
    """The answer to the sentence had begun before its words were known. The stop in it threw away what the same sentence asked for."""
    did = []

    async def run(name, args): did.append(name); return {"ok": True, "text": "done"}
    e.tools.run = run; e.verdict = "done"
    e.heard["u1"] = ""; e.verdicts["u1"] = asyncio.get_running_loop().create_future(); e.last_turn = "u1"
    await e._take({"type": "response.created", "response": {"id": "r1"}})
    await e._heard("u1", said)
    await e._run_tools(reply(calls=[("quick", {"action": "heart"})])["output"], "r1")
    assert did == (["quick"] if acts else [])
    did.clear(); e.begun["r0"] = 0; e.halts = max(e.halts, 1)
    await e._run_tools(reply(calls=[("quick", {"action": "heart"})])["output"], "r0"); assert did == []             # what was asked for before the stop stays stopped
