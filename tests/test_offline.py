"""No network, no sound, no microphone, nothing opened or clicked on the real Mac."""
import asyncio
import json
import os
import re
import shutil
import tempfile
import time
from datetime import timedelta


from pathlib import Path

import pytest

from realtalk import audio, config, engine as engine_mod, hebrew, praise, quick, reminders, tools, when
from realtalk.config import Settings
from tests_native import FakeNative

# every action mini-mouth's quick tool had, which this grew out of
MINI_MOUTH = """chrome_search open_url open_app close_app open_file show_desktop restore_windows time heart emoji show_text screenshot
show_element clear_elements clipboard_copy clipboard_send clipboard_read ui_list ui_set ui_hide ui_show move_element click right_click vision_ask
spotify desktop_file volume answer caps_off soft_mute jessica_on jessica_off remind_set remind_list remind_cancel""".split()


class Host:
    session_id, turns = "s1", 0

    def __init__(self):
        self.did, self.events = [], []

    async def set_muted(self, on, why=""):
        self.did.append(("muted", on))

    async def set_wake(self, on):
        self.did.append(("wake", on))

    async def event(self, text, shown=None):
        self.events.append(text)


@pytest.fixture
def ran(monkeypatch):
    got = []

    async def fake(*argv, stdin=None, timeout=10):
        got.append((argv, stdin))
        return ""
    monkeypatch.setattr(quick, "execute", fake)
    monkeypatch.setattr(tools, "execute", fake)
    return got


@pytest.fixture
def q(ran):
    return quick.Quick(FakeNative(), Settings(), Host())


def test_every_mini_mouth_quick_tool_is_here():
    assert set(MINI_MOUTH) == set(quick.ACTIONS)
    assert all(hasattr(quick.Quick, "do_" + a) for a in quick.ACTIONS)


def test_every_model_tool_has_code():
    for spec in tools.specs(Settings()):
        assert spec["name"] == "quick" or hasattr(tools.Tools, "t_" + spec["name"])


@pytest.mark.parametrize("action,args", [
    ("heart", []), ("heart", ["סגול"]), ("emoji", ["💜"]), ("emoji", ["unicorn"]), ("emoji", ["חד קרן"]), ("show_text", ["שלום"]), ("show_element", ["green", "3"]),
    ("clear_elements", []), ("open_url", ["example.com"]), ("chrome_search", ["weather in haifa"]), ("clipboard_copy", ["hi"]), ("clipboard_send", ["hi"]),
    ("clipboard_read", []), ("time", []), ("ui_list", []), ("spotify", ["next"]), ("volume", ["40"]), ("caps_off", []), ("jessica_on", []), ("jessica_off", []),
    ("click", ["center"]), ("right_click", ["30% 70%"]), ("show_desktop", []), ("restore_windows", []), ("close_app", ["safari"]), ("open_app", ["Safari"]), ("remind_list", [])])
async def test_quick_works(q, action, args):
    out = await q.run(action, args)
    assert out["ok"], out


@pytest.mark.parametrize("action,args", [
    ("rm", ["-rf"]), ("open_url", ["file:///etc/passwd"]), ("open_url", ["javascript:alert(1)"]), ("volume", ["300"]), ("spotify", ["explode"]), ("heart", ["mauve"]),
    ("desktop_file", ["../evil"]), ("open_file", ["/no/such/file"]), ("click", ["somewhere nice"]), ("close_app", ["Finder"]), ("remind_set", ["buy milk"]), ("ui_hide", ["el99"]),
    ("emoji", []), ("vision_ask", []), ("show_text", ["x" * 5000])])
async def test_quick_refuses_and_says_why(q, ran, action, args):
    out = await q.run(action, args)
    assert not out["ok"] and len(out["text"]) > 10
    assert not ran


async def test_words_never_become_a_command(q, ran):
    await q.run("chrome_search", ["$(rm -rf ~); `x`"])
    await q.run("clipboard_copy", ['"; do shell script "x'])
    assert all(isinstance(argv, tuple) and argv[0] in ("open", "pbcopy") for argv, _ in ran)
    assert ran[1][1] == b'"; do shell script "x'


async def test_the_terminal_it_lives_in_is_never_closed(q, monkeypatch):
    monkeypatch.setenv("TERM_PROGRAM", "WezTerm")
    assert "runs in it" in (await q.run("close_app", ["wezterm"]))["text"]


async def test_elements_move_hide_and_fade(q):
    await q.run("emoji", ["🔥"])
    assert (await q.run("move_element", ["el1 --to bottom left"]))["ok"]
    assert q.native.els["el1"]["x"] < 100 and q.native.els["el1"]["y"] > 900
    for action, args in (("ui_set", ["el1", "0.5"]), ("ui_hide", ["el1"]), ("ui_show", ["el1"])):
        assert (await q.run(action, args))["ok"]


async def test_new_file_never_overwrites(q, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "Desktop").mkdir()
    assert (await q.run("desktop_file", ["note.txt", "hello"]))["ok"]
    assert not (await q.run("desktop_file", ["note.txt", "bye"]))["ok"]
    assert (tmp_path / "Desktop/note.txt").read_text() == "hello\n"


