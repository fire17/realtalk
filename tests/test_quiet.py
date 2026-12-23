"""Soft mute, and a voice that is not heard."""
import pytest
from test_offline import e, reply  # noqa: F401

from realtalk import audio, config
from realtalk.hearing import calls_back


@pytest.mark.parametrize("text", ["אתה שומע אותי?", "תתחיל להקשיב לי שוב", "ג'ני, תחזרי להקשיב בבקשה", "ג׳ני", "תחזור להקשיב לנו", "Hey, listen to me again", "Genie", "are you there?", "OK, you can start listening now", "אתה איתנו?"])
def test_what_calls_it_back(text):
    assert calls_back(text)


@pytest.mark.parametrize("text", ["אז אמרתי לו שהוא לא מקשיב", "בוא נאכל משהו", "I listened to that song yesterday", "הוא חזר הביתה", "we should come over", "מה השעה", "she never listens"])
def test_what_does_not(text):
    assert not calls_back(text)


async def test_soft_mute_takes_nothing_in_until_it_is_called(e):                                            # noqa: F811
    config.path("events.jsonl").unlink(missing_ok=True)
    out = await e.tools.quick.run("soft_mute", [])
    assert out["ok"] and e.soft and e.session()["audio"]["input"]["turn_detection"]["create_response"] is False
    e.sent.clear()
    await e._heard("i9", "private words between us")
    assert ("conversation.item.delete", {"item_id": "i9"}) in e.sent and not any(k == "response.create" for k, _ in e.sent)
    assert "private words" not in " ".join(r["text"] for r in e.past() if r["who"] in ("user", "reply"))
    assert not config.rows("events.jsonl")                                                     # and nobody else hears it either
    assert any(k == "user" and d.get("aside") for k, d in e.seen)
    e.sent.clear()
    await e._heard("i10", "אתה שומע אותי?")
    assert not e.soft and any(k == "response.create" for k, _ in e.sent) and ("conversation.item.delete", {"item_id": "i10"}) not in e.sent
    assert e.session()["audio"]["input"]["turn_detection"]["create_response"] is True


async def test_its_voice_off_goes_on_in_time_and_is_not_heard(e):                                           # noqa: F811
    s = e.speaker
    s.write("a", b"\x10\x27" * 24000)
    s.end("a")
    block = bytearray(audio.MS * 20)
    s._fill(block, len(block))
    assert any(block)
    await e.change("voice_on", False)
    s._fill(block, len(block))
    assert not any(block) and s.position("a") == 40 and s.speaking                             # it moves on
    await e.change("voice_on", True)
    s._fill(block, len(block))
    assert any(block)
    await e.change("volume", 0.5)
    s._fill(block, len(block)); s._fill(block, len(block))
    assert 4500 < audio.peak(bytes(block)) < 5500                                              # its own volume, not the Mac's
    s.flush()
    s.chime()
    s._fill(block, len(block))
    assert s.speaking and 0 < audio.peak(bytes(block)) < 6000
