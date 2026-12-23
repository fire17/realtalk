"""Learning short ways, and tidying them. The model's side is played by a function."""
import json

import pytest
from test_offline import FakeChat

from realtalk import config, quick, ways
from realtalk.computer import Computer
from realtalk.config import Settings

OPEN = {"name": "open_chat", "about": "opens someone's chat", "app": "Chat", "params": {"who": "Dana"}, "steps": [{"action": "type", "target": "Search", "text": "{who}"}, {"action": "click", "target": "{who}"}]}


@pytest.fixture(autouse=True)
def clean():
    for f in ("ways.json", "actions.jsonl", "settings.json", "ways-before-tidy.json"):
        config.path(f).unlink(missing_ok=True)


def learner(answer):
    asked = []

    async def think(instructions, text):
        asked.append((instructions, json.loads(text)))
        return answer if isinstance(answer, str) else json.dumps(answer)
    l = ways.Learner(Settings(), think)
    l.asked = asked
    return l


async def test_work_is_measured_learned_and_then_done_in_one_go():
    l = learner(OPEN)
    c = Computer(FakeChat(), l)
    await c.run({"action": "look", "app": "chat"})
    with pytest.raises(quick.Refused):
        await c.run({"action": "click", "target": "Dana Levi"})
    await c.run({"action": "type", "target": "Search", "text": "Dana"})
    await c.run({"action": "click", "target": "Dana"})
    assert await l.finish("open Dana's chat") == "open_chat"
    row = config.rows("actions.jsonl")[-1]
    assert (row["tried"], row["needed"], row["way"]) == (4, 2, "")
    told = l.asked[0][1]["what was done"]
    assert [s["worked"] for s in told] == [True, False, True, True] and told[-1]["on"].startswith("Dana")
    assert "open_chat(who) in Chat" in ways.known()
    c.native = FakeChat()
    out = await c.run({"action": "do", "way": "open_chat", "params": {"who": "Gordon work"}})
    assert c.native.open == "Gordon work" and "done in" in out and ways.load()["open_chat"]["uses"] == 1
    assert await l.finish("open Gordon") == "" and config.rows("actions.jsonl")[-1]["way"] == "open_chat"
    assert len(l.asked) == 1                                                    # nothing new to learn from using it


async def test_a_known_way_still_asks_checks_and_never_presses_send_by_itself():
    ways.save({"open_chat": OPEN, "say_to": {**OPEN, "name": "say_to", "params": {"who": "x", "text": "y"}, "steps": [*OPEN["steps"], {"action": "type", "target": "Message", "text": "{text}"}, {"action": "click", "target": "Send"}]}})
    c = Computer(FakeChat())
    with pytest.raises(quick.Refused, match="Ask the user which one.*Do not choose"):
        await c.run({"action": "do", "way": "open_chat", "params": {"who": "go"}})
    with pytest.raises(ValueError, match="also needs: text"):
        await c.run({"action": "do", "way": "say_to", "params": {"who": "Dana"}})
    with pytest.raises(quick.Refused, match="cannot be taken back"):
        await c.run({"action": "do", "way": "say_to", "params": {"who": "Dana", "text": "hi"}})
    assert c.native.sent == [] and ways.load()["say_to"]["fails"] == 1
    c.native = FakeChat()
    await c.run({"action": "do", "way": "say_to", "params": {"who": "Dana", "text": "hi"}, "asked": True})
    assert c.native.sent == [("Dana", "hi")]


async def test_a_known_way_searches_when_what_you_asked_for_is_not_in_view():
    click = {**OPEN, "name": "go_to", "steps": [{"action": "click", "target": "{who}"}]}
    ways.save({"go_to": click})
    c = Computer(FakeChat())
    was = c.native.nodes
    c.native.nodes = lambda: [n for n in was() if c.native.query or "Dana" not in n["label"]]          # Dana is further down the list
    await c.run({"action": "do", "way": "go_to", "params": {"who": "Dana"}})
    assert c.native.open == "Dana" and c.native.query == "Dana" and ways.load()["go_to"]["uses"] == 1
    with pytest.raises(quick.Refused, match="not on screen"):
        await c.run({"action": "do", "way": "go_to", "params": {"who": "Nobody"}})


async def test_a_way_that_failed_is_replaced_by_the_one_that_worked():
    ways.save({"open_chat": {**OPEN, "steps": OPEN["steps"][1:], "uses": 9}})
    l = learner({"same_as": "open_chat", "steps": OPEN["steps"], "params": OPEN["params"]})
    l.step({"action": "do", "way": "open_chat", "app": "Chat"}, "", False, False, .1)
    for t in ("a", "b"):
        l.step({"action": "click", "target": t, "app": "Chat"}, t, True, True, .1)
    assert await l.finish("x") == "open_chat" and l.asked[0][1]["tried and failed"] == "open_chat"
    assert len(ways.load()["open_chat"]["steps"]) == 2


