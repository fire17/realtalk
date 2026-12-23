"""The script language, what it learns, and work in the background. In a pretend app; nothing here touches this Mac."""
import asyncio
import time

import pytest
from test_offline import FakeChat

from realtalk import config, script
from realtalk.config import Settings
from realtalk.engine import Engine
from realtalk.quick import Refused

SAY = '''def say_to(who, text):
    "Writes to somebody, without sending."
    open_app("Chat")
    type(who, into="Search", replace=True)
    click(who)
    type(text, into="Message")
    expect(text)
'''


@pytest.fixture
def host(monkeypatch):
    for f in ("macros.py", "macros.json", "macros-before.jsonl", "ways.json", "settings.json"):
        config.path(f).unlink(missing_ok=True)
    e = Engine(Settings(), silent=True, mic=False)
    e.sent, e.connected = [], True

    async def send(kind, **body):
        e.sent.append((kind, body))
        return True
    e.send = send
    chat = FakeChat()
    e.native = e.tools.native = e.tools.quick.native = e.tools.computer.native = chat
    e.chat = chat
    e.run_it = lambda code, **a: e.tools.run("script", {"code": code, **a})
    return e


async def test_many_actions_in_one_go_and_the_function_is_kept(host):
    out = await host.run_it(SAY + 'say_to("Dana", "on my way")')
    assert out["ok"], out
    assert host.chat.open == "Dana" and "Kept for next time: say_to" in out["text"]
    assert "say_to(who, text): Writes to somebody" in script.known()
    out = await host.run_it('say_to("Gordon work", "and you?")')                                  # a word of the language now
    assert out["ok"] and host.chat.open == "Gordon work" and script.stats()["say_to"]["uses"] == 2
    assert any(k == "session.update" for k, _ in host.sent)                                     # and the model was told
    from realtalk import tools
    assert "Kept so far: say_to" in next(t["description"] for t in tools.specs(host.settings) if t["name"] == "script")


async def test_it_can_decide_repeat_and_compute(host):
    out = await host.run_it('''
open_app("Chat")
names = [n for n in find("") if "go" in n.lower() or n == "Dana"]
total = 0
for i, n in enumerate(names):
    if n == "Dana":
        continue
    total += len(n)
    if i > 5: break
while total > 100: total = total - 1
f"{len(names)} names, {'many' if total > 3 else 'few'}: {', '.join(names)}"''')
    assert out["ok"] and "names, many" in out["text"], out
    assert (await host.run_it("sum([1, 2, 3]) * 2"))["text"].startswith("done, 0 steps") and "12" in (await host.run_it("sum([1, 2, 3]) * 2"))["text"]
    assert "'yes'" not in (await host.run_it('try:\n    click("nobody here", )\nexcept:\n    pass\nx = "yes"\nx'))["text"].replace("yes", "")


@pytest.mark.parametrize("code,why", [
    ("import os", "Import is not part"), ("open('/etc/passwd')", "there is no open"), ("().__class__", "not part of this language"), ("x = 5\nx.__dict__", "not part"), ("__import__('os')", "cannot start with _"), ("eval('1')", "there is no eval"),
    ("lambda: 1", "Lambda"), ("'a'.format(1)", ".format is not part"), ("click(", "line 1"), ("def click(a):\n    pass", "already a word"), ("return 1", "return belongs"), ("with x: pass", "With"), ("'a' * 999999", "too long"), ("global_thing", "nothing is called"),
    ("click()", "It is: click(target"), ("say_nothing()", "The words are"), ("def f(x):\n    f(x)\nf(1)", "without end")])
async def test_nothing_else_can_be_done_with_it(host, code, why):
    out = await host.run_it(code)
    assert not out["ok"] and why in out["text"], out


async def test_ordinary_python_as_models_write_it(host):
    out = await host.run_it('''def draft_all(pairs):
    "Drafts a message for each."
    open_app("Chat")
    def one(name, text):
        type(name, into="Search", replace=True)
        try:
            click(name)
        except Exception as e:
            print(f"no {name}: {e}")
            return False
        if not see(name):
            raise Exception(f"{name} did not open")
        type(text, into="Message")
        return True
    done = [n for n, t in pairs if one(n, t)]
    assert len(done) == 2, "not all of them"
    return done
draft_all([("Dana", "a"), ("Nobody", "b"), ("Gordon work", "c")])''')
    assert out["ok"] and "Dana" in out["text"] and "Gordon work" in out["text"] and "draft_all" in script.known(), out
    out = await host.run_it('raise ValueError("not today")')
    assert not out["ok"] and "not today" in out["text"]
    assert "this is not so" in (await host.run_it("assert 1 > 2"))["text"]


async def test_words_never_land_in_the_search_unnoticed(host):
    """This happened: the chat was clicked, the cursor stayed in the search, the message went there, and expect() saw it on the screen."""
    out = await host.run_it('open_app("Chat")\ntype("Dana", into="Search")\nclick("Dana")\ntype("a message")\nexpect("a message")')
    assert not out["ok"] and 'the cursor is still in "Search"' in out["text"] and "into=" in out["text"] and "Message" in out["text"], out
    assert host.chat.query == "Dana"                                                           # and nothing was typed there
    out = await host.run_it('open_app("Chat")\ntype("Dana", into="Search", replace=True)\nclick("Dana")\ntype("a message", into="Message")')
    assert out["ok"] and "in Message" in out["text"] and host.chat.message == "a message", out                       # it says where the words went