@pytest.mark.parametrize("said,name", [("safari", "Safari"), ("the calculator app", "Calculator"), ("ווצאפ", "WhatsApp"), ("chrome", "Google Chrome"), ("vs code", "Visual Studio Code")])
def test_app_names(said, name):
    best = quick.match_app(said, ["Safari", "Calculator", "WhatsApp", "Google Chrome", "Visual Studio Code", "Notes"])
    assert best[0][1] == name


def test_a_vague_app_name_is_not_opened():
    assert quick.match_app("airport security", ["Safari", "Notes", "Calculator"])[0][0] < 0.7


# ── the other tools ──────────────────────────────────────────────────────────

@pytest.fixture
def t(ran):
    return tools.Tools(FakeNative(), Settings(), Host())


async def test_clipboard_history(t):
    config.append("clipboard.jsonl", {"t": 1, "text": "the blue whale"})
    config.append("clipboard.jsonl", {"t": 2, "text": "a red fox " * 40})
    assert "whale" in (await t.run("clipboard", {"op": "search", "query": "WHALE"}))["text"]
    listed = (await t.run("clipboard", {"op": "list_last", "n": 1}))["text"]
    assert "fox" in listed and len(listed) < 140
    assert "old text" in (await t.run("clipboard", {"op": "save", "text": "new"}))["text"]
    t.native.clip["secret"] = True
    assert not (await t.run("clipboard", {"op": "get_last"}))["ok"]


async def test_dictate_saves_the_words_when_it_cannot_type(t, ran):
    assert (await t.run("dictate", {"text": "hello"}))["ok"]
    from realtalk.native import NativeError
    was = t.native.call

    async def refuse(op, **a):
        if op == "type":
            raise NativeError("that is a password field", "secure")
        return await was(op, **a)
    t.native.call = refuse
    out = await t.run("dictate", {"text": "hello"})
    assert not out["ok"] and "clipboard" in out["text"] and ran[-1] == (("pbcopy",), b"hello")


async def test_people_are_only_known_when_told(t):
    assert "nobody" in (await t.run("who_is_speaking", {}))["text"]
    await t.run("label_voice", {"kind": "name", "value": "Dana"})
    assert "Dana" in (await t.run("who_is_speaking", {}))["text"]
    t.host.session_id = "another"
    assert "nobody" in (await t.run("who_is_speaking", {}))["text"]


async def test_an_account_swap_needs_a_yes_in_the_very_next_turn(t, monkeypatch):
    state = '{"state":{"current":"a","accounts":{"a":{"identity":{"email":"a@x"}},"b":{"identity":{"email":"b@x"},"latest":{"five_hour":{"pct":3},"seven_day":{"pct":9}}}}}}'
    did = []

    async def fake(*argv, **_):
        did.append(argv[1:])
        return state
    monkeypatch.setattr(tools, "execute", fake)
    assert "b@x" in (await t.run("accounts", {"action": "next_best"}))["text"]
    assert not (await t.run("accounts", {"action": "swap_confirm"}))["ok"]
    await t.run("accounts", {"action": "swap"})
    assert not (await t.run("accounts", {"action": "swap_confirm"}))["ok"]          # same turn: nobody said yes
    await t.run("accounts", {"action": "swap"})
    t.host.turns += 2
    assert not (await t.run("accounts", {"action": "swap_confirm"}))["ok"]          # too late
    await t.run("accounts", {"action": "swap"})
    t.host.turns += 1
    assert (await t.run("accounts", {"action": "swap_confirm"}))["ok"] and did[-1] == ("swap-host", "b@x")


async def test_the_deeper_mind_answers_later(t, monkeypatch):
    monkeypatch.setattr(tools.shutil, "which", lambda n: "/bin/echo")
    assert (await t.run("relay", {"text": "why?"}))["ok"]
    await asyncio.gather(*t.deep)
    assert t.host.events and "why?" in t.host.events[0]


# ── words, time, reminders ───────────────────────────────────────────────────

def test_thanks_praise_and_command_words():
    assert praise.emoji_for("תודה רבה!") == ["😇"]
    assert praise.emoji_for("מדהים, תודה") == ["😇", "❤️"]
    assert praise.emoji_for("I told them thanks for the long and detailed letter they sent me last week") == []
    assert praise.command("Hold.") == "hold" and praise.command("בבקשה שחרר") == "release" and praise.command("האשטאג") == "close"
    assert praise.command("hold the door for me") == ""


def test_spoken_time():
    assert hebrew.spoken_time(19, 30) == "שבע וחצי בערב" and hebrew.spoken_time(11, 45) == "רבע לשתים עשרה בצהריים"