@pytest.mark.parametrize("bad", ["no json here", {"name": "x y", "app": "Chat", "steps": OPEN["steps"]}, {**OPEN, "steps": [{"action": "shell", "target": "rm"}]}, {**OPEN, "params": {}}, {**OPEN, "steps": [{"action": "click", "target": "12"}]}, {}])
async def test_a_bad_answer_teaches_nothing(bad):
    l = learner(bad)
    for t in ("a", "b"):
        l.step({"action": "click", "target": t, "app": "Chat"}, t, True, True, .1)
    try:
        assert await l.finish("x") == ""
    except ValueError:
        pass
    assert ways.load() == {}


async def test_a_shorter_way_replaces_a_longer_one():
    ways.save({"open_chat": {**OPEN, "steps": [{"action": "click", "target": "Chats"}, *OPEN["steps"]], "uses": 4}})
    l = learner({"same_as": "open_chat", "steps": OPEN["steps"], "params": OPEN["params"]})
    for t in ("a", "b"):
        l.step({"action": "click", "target": t, "app": "Chat"}, t, True, True, .1)
    assert await l.finish("x") == "open_chat"
    assert len(ways.load()["open_chat"]["steps"]) == 2 and ways.load()["open_chat"]["uses"] == 4


async def test_tidying_merges_and_loses_nothing():
    a, b, other = {**OPEN, "name": "open_dana", "uses": 2}, {**OPEN, "name": "open_gordon", "uses": 3}, {**OPEN, "name": "archive_chat"}
    ways.save({w["name"]: w for w in (a, b, other)})
    l = learner({"ways": [{**OPEN, "from": ["open_dana", "open_gordon"]}]})          # it forgot to account for the third
    assert "3 ways became 2" in await l.tidy()
    got = ways.load()
    assert set(got) == {"open_chat", "archive_chat"} and got["open_chat"]["uses"] == 5
    assert set(json.loads(config.path("ways-before-tidy.json").read_text())) == {"open_dana", "open_gordon", "archive_chat"}


async def test_when_it_tidies_is_a_setting():
    s = Settings()
    assert (s.tidy_every, s.tidy_idle_min, s.new_ways) == (5, 3, 0)
    for _ in range(3):
        s.count_new_way()
    assert Settings().new_ways == 3
    s.set("tidy_every", "0")
    assert Settings().tidy_every == 0
    s.count_new_way(reset=True)
    assert Settings().new_ways == 0


def test_enter_belongs_to_the_typing():
    """A way was learned without its return: the address was typed, and nothing opened."""
    from realtalk.ways import and_enter, only_an_address, valid
    for said in ("cats⏎", "cats ⏎", "cats\n", "cats\\n", "cats[enter]", "cats <return>", "cats ⏎\n"):
        assert and_enter(said) == ("cats", True), said
    assert and_enter("cats") == ("cats", False) and and_enter("one\ntwo") == ("one\ntwo", False) and and_enter("press enter") == ("press enter", False) and and_enter("⏎") == ("", True)
    assert and_enter("a.com", "Address and search bar") == ("a.com", True) and and_enter("a.com", "Address and search bar", False) == ("a.com", False) and and_enter("x", "Email address") == ("x", False)
    w = valid({"name": "find_song", "about": "x", "app": "Spotify", "params": {"song": "a"}, "steps": [{"action": "click", "target": "Search"}, {"action": "type", "target": "Search", "text": "{song}"}, {"action": "key", "keys": "return"}, {"action": "click", "target": "Play"}]})
    assert w["steps"] == [{"action": "type", "target": "Search", "text": "{song}", "enter": True}, {"action": "click", "target": "Play"}]
    site = {"name": "open_website", "app": "Google Chrome", "params": {"url": ""}, "steps": [{"action": "click", "target": "Address and search bar"}, {"action": "type", "target": "Address and search bar", "text": "{url}"}]}
    assert only_an_address(site) and not only_an_address(w)
    with pytest.raises(ValueError):
        valid(site)


def test_a_way_that_only_opens_a_website_is_not_offered(monkeypatch, tmp_path):
    from realtalk import ways
    monkeypatch.setattr(ways, "path", lambda n: tmp_path / n)
    ways.save({"open_website": {"name": "open_website", "about": "x", "app": "Google Chrome", "params": {"url": ""}, "steps": [{"action": "type", "target": "Address and search bar", "text": "{url}"}]},
               "open_chat": {"name": "open_chat", "about": "y", "app": "WhatsApp", "params": {"who": "D"}, "steps": [{"action": "type", "target": "Search", "text": "{who}"}]}})
    assert list(ways.load()) == ["open_chat"] and "open_website" not in ways.known()