async def test_a_function_nobody_calls_is_nothing_done(host):
    """"done, 0 steps in 0.0 seconds", and the user was told it is done."""
    out = await host.run_it('def write_it():\n    "Writes it."\n    open_app("Chat")')
    assert not out["ok"] and "never calls it" in out["text"] and "write_it" not in script.known()


async def test_lists_and_dictionaries(host):
    """`.append is not part of this language`. It is the first word anybody uses with a list."""
    out = await host.run_it('got = []\nfor n in ["a", "b", "c"]:\n    got.append(n.upper())\ngot.extend(["d"])\nseen = {"x": 1}\nf"{got} {got.index(\'B\')} {seen.get(\'x\')} {[k for k, v in seen.items()]}"')
    assert out["ok"] and "['A', 'B', 'C', 'd'] 1 1 ['x']" in out["text"], out
    assert "does not go with" in (await host.run_it('"text".append("a")'))["text"]


async def test_finding_something_out(host):
    """The model told the user something and then looked for it in the app."""
    out = await host.run_it('open_app("Chat")\nlook("field")[0]')
    assert out["ok"] and 'field "Search"' in out["text"], out
    assert "button" in (await host.run_it('open_app("Chat")\nlook("buttons")[0]'))["text"]
    began = time.monotonic()
    out = await host.run_it('open_app("Chat")\ntell("The first is Dana Q")\nexpect("first is Dana Q")')
    assert not out["ok"] and "end the script with the value itself" in out["text"] and time.monotonic() - began < 3, out


async def test_when_it_stops_it_says_where_and_what_is_there(host):
    out = await host.run_it('open_app("Chat")\ntype("Dana", into="Search")\nclick("Nobody Such")\ntype("x", into="Message")')
    assert not out["ok"] and "stopped at line 3 (click(\"Nobody Such\"))" in out["text"] and "Done before that: open_app('Chat')" in out["text"] and "Search" in out["text"]
    out = await host.run_it('open_app("Chat")\ntype("go", into="Search", replace=True)\nclick("go")')
    assert "do not choose" in out["text"]
    out = await host.run_it(SAY + 'say_to("Dana", "hi")\nclick("Send")')
    assert not out["ok"] and "cannot be taken back" in out["text"] and host.chat.sent == []
    assert (await host.run_it('click("Send", asked=True)'))["ok"] is False                      # each script says itself which app
    assert (await host.run_it('open_app("Chat")\nclick("Send", asked=True)'))["ok"] and len(host.chat.sent) == 1


async def test_a_function_that_stops_working_is_repaired_or_no_longer_offered(host):
    await host.run_it(SAY + 'say_to("Dana", "a")')
    was = host.chat.nodes
    host.chat.nodes = lambda: [n for n in was() if n["label"] != "Search"]                      # the app has changed
    for _ in range(3):
        out = await asyncio.wait_for(host.run_it('say_to("Dana", "b")'), 30)
        assert not out["ok"] and "in say_to" in out["text"] and "write it anew" in out["text"] and "by hand with `computer`" in out["text"]
    assert "say_to" not in script.known()
    out = await host.run_it('def say_to(who, text):\n    "Writes to somebody."\n    open_app("Chat")\n    click(who)\n    type(text, into="Message")\n    expect(text)\nsay_to("Dana", "c")')
    assert out["ok"], out
    assert "say_to" in script.known() and config.rows("macros-before.jsonl")[0]["name"] == "say_to" and "Search" not in config.path("macros.py").read_text()


async def test_in_the_background_and_the_result_comes_back(host):
    out = await host.run_it('wait(0.3)\n"the kettle has boiled"', background=True, name="tea")
    assert out["ok"] and "j1 is running" in out["text"]
    assert "tea: working" in (await host.tools.run("jobs", {"action": "list"}))["text"]
    for _ in range(100):
        await asyncio.sleep(.02)
        if any(k == "response.create" for k, _ in host.sent):
            break
    told = " ".join(c["text"] for k, b in host.sent if k == "conversation.item.create" for c in b["item"].get("content", []))
    assert 'job j1 "tea" is done' in told and "kettle has boiled" in told
    assert "kettle" in (await host.tools.run("jobs", {"action": "read", "which": "tea"}))["text"]
    assert not (await host.run_it("import x", background=True))["ok"]                           # a mistake is said at once
    await host.run_it("wait(50)", background=True, name="long one")
    assert "stopped long one" in (await host.tools.run("jobs", {"action": "stop", "which": "all"}))["text"]
    await asyncio.sleep(.05)
    assert "long one: stopped" in host.tools.jobs.lines()


async def test_two_at_once_take_turns_and_stop_ends_the_one_in_front(host):
    busy, most = [0], [0]
    real = host.chat.call

    async def call(op, *a, **k):
        busy[0] += 1
        most[0] = max(most[0], busy[0])
        try:
            await asyncio.sleep(.002)
            return await real(op, *a, **k)
        finally:
            busy[0] -= 1
    host.chat.call = call
    code = 'open_app("Chat")\nfor i in range(4): press("down")\n"ok"'
    a, b = await asyncio.gather(host.run_it(code), host.run_it(code))
    assert a["ok"] and b["ok"] and most[0] == 1
    began = time.monotonic()
    running = asyncio.create_task(host.run_it("wait(30)"))
    await asyncio.sleep(.1)
    await host.halt()
    out = await running
    assert not out["ok"] and "the user stopped it" in out["text"] and time.monotonic() - began < 2


def test_the_guide_has_every_word():
    text = (config.ROOT / "docs/SCRIPT.md").read_text()
    for word in script.Words.all():
        assert f"`{word}(" in text, word