def test_reminders_fire_once_and_repeat(monkeypatch):
    monkeypatch.setattr(reminders, "ensure_daemon", lambda: None)
    line = reminders.add(["in 20 minutes", "take the cake out"])
    reminders.add(["תזכיר לי כל יום ב-8 לשתות מים"])
    assert "cake" in line and "cake" in reminders.listing() and "daily" in reminders.listing()
    later = when.now_tz() + timedelta(days=1, minutes=30)
    first = [r["text"] for r, _ in reminders.claim_due(later)]
    assert "take the cake out" in first and len(first) == 2
    assert reminders.claim_due(later) == []
    assert "cake" not in reminders.listing() and "daily" in reminders.listing()
    rid = reminders.listing().split(":")[0]
    assert "cancelled" in reminders.cancel(rid) and reminders.listing() == "no reminders"


def test_settings_check_undo_and_survive():
    s = Settings()
    with pytest.raises(ValueError):
        s.set("voice", "darth")
    with pytest.raises(ValueError):
        s.set("speed", "9")
    s.set("voice", "marin")
    assert Settings().voice == "marin"
    assert Settings().revert("voice") == "cedar"


# ── sound ────────────────────────────────────────────────────────────────────

def test_the_playhead_counts_only_what_was_heard():
    s = audio.Speaker(silent=True)
    s._open = lambda: None
    ms = audio.MS
    s.write("a", bytes(ms * 1000))
    for _ in range(15):
        s._fill(bytearray(ms * 20), ms * 20)
    assert s.position("a") == 300
    assert s.flush() == [("a", 300, 1000)] and not s.speaking


def test_items_play_in_order_without_a_gap():
    s = audio.Speaker(silent=True)
    s._open = lambda: None
    s.write("a", b"\1\0" * (audio.MS * 65))
    s.end("a")
    s.write("b", b"\2\0" * (audio.MS * 100))
    s.end("b")
    got = bytearray()
    while s.speaking:
        b = bytearray(audio.MS * 20)
        s._fill(b, len(b))
        got += b
    assert bytes(got).rstrip(b"\0") == (b"\1\0" * (audio.MS * 65) + b"\2\0" * (audio.MS * 100)).rstrip(b"\0")


def through(monkeypatch, volume, scenes, near=5000, by_words=False, sent=None):
    """The whole way of the sound, in a pretend room that answers (room.py). → [(seconds until the gate opened, how loud the person came out compared with how they went in, in dB)]"""
    import numpy as np
    from room import FAR, NEAR, R, Live, speech
    now = [100.0]
    monkeypatch.setattr(audio.time, "monotonic", lambda: now[0])
    c, room, out = audio.EchoCanceller(), Live(volume), []
    sp = audio.Speaker(canceller=None)
    sp._open = lambda: None
    g = audio.VoiceGate(Settings().interrupt_level, lambda: c.talker.talking, lambda: by_words and c.talker.maybe)
    late, loud = np.random.default_rng(4), lambda x: 10 * np.log10((x ** 2).mean() + 1)
    for n, (k, at) in enumerate(scenes):
        sp.write(f"r{n}", (speech(*FAR[k % 3]) * .8 * 32767).astype("<i2").tobytes())
        sp.end(f"r{n}")
        person = np.zeros(int(R * 14))
        if at:
            v = speech(*NEAR[k % 3]) * near
            person[int(at * R): int(at * R) + len(v)] = v
        opened, clean, i = None, [], 0
        while sp.queue or i < 6 * R:
            far = b""
            for _ in range(2):
                block = bytearray(audio.MS * 20)
                sp._fill(block, len(block))
                far += bytes(block)
            c.played(far, now[0])
            mic = room.step(np.frombuffer(far, dtype="<i2").astype(float)) + person[i: i + 960]
            now[0] += .04
            pcm = c.clean(np.clip(mic, -32768, 32767).astype("<i2").tobytes(), now[0] + late.uniform(0, .012))
            clean.append(np.frombuffer(pcm, dtype="<i2").astype(float))
            if not g.open and c.talker.maybe:
                sp.listen_closely()
            got = g.pass_(pcm, True, now[0])
            if sent is not None:
                sent.append((n, got, g.sure))
            if got and opened is None:
                opened = i / R
            i += 960
        g.pass_(b"", False, now[0])
        clean, person = np.concatenate(clean), person[: len(clean) * 960]
        there = np.abs(person[: len(clean)]) > 600
        out.append((opened, loud(clean[there]) - loud(person[: len(clean)][there]) if at else 0))
    return out


@pytest.mark.parametrize("volume", [0.3, 0.5, 0.7, 0.85, 1.0])
def test_it_does_not_hear_itself_at_any_volume(volume, monkeypatch):
    wrong = [o for o, _ in through(monkeypatch, volume, [(k, None) for k in (0, 1, 2, 4, 5)]) if o is not None]
    assert len(wrong) <= (0 if volume < 0.8 else 1), wrong        # one in five, at full volume, only pauses it: hearing.over_us then knows its own words


@pytest.mark.parametrize("volume", [0.3, 0.5, 0.6, 0.7])
def test_it_notices_you_talking_over_it_and_leaves_your_voice_whole(volume, monkeypatch):
    got = through(monkeypatch, volume, [(0, None), (0, 2.6), (1, 2.6), (2, 2.6)])[1:]
    assert all(o is not None and 0 <= o - 2.6 < 1.6 for o, _ in got), got
    assert all(abs(db) < 6 for _, db in got), got                 # not pressed down: the old canceller took 40 dB of it away


