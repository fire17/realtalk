"""What realtalk knows about itself, so that it can read the sidebar aloud and change how it behaves."""
import pytest

from realtalk import asks, config, tools
from realtalk.config import Settings
from realtalk.engine import Engine


async def test_it_reads_the_list_and_changes_its_own_settings():
    config.path("asks.json").unlink(missing_ok=True)
    config.path("settings.json").unlink(missing_ok=True)
    e = Engine(Settings(), silent=True, mic=False)
    run = lambda **a: e.tools.run("myself", a)
    assert "empty" in (await run(what="asks"))["text"]
    asks.put(None, "done", "tried", "First")
    asks.put(None, "open", text="Second")
    text = (await run(what="asks"))["text"]
    assert "Done (1): First (tried)" in text and "Still to do (1): Second" in text
    assert "1.1" in (await run(what="changes"))["text"] and "few_words=True" in (await run(what="settings"))["text"]
    assert (await run(what="set", key="say_news", value="off"))["ok"] and e.settings.say_news is False
    assert not (await run(what="set", key="nonsense", value="1"))["ok"] and not (await run(what="dance"))["ok"]
    assert any(s["name"] == "myself" for s in tools.specs(e.settings))
    config.path("asks.json").unlink()
    config.path("settings.json").unlink()


async def test_whatever_the_screen_shows_the_model_knows(monkeypatch):
    import asyncio
    config.path("asks.json").unlink(missing_ok=True)
    e, sent = Engine(Settings(), silent=True, mic=False), []

    async def send(kind, **body):
        sent.append((kind, body))
        return True
    e.send, e.connected = send, True
    told = lambda: " ".join(c["text"] for k, b in sent if k == "conversation.item.create" for c in b["item"].get("content", []) if "text" in c)
    e.listen(lambda k, d: None)
    e.note("the camera stopped", "warn")
    e.note("the camera stopped", "warn")
    e.emit("pin", text="deploy at 18:00")
    asks.put(None, "open", text="A big wish")
    e._asks_changed()
    asks.put(1, "done", "it works")
    e._asks_changed()
    await e._aware()
    assert not sent                                                    # a breath first, so that what comes together is one
    await asyncio.sleep(1.3)
    await e._aware()
    assert len(sent) == 1 and told().count("the camera stopped") == 1 and "deploy at 18:00" in told() and '"A big wish" is now done (it works)' in told() and "say nothing" in told()
    sent.clear()
    await e.event("Tell the user this", shown="lab: this", who="lab")
    await asyncio.sleep(1.3)
    await e._aware()
    assert told().count("Tell the user this") == 1 and "appeared on the user's screen" not in told()        # not twice
    await e._seed()
    assert "Done: A big wish" in told()
    e.settings.set("aware", False)
    sent.clear()
    e.note("quiet now")
    await asyncio.sleep(1.3)
    await e._aware()
    assert not sent
    config.path("asks.json").unlink()
    config.path("settings.json").unlink()