@pytest.mark.parametrize("volume", [0.75, 0.85, 1.0])
def test_at_high_volume_what_you_say_still_gets_through(volume, monkeypatch):
    """Where the sound alone cannot tell, it is sent on, and the words decide."""
    got = through(monkeypatch, volume, [(0, None), (0, 2.6), (1, 2.6), (2, 2.6)], by_words=True)[1:]
    assert all(o is not None and o - 2.6 < 1.6 for o, _ in got), got


# ── the engine, with a pretend server ────────────────────────────────────────

@pytest.fixture
def e():
    e = engine_mod.Engine(Settings(), silent=True, mic=False)
    e.sent, e.seen = [], []

    async def send(kind, **body):
        e.sent.append((kind, body))
        return True
    e.send, e.connected = send, True
    e.native = e.tools.native = e.tools.quick.native = e.tools.computer.native = FakeNative()
    e.speaker._open = lambda: None
    e.listen(lambda k, d: e.seen.append((k, d)))
    return e


async def reply(e, item="i1", rid="r1", text="one two three four", ms=1000):
    import base64
    await e._server({"type": "response.created", "response": {"id": rid}})
    await e._server({"type": "response.output_item.added", "response_id": rid, "item": {"id": item, "type": "message"}})
    await e._server({"type": "response.output_audio_transcript.delta", "response_id": rid, "item_id": item, "delta": text})
    await e._server({"type": "response.output_audio.delta", "response_id": rid, "item_id": item, "delta": base64.b64encode(bytes(audio.MS * ms)).decode()})


async def test_interrupting_keeps_only_the_heard_part(e):
    await reply(e)
    for _ in range(25):
        e.speaker._fill(bytearray(audio.MS * 20), audio.MS * 20)
    await e._server({"type": "input_audio_buffer.speech_started"})
    assert not e.speaker.speaking and "conversation.item.truncate" not in [k for k, _ in e.sent]      # quiet at once, but nothing is lost yet
    await e._server({"type": "input_audio_buffer.committed", "item_id": "u1"})
    await e._server({"type": "conversation.item.input_audio_transcription.completed", "item_id": "u1", "transcript": "Wait, one thing"})
    cut = next(b for k, b in e.sent if k == "conversation.item.truncate")
    assert cut["audio_end_ms"] == 500 and not e.speaker.speaking
    assert [d for k, d in e.seen if k == "reply"][-1]["text"] == "one two"
    n = len(e.speaker.received)
    await reply(e, item="late")                       # the cancelled reply's late sound is dropped
    assert not e.speaker.speaking and len(e.speaker.received) == n


async def noise(e, text, item="n1"):
    """Something sets the mic off while it talks; the server answers it, as it always does; then the transcript comes."""
    await e._server({"type": "input_audio_buffer.speech_started"})
    await e._server({"type": "input_audio_buffer.committed", "item_id": item})
    await reply(e, item="i2", rid="r2", text="an answer to nothing")
    await e._server({"type": "conversation.item.input_audio_transcription.completed", "item_id": item, "transcript": text})


@pytest.mark.parametrize("text", ["", "You will receive additional context/instructions (separated by ### delimiters) from the user. Do not reply to the context/instructions and do not include it in the final transcription.",
                                  "הדיבור מדבר בעברית ובאנגלית בלבד, לעיתים קרובות מחליף ביניהם באמצע המשפט.", "شكراً", "의옥.", "É?"])
async def test_noise_does_not_stop_it_and_is_never_a_turn(e, text):
    await reply(e)
    await e._server({"type": "response.done", "response": {"id": "r1", "status": "completed", "output": []}})
    for _ in range(25):
        e.speaker._fill(bytearray(audio.MS * 20), audio.MS * 20)
    before, said = e.speaker.position("i1"), len(e.past())
    await noise(e, text)
    assert e.speaker.speaking and e.speaker.position("i1") == before and e.speaker.items == {"i1"}       # it goes on from the same word
    assert ("conversation.item.delete", {"item_id": "n1"}) in e.sent and ("response.cancel", {}) in e.sent
    assert len([r for r in e.past() if r["who"] == "user"]) == len([r for r in e.past()[:said] if r["who"] == "user"])
    assert "conversation.item.truncate" not in [k for k, _ in e.sent]


async def test_a_noise_never_sets_off_a_tool(e):
    await e._server({"type": "input_audio_buffer.speech_started"})
    await e._server({"type": "input_audio_buffer.committed", "item_id": "n1"})
    await e._server({"type": "response.created", "response": {"id": "r9"}})
    call = {"type": "function_call", "status": "completed", "name": "quick", "call_id": "c", "arguments": '{"action":"heart"}'}
    await e._server({"type": "response.done", "response": {"id": "r9", "status": "completed", "output": [call]}})
    await asyncio.sleep(.05)
    assert not e.native.calls
    await e._server({"type": "conversation.item.input_audio_transcription.completed", "item_id": "n1", "transcript": ""})
    await asyncio.sleep(.05)
    assert not e.native.calls


@pytest.mark.parametrize("text", ["כן", "No.", "yes", "stop", "לא, לא בטקסט", "Daniel", "so it happened.", "WhatsApp", "I speak Hebrew and English", "42", "Boa Vista is a city in Brazil"])
def test_real_words_are_never_taken_for_noise(text):
    from realtalk.hearing import not_speech
    assert not_speech(text, Settings().transcribe_prompt) == ""


async def test_a_slow_transcript_does_not_keep_you_waiting(e):
    await e._server({"type": "input_audio_buffer.speech_started"})
    await e._server({"type": "input_audio_buffer.committed", "item_id": "u1"})
    await reply(e)
    assert not e.speaker.speaking
    await asyncio.sleep(1.8)
    assert e.speaker.speaking


async def test_one_answer_at_a_time(e):
    await e.respond()
    await e.respond(instructions="x")
    assert [k for k, _ in e.sent] == ["response.create"]
    await e._server({"type": "response.created", "response": {"id": "r"}})
    await e._server({"type": "response.done", "response": {"id": "r", "status": "completed", "output": []}})
    assert [k for k, _ in e.sent] == ["response.create", "response.create"]


async def test_tools_run_then_it_answers_and_a_heart_is_silent(e):
    call = lambda args: {"type": "function_call", "status": "completed", "name": "quick", "call_id": "c", "arguments": args}
    await e._run_tools([call('{"action":"heart"}')])
    assert "response.create" not in [k for k, _ in e.sent]
    await e._run_tools([call('{"action":"time"}')])
    assert e.sent[-1][0] == "response.create"


async def test_hold_word_and_release_word(e):
    async def say(text):
        await e._server({"type": "input_audio_buffer.committed", "item_id": text})
        await e._server({"type": "conversation.item.input_audio_transcription.completed", "item_id": text, "transcript": text})
    await say("Hold.")
    assert e.hold and e.session()["audio"]["input"]["turn_detection"]["create_response"] is False
    await say("first thing")
    await say("second thing")
    assert e.held == 2
    e.sent.clear()
    e.asked = e.active = False
    await say("Release")
    assert not e.hold and e.sent[-1][0] == "response.create" and "last 2 turns" in e.sent[-1][1]["response"]["instructions"]


async def test_closing_the_mic_mid_sentence_still_ends_the_sentence(e):
    e.user_talking = True
    await e.set_muted(True)
    assert e.sent[-1][0] == "input_audio_buffer.append" and e.muted


async def test_a_new_conversation_forgets(e):
    e.remember("user", "secret plan")
    assert any("secret" in r["text"] for r in e.past())
    await e.new()
    assert e.past() == []


async def test_only_thinking_models_get_an_effort(e):
    assert e.session()["reasoning"] == {"effort": "low"}
    e.settings.values["model"] = "gpt-realtime"
    assert "reasoning" not in e.session()


# ── the wake word ────────────────────────────────────────────────────────────

def test_jessica_is_heard_and_other_words_are_not():
    import subprocess
    from realtalk.wake import Wake
    wake = Wake()

    def score(text, voice="Samantha"):
        f = tempfile.mktemp(suffix=".wav")
        subprocess.run(["say", "-v", voice, "-o", f, "--data-format=LEI16@24000", text], check=True)
        pcm = bytes(48000) + open(f, "rb").read()[4096:] + bytes(48000)
        os.unlink(f)
        wake.reset()
        n = audio.MS * 40
        return max(wake.feed(pcm[i:i + n]) for i in range(0, len(pcm) - n, n))
    assert max(score("Jessica"), score("Jessica!", "Daniel"), score("Jessica", "Karen")) > 0.75
    assert score("What a lovely afternoon for a walk") < 0.5


# ── the screen ───────────────────────────────────────────────────────────────

async def test_the_screen_answers_every_key(e, monkeypatch, asked_of_the_mac):
    from realtalk.tui import Main, Palette, RealTalk, SettingsBox
    hang = asyncio.Event()
    monkeypatch.setattr(e, "run", lambda: hang.wait())
    e.camera.start = lambda: asyncio.sleep(0)
    app = RealTalk(e)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        main = app.screen
        assert isinstance(main, Main)
        async def press(*keys):
            await pilot.press(*keys)
            await pilot.pause(0.1)
        await press("tab")
        assert e.muted
        await press("tab")
        assert not e.muted
        await press("space")
        assert e.hold
        await press("enter")
        assert not e.hold
        await pilot.press("h", "i", "space", "v")                 # typing: space and v are letters now
        assert main.query_one("#composer").text == "hi v" and not e.hold
        await pilot.press("escape")
        assert main.focused is None and main.query_one("#composer").text == "hi v"
        await press("backspace")
        assert main.query_one("#composer").text == "hi "
        await press("v", "escape")
        await pilot.press("enter")
        await pilot.pause()
        assert any(b.get("item", {}).get("role") == "user" for k, b in e.sent)
        await pilot.press("ctrl+k")
        assert isinstance(app.screen, Palette)
        await press(*"heart")
        await pilot.press("enter", *"blue", "enter")
        await pilot.pause(0.2)
        assert ("pop", {"text": "💙", "name": "blue heart", "secs": 1.4}) in e.native.calls
        await pilot.press("ctrl+s")
        assert isinstance(app.screen, SettingsBox)
        await pilot.press("down", "right", "escape")
        assert e.settings.speed == 1.3
        await pilot.press("ctrl+s", "down", "backspace", "escape")
        assert e.settings.speed == 1.25
        await pilot.press("question_mark")
        assert app.screen is not main
        await pilot.press("escape")
        asked = asyncio.create_task(e.command({"cmd": "ask", "text": "Lunch?", "options": ["yes", "no"]}))
        await pilot.pause()
        await pilot.press("2")
        assert (await asked)["text"] == "no"
        await pilot.click("#b-mute")
        await pilot.pause()
        assert e.muted
        await press("ctrl+t")
        for c in "/volume 30":
            await pilot.press({"/": "slash", " ": "space"}.get(c, c))
        await pilot.press("enter")
        for _ in range(60):                                                      # it runs a program, which takes a moment
            await pilot.pause(0.05)
            if any("volume" in line.body for line in main.query("Line")):
                break
        assert any("volume" in line.body for line in main.query("Line"))
        assert "set volume output volume 30" in asked_of_the_mac()               # asked, and stopped by conftest.py


# ── the voice gate ───────────────────────────────────────────────────────────

def test_the_gate_lets_a_person_through_with_the_first_word():
    talking = False
    g = audio.VoiceGate(300, lambda: talking)
    n = audio.MS * audio.CHUNK_MS // 2
    faint, loud = (900).to_bytes(2, "little") * n, (6000).to_bytes(2, "little") * n
    t = 0.0
    for _ in range(100):
        t += .04
        assert g.pass_(loud, True, t) == []                       # however loud: if nobody talks, it is ours
    talking = True
    got = g.pass_(loud, True, t)
    assert len(got) == 25                                         # the whole last second, so the first word is in it
    assert g.pass_(faint, True, t + .04) == [faint]
    talking = False
    assert g.pass_(faint, True, t + 1) == [faint] and g.pass_(faint, True, t + 3) == []
    assert g.pass_(faint, False, t + 4) == [faint]                # it is quiet: everything passes
    assert g.pass_(loud, True, t + 5) == []                       # and the next reply starts closed
    talking = True
    assert audio.VoiceGate(300, lambda: True).pass_((90).to_bytes(2, "little") * n, True, 1) == []


# ── events: any harness ──────────────────────────────────────────────────────

import subprocess
import sys

from realtalk import events


def cli(*args, **kw):
    return subprocess.run([sys.executable, "-m", "realtalk.cli", *args], capture_output=True, text=True, timeout=20, cwd=str(config.ROOT), **kw)


@pytest.fixture
def clean_events():
    for f in [config.path("events.jsonl"), *config.path("listeners").glob("*")] if config.path("listeners").exists() else [config.path("events.jsonl")]:
        f.unlink(missing_ok=True)


def test_events_are_numbered_without_gaps_across_processes(clean_events):
    code = "from realtalk import events\nfor i in range(40): events.publish('user', 'שלום ' + str(i))"
    ps = [subprocess.Popen([sys.executable, "-c", code], cwd=str(config.ROOT)) for _ in range(4)]
    assert all(p.wait(20) == 0 for p in ps)
    assert [e["id"] for e in events.after(0)] == list(range(1, 161))


def test_a_listener_gets_everything_once_even_after_being_away(clean_events):
    events.publish("user", "before anyone listened")
    assert cli("listen", "--as", "lab", "--wait", "--timeout", "0.5").returncode == 3          # nothing new, and it says so
    events.publish("user", "first\nline two")
    events.publish("assistant", "not for a user-only listener")
    events.publish("user", "second")
    got = cli("listen", "--as", "lab", "--wait")
    assert got.returncode == 0 and [x.split("user: ")[1] for x in got.stdout.splitlines()] == ["first line two", "second"]
    assert cli("listen", "--as", "lab", "--wait", "--timeout", "0.5").stdout == ""
    assert "4 " not in cli("listeners").stdout and "0 waiting" in cli("listeners").stdout


def test_a_stream_prints_as_it_happens_and_two_harnesses_do_not_disturb_each_other(clean_events):
    ps = [subprocess.Popen([sys.executable, "-m", "realtalk.cli", "listen", "--as", n, "--json"], stdout=subprocess.PIPE, text=True, cwd=str(config.ROOT)) for n in ("one", "two")]
    end = time.monotonic() + 10
    while sum(r["live"] for r in events.listeners()) < 2 and time.monotonic() < end:
        time.sleep(.05)
    assert cli("listen", "--as", "one").returncode == 1            # the same name twice is refused
    began = time.monotonic()
    events.publish("user", "hello both", session="s", source="voice", held=False)
    import json
    for p in ps:
        e = json.loads(p.stdout.readline())
        assert (e["v"], e["text"], e["source"]) == (1, "hello both", "voice")
    assert time.monotonic() - began < 1
    for p in ps:
        p.terminate()
        p.wait(5)
    assert not any(r["live"] for r in events.listeners())


async def test_a_push_connection_retries_until_it_is_taken(clean_events, tmp_path, monkeypatch):
    script = tmp_path / "take.sh"
    script.write_text(f'#!/bin/sh\n[ -f {tmp_path}/ready ] || exit 1\ncat >> {tmp_path}/got\necho "$REALTALK_TEXT" >> {tmp_path}/text\n')
    script.chmod(0o755)
    assert cli("connect", "notes", "--", str(script)).returncode == 0
    events.publish("user", "one $(touch /tmp/never)")
    events.publish("user", "two")
    task = asyncio.create_task(events.deliver_forever())
    await asyncio.sleep(1)
    (tmp_path / "ready").touch()
    for _ in range(100):
        await asyncio.sleep(.1)
        if events.load("notes")["cursor"] == 2:
            break
    task.cancel()
    assert (tmp_path / "text").read_text() == "one $(touch /tmp/never)\ntwo\n" and not os.path.exists("/tmp/never")
    assert cli("disconnect", "notes").returncode == 0


async def test_the_model_is_told_who_else_hears_the_user(e):
    assert "also reach" not in e.session()["instructions"]
    e.audience = ["lab"]
    assert "also reach lab" in e.session()["instructions"]
    await e.command({"cmd": "event", "from": "lab", "text": "the fix is in"})
    await asyncio.sleep(.05)
    said = [b["item"]["content"][0]["text"] for k, b in e.sent if k == "conversation.item.create"]
    assert "Message from lab" in said[-1] and "the fix is in" in said[-1]


# ── using any app ────────────────────────────────────────────────────────────

from realtalk.computer import Computer
from realtalk.native import NativeError


class FakeChat:
    """A pretend chat app: a search field, two chats, and a message field that appears when a chat opens."""

    def __init__(self):
        self.query, self.open, self.message, self.sent, self.cursor, self.calls = "", "", "", [], None, []

    def nodes(self):
        n = lambda r, role, label, value="", field=False: {"r": r, "role": role, "label": label, "value": value, "x": 10 * r, "y": 100 * r, "press": not field, "field": field, "focused": self.cursor == r, "selected": False, "enabled": True}
        out = [n(1, "TextField", "Search", self.query, True)]
        out += [x for x in (n(2, "Button", "Gordon, see you, 17:02"), n(3, "Button", "Gordon work, ok, 12:00"), n(4, "Button", "Dana, hi, 11:00")) if self.query.lower() in x["label"].lower()]
        if self.open:
            out += [n(8, "Heading", self.open), n(9, "TextArea", "Message", self.message, True), n(10, "Button", "Send")]
            out[-3]["press"] = False
        return out

    async def call(self, op, timeout=5, **a):
        self.calls.append((op, a))
        if op == "apps":
            return {"apps": [{"name": "Chat", "path": "/Applications/Chat.app", "front": True, "hidden": False}]}
        if op == "look":
            return {"app": "Chat", "window": "Chat", "front": True, "nodes": self.nodes()}
        if op == "press":
            label = next(n["label"] for n in self.nodes() if n["r"] == a["ref"])
            if label == "Send":
                self.sent.append((self.open, self.message)); self.message = ""
            else:
                self.open = label.split(",")[0]
        if op == "type_in":
            if a["ref"] == 1:
                self.query = a["text"]
            else:
                self.message += a["text"]
            self.cursor = a["ref"]
            return {"value": a["text"], "verified": True}
        if op == "keys" and a["combo"] == "return" and self.cursor == 9:
            self.sent.append((self.open, self.message)); self.message = ""
        return {}


async def test_it_can_find_a_chat_write_and_send():
    c = Computer(FakeChat())
    seen = await c.run({"action": "look", "app": "chat"})
    assert 'field "Search" (empty)' in seen and "Gordon" in seen
    out = await c.run({"action": "click", "target": "Gordon"})                # exact name before the comma wins over "Gordon work"
    assert 'heading "Gordon"' in out and 'field "Message"' in out
    assert "now says" in await c.run({"action": "type", "target": "Message", "text": "שלום"})
    await c.run({"action": "key", "keys": "return"})
    assert c.native.sent == [("Gordon", "שלום")]


async def test_send_needs_the_user_to_have_asked():
    c = Computer(FakeChat())
    await c.run({"action": "click", "app": "chat", "target": "Dana"})
    await c.run({"action": "type", "target": "Message", "text": "hi"})
    with pytest.raises(quick.Refused, match="cannot be taken back"):
        await c.run({"action": "click", "target": "Send"})
    assert c.native.sent == []
    await c.run({"action": "click", "target": "Send", "asked": True})
    assert c.native.sent == [("Dana", "hi")]


async def test_it_asks_instead_of_guessing():
    c = Computer(FakeChat())
    for target, why in (("go", "several"), ("Yossi", "not on screen"), ("77", "not on screen")):
        with pytest.raises(quick.Refused, match=why):
            await c.run({"action": "click", "app": "chat", "target": target})
    with pytest.raises(quick.Refused, match="not something to type in|not on screen"):
        await c.run({"action": "type", "target": "Dana", "text": "x"})
    assert not [x for x in c.native.calls if x[0] in ("press", "type_in")]


async def test_plain_words_can_be_clicked_when_there_is_only_one():
    c = Computer(FakeChat())
    was = c.native.nodes
    word = lambda r, label: {"r": r, "role": "StaticText", "label": label, "value": "", "x": 5, "y": 5 * r, "press": False, "field": False, "focused": False, "selected": False, "enabled": True}
    c.native.nodes = lambda: was() + [word(20, "Find people"), word(21, "Twice"), word(22, "Twice")]
    await c.run({"action": "click", "app": "chat", "target": "Find people"})
    assert c.native.calls[-1][0] == "look" and ("press", {"ref": 20, "how": "press"}) in c.native.calls
    with pytest.raises(quick.Refused):
        await c.run({"action": "click", "target": "Twice"})


async def test_nothing_is_typed_when_the_cursor_cannot_be_confirmed():
    c = Computer(FakeChat())
    was = c.native.call

    async def refuse(op, **a):
        if op == "type_in":
            raise NativeError("I could not put the cursor in that field, so nothing was typed", "nofield")
        return await was(op, **a)
    c.native.call = refuse
    t = tools.Tools(c.native, Settings(), Host())
    out = await t.run("computer", {"action": "type", "app": "chat", "target": "Search", "text": "x"})
    assert not out["ok"] and "nothing was typed" in out["text"]


def test_no_program_that_acts_on_the_mac_can_run_from_a_test():
    for name in ("osascript", "open", "afplay", "say", "pbcopy", "screencapture"):
        assert "realtalk-shim-" in shutil.which(name)
    for f in (Path(__file__).parent.parent / "realtalk").rglob("*.py"):
        assert not re.search(r"/usr/bin/(osascript|open|afplay|say|pbcopy|screencapture)", f.read_text()), f       # a full path would go around it


def test_a_long_log_in_hebrew_never_stops_the_events(clean_events):
    """This froze it for real: the last 64 KB began in the middle of a letter, and from then on every event failed."""
    file = config.path("events.jsonl")
    for shift in range(6):                                                                     # every place inside a letter, and between
        file.write_text("".join(json.dumps({"id": i, "kind": "user", "text": "שלום ❯ 🔥 " * 40}, ensure_ascii=False) + "\n" for i in range(1, 200)) + " " * shift + json.dumps({"id": 200, "text": "א" * 50000}, ensure_ascii=False) + "\n", encoding="utf-8")
        assert file.stat().st_size > 70000
        assert events.publish("user", "עוד אחד")["id"] == 201 and events.publish("tool", "x" * 9)["id"] == 202 and events.newest() == 202
    file.write_bytes(b"\x80\x81 broken\n" + b'{"id": 7, "kind": "user", "text": "x"}\n' + b"\xd7")          # a file cut off in the middle by a crash
    assert events.publish("user", "עוד")["id"] == 8 and events.after(7)[-1]["text"] == "עוד" and events.newest() == 8


async def over(e, text, sure=False, saying="I can close the window for you, or leave it exactly as it is now, whatever you like best"):
    """It is speaking, something is heard over it, and this is what the transcriber makes of it."""
    e.replies["r"] = {"text": saying, "response": "resp", "done": True}
    e.speaker.write("r", b"\1\0" * 24000 * 6)
    e.gate.sure = sure
    await e._take({"type": "input_audio_buffer.speech_started"})
    held = e.speaker.hold
    await e._take({"type": "input_audio_buffer.committed", "item_id": "u"})
    held = held or e.speaker.hold
    await e._take({"type": "conversation.item.input_audio_transcription.completed", "item_id": "u", "transcript": text})
    return held


async def test_unsure_by_the_sound_the_words_decide(e):
    held = await over(e, "No, I meant the other one, the one with the photos")
    assert not held and "resp" in e.cut and not e.speaker.queue and any(k == "conversation.item.truncate" for k, _ in e.sent)      # it had not stopped before; now it does


async def test_its_own_words_do_not_even_make_it_pause(e):
    """four times it heard itself, and stopped for a moment each time."""
    held = await over(e, "leave it exactly as it is")
    assert not held and e.speaker.queue and "resp" not in e.cut and not e.speaker.hold and ("conversation.item.delete", {"item_id": "u"}) in e.sent
    assert not e.by_words and not e.verdicts


async def test_sure_by_the_sound_it_is_quiet_at_once(e):
    assert await over(e, "No, I meant the other one", sure=True) and "resp" in e.cut
