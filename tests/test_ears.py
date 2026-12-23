"""The lab was deaf and did not know it, it took its own voice for the user's, and a message went to the wrong agent."""
import asyncio
import json
import os
import time
import wave
from pathlib import Path

import numpy as np
import pytest

from realtalk import config, desk, events, hearing, sound
from realtalk.config import Settings
from realtalk.engine import Engine
from tests_native import FakeNative


@pytest.fixture
def lab():
    for f in config.path("listeners").glob("*") if config.path("listeners").exists() else []:
        f.unlink()
    config.path("events.jsonl").unlink(missing_ok=True)
    events.connect("lab", agent="claude:one")
    return "lab"


def got():
    return [(e["kind"], e["text"]) for e in events.after(0, ["user"], "lab")]


def test_who_stops_hearing_is_told_and_still_gets_what_is_about_realtalk(lab):
    events.publish("user", "good morning")
    events.hears(lab, "asked")
    events.publish("user", "open WhatsApp please")
    events.publish("user", "יש קטיעות במיקרופון והמעבדה צריכה לתקן")
    events.publish("user", "תמסור למוח שיש הרבה תקלות.")
    events.hears(lab, "all")
    said = got()
    assert [k for k, _ in said] == ["user", "hears", "user", "user", "hears"] and "You do NOT hear the rest" in said[1][1] and not any("WhatsApp" in t for _, t in said)
    events.hears(lab, "all")
    assert len(got()) == 5                                                       # nothing changed: nothing to tell


@pytest.mark.parametrize("said,ours", [("יש פה הרבה תקלות", True), ("the lab should fix it", True), ("it does not work", True), ("ריל טוק לא עונה לי", True), ("תפתח את וואטסאפ", False), ("what is the weather in Haifa", False)])
def test_what_is_about_realtalk(said, ours):
    assert hearing.about_us(said) == ours


async def test_a_report_says_when_the_reporter_is_deaf(lab):
    assert "You do NOT hear them" not in desk.Desk().report("one", "lab")
    events.hears(lab, "asked")
    assert "You do NOT hear them" in desk.Desk().report("two", "lab")


class Two:
    """The lab and another agent work in the same folder."""
    def __init__(self, d):
        from realtalk.agents import Agent
        self.sent = []
        d.agents = {i: Agent("claude", i.partition(":")[2], name=n, folder="/x/Livemind", state="idle", live=True, updated=time.time()) for i, n in (("claude:one", "realtalk"), ("claude:two", "shopkeeper"))}

        async def refresh(*a): return d.agents
        async def message(a, text, what=""): self.sent.append((a.name, text))
        d.refresh, d.message = refresh, message


@pytest.mark.parametrize("who", ["המוח", "the mind", "livemind", "lab", "המעבדה", "real talk"])
async def test_the_brain_and_the_lab_are_never_somebody_else(lab, who):
    d = desk.Desk(); two = Two(d)
    events.hears(lab, "asked")
    said = await d.delegate(who, "there are many glitches")
    assert two.sent[0][0] == "realtalk" and said.startswith("It went to lab") and ("cannot be reached" in said) == (who in desk.MIND)


async def test_it_does_not_hand_it_to_whoever_was_spoken_of_last(lab, monkeypatch):
    e = Engine(Settings(), silent=True, mic=False); e.connected = True
    two = Two(e.desk); events.hears(lab, "asked")
    monkeypatch.setattr(e, "past", lambda: [{"t": 1, "who": "user", "text": "תמסור למוח שיש הרבה תקלות."}])
    out = await e.tools.run("agents", {"action": "delegate", "who": "shopkeeper", "text": "there are many glitches"})
    assert not out["ok"] and "Use who=lab" in out["text"] and not two.sent
    assert (await e.tools.run("agents", {"action": "delegate", "who": "the mind", "text": "there are many glitches"}))["ok"] and two.sent[0][0] == "realtalk"
    monkeypatch.setattr(e, "past", lambda: [{"t": 1, "who": "user", "text": "tell shopkeeper that the map does not work"}])
    assert (await e.tools.run("agents", {"action": "delegate", "who": "shopkeeper", "text": "the map does not work"}))["ok"] and two.sent[1][0] == "shopkeeper"


async def test_a_dash_is_not_a_message(lab, monkeypatch, capsys):
    import io
    from realtalk import cli
    with pytest.raises(ValueError, match="no words"):
        await desk.Desk().delegate("lab", "-")
    seen = []

    async def delegate(self, who, text, new=False): seen.append((who, text)); return "ok"
    monkeypatch.setattr(desk.Desk, "delegate", delegate)
    monkeypatch.setattr("sys.stdin", io.StringIO("a whole page\nof words"))
    await asyncio.to_thread(cli.agents, ["send", "lab", "-"])
    assert seen == [("lab", "a whole page\nof words")]


def test_one_key_by_accident_makes_nobody_deaf(lab):
    from realtalk.tui import Main
    told = []

    class Screen:
        unhear_at, engine = 0.0, type("E", (), {"note": lambda s, t: told.append(t)})()
        def notify(self, t, **k): told.append(t)
    s = Screen()
    Main.action_hears(s)
    assert events.load("lab")["gets"] == "all" and "Press L again" in told[0]
    Main.action_hears(s)
    assert events.load("lab")["gets"] == "asked"
    Main.action_hears(s)
    assert events.load("lab")["gets"] == "all"                                     # to hear again, once is enough


# ── its own voice ────────────────────────────────────────────────────────────

@pytest.fixture
def e():
    e = Engine(Settings(), silent=True, mic=False)
    e.sent, e.connected = [], True

    async def send(kind, **body): e.sent.append((kind, body)); return True
    e.send = send
    e.native = e.tools.native = e.tools.quick.native = e.tools.computer.native = FakeNative()
    e.speaker._open = lambda: None
    return e


async def test_its_echo_after_it_has_finished_is_not_the_user(e, monkeypatch):
    """"בסדר, אני אסדר את הרשימה עכשיו" came back a second later as if the user had said it."""
    now = config.now_ms()
    monkeypatch.setattr(e, "past", lambda: [{"t": now - 2000, "who": "reply", "text": "בסדר, אני אסדר את הרשימה עכשיו."}, {"t": now - 1000, "who": "reply", "text": "yes"}])
    kept = []
    monkeypatch.setattr(e, "remember", lambda who, text, **k: kept.append((who, text)))
    for item, text in (("a", "בסדר, אני אסתר את הרשימה עכשיו. Yes."), ("b", "תקרא את הרשימה של הקניות בבקשה עכשיו")):
        e.heard[item] = ""; e.verdicts[item] = asyncio.get_running_loop().create_future()
        await e._heard(item, text)
    assert kept == [("user", "תקרא את הרשימה של הקניות בבקשה עכשיו")]


async def test_when_it_keeps_hearing_itself_the_lab_is_told(e, monkeypatch):
    from realtalk import health
    told = []
    monkeypatch.setattr(health, "report", lambda why, where, *a, **k: told.append((why, where)))
    for _ in range(5):
        e._heard_itself("x")
    assert len(told) == 1 and "its own voice" in told[0][0]


async def talked_over(e, part, text):
    """It is speaking, the ear opens, and looked at as a whole `part` of it was clearly somebody."""
    e.replies["r"] = {"text": "I can close the window for you, or leave it as it is", "response": "resp", "done": True}
    e.speaker.write("r", b"\1\0" * 24000 * 6)
    e.gate.open, e.mic.canceller.talker.person = True, lambda since: part
    await e._take({"type": "input_audio_buffer.speech_started"})
    assert e.speaker.hold                                                       # quiet at once, whoever it is
    await e._take({"type": "input_audio_buffer.committed", "item_id": "u"})
    await e._take({"type": "conversation.item.input_audio_transcription.completed", "item_id": "u", "transcript": text})


async def test_garbled_echo_is_known_by_its_sound(e, monkeypatch):
    """"עכשיו זה במצב full" came back as "תבנה מצב חול". No word gives that away; the sound does."""
    kept = []
    monkeypatch.setattr(e, "remember", lambda who, text, **k: kept.append(text) if who == "user" else None)
    await talked_over(e, 0.04, "תבנה מצב חול")
    assert not kept and e.speaker.queue and not e.speaker.hold and "resp" not in e.cut and ("conversation.item.delete", {"item_id": "u"}) in e.sent and len(e.itself) == 1       # it goes on from the same word


async def test_a_person_over_it_stops_it(e, monkeypatch):
    kept = []
    monkeypatch.setattr(e, "remember", lambda who, text, **k: kept.append(text) if who == "user" else None)
    await talked_over(e, 0.5, "רגע, לא התכוונתי לזה בכלל")
    assert kept == ["רגע, לא התכוונתי לזה בכלל"] and "resp" in e.cut and not e.speaker.queue


def test_only_a_person_opens_the_ear():
    """1.11 opened it whenever somebody might be talking. In his real room that was its own voice, half of the time."""
    from realtalk import audio
    e = Engine(Settings(), silent=True, mic=False)
    e.mic.canceller.talker.score = 0.4                                           # maybe
    loud = (np.ones(960, "<i2") * 9000).tobytes()
    assert not any(e.gate.pass_(loud, True, t / 25) for t in range(20))
    e.mic.canceller.talker.score = 0.9
    assert e.gate.pass_(loud, True, 1.0) and isinstance(e.gate, audio.VoiceGate)


# ── the sound that is kept ───────────────────────────────────────────────────

def test_the_sound_is_kept_only_when_wanted_and_the_oldest_goes_first(monkeypatch):
    for f in sound.folder().glob("*"):
        f.unlink()
    now, on = [1798055905000], [False]
    monkeypatch.setattr(sound, "now_ms", lambda: now[0])
    r = sound.Recorder(lambda: on[0], lambda: 9)
    piece = lambda v: (np.ones(960, "<i2") * v).tobytes()

    def go(seconds):
        for _ in range(int(seconds * 25)):
            now[0] += 40
            r.add(piece(1), piece(2), piece(3))
    go(2)
    assert not list(sound.folder().glob("*.wav"))
    on[0] = True
    go(40); r.mark("heard", text="היי", noise=""); on[0] = False; go(1)
    files = sorted(sound.folder().glob("*.wav"))
    assert len(files) == 2 and all(f.stat().st_mode & 0o77 == 0 for f in files)
    with wave.open(str(files[0])) as w:
        assert (w.getnchannels(), w.getframerate(), w.getnframes()) == (3, 24000, 720000) and np.frombuffer(w.readframes(1), "<i2").tolist() == [1, 2, 3]
    m = sound.marks(files[1].name)
    assert m[0]["text"] == "היי" and 9 < m[0]["at"] < 11 and r.wave is None
    on[0] = True; go(65); r.end()
    assert sum(f.stat().st_size for f in sound.folder().glob("*.wav")) < 14_000_000 and not files[0].exists()


def test_the_same_sound_can_be_tried_again(monkeypatch):
    from room import scene
    for f in sound.folder().glob("*"):
        f.unlink()
    monkeypatch.setattr(sound, "now_ms", lambda: 1798055905000 + r.count * 1000 // 24000 if r.wave else 1798055905000)
    r = sound.Recorder(lambda: True)
    for at in (None, 3.0):
        far, mic, _ = scene(0, 0.5, near_at=at, same_room=True)
        r.add(mic.astype("<i2").tobytes(), far.astype("<i2").tobytes(), mic.astype("<i2").tobytes())
        r.end()
        time.sleep(0.01)
        r.began += 1
    files = sorted(sound.folder().glob("*.wav"))
    assert files


def spoken(voice_, text="Take the second street on the left and then go on until you see the river"):
    import subprocess, tempfile
    f = tempfile.mktemp(suffix=".wav")
    subprocess.run(["/usr/bin/say", "-v", voice_, "-o", f, "--data-format=LEI16@24000", text], check=True)
    d = Path(f).read_bytes()[4096:]; os.unlink(f)
    return d


def test_how_high_a_voice_is():
    from realtalk.voice import pitch
    t = np.arange(48000) / 24000
    for hz in (90, 120, 200, 300):
        x = sum(np.sin(2 * np.pi * hz * k * t) / k for k in range(1, 9))
        assert abs(pitch((x / abs(x).max() * 9000).astype("<i2").tobytes()) - hz) < hz * .03
    assert pitch(bytes(96000)) == 0 and pitch(b"") == 0 and pitch((np.random.default_rng(1).normal(0, 3000, 48000)).astype("<i2").tobytes()) == 0
    low, high = pitch(spoken("Daniel")), pitch(spoken("Samantha"))
    assert 70 < low < 150 < 160 < high < 260


async def test_a_film_on_the_same_mac_is_not_the_user(tmp_path):
    """A video was playing, its narrator said a sentence, and realtalk answered it."""
    from realtalk import audio, config
    from realtalk.engine import Engine
    from realtalk.voice import pitch
    e = Engine(silent=True, muted=False, mic=True); sent, playing = [], []

    async def send(kind, **d): sent.append((kind, d)); return True

    async def call(op, timeout=5, **a):
        assert op == "playing"; return {"apps": [{"pid": 77, "bundle": b} for b in playing]}
    e.send = send; e.native = type("N", (), {"call": staticmethod(call)})(); e.connected = True

    async def says(who, item, text):
        await e._take({"type": "input_audio_buffer.speech_started", "item_id": item}); d = spoken(who); e.lately.clear()
        for i in range(0, len(d), audio.MS * audio.CHUNK_MS): e.lately.append((time.monotonic(), d[i:i + audio.MS * audio.CHUNK_MS]))
        await e._take({"type": "input_audio_buffer.committed", "item_id": item}); n = len(sent)
        await e._take({"type": "conversation.item.input_audio_transcription.completed", "item_id": item, "transcript": text})
        return [r for r in config.rows("history.jsonl") if r.get("text") == text][-1]["who"], [k for k, _ in sent[n:]]
    playing[:] = ["com.google.Chrome.helper"]
    assert (await says("Samantha", "a0", "it knows nothing yet about him"))[0] == "user"                      # in doubt it is the user
    playing[:] = ["", "com.apple.CoreSpeech"]                                                               # these always are
    for i in range(3): assert (await says("Daniel", f"b{i}", f"this is really me, number {i}"))[0] == "user"
    assert len(e.whose.heard) == 3 and json.loads(config.path("voice.json").read_text()) == {"pitch": e.whose.heard}
    assert (await says("Samantha", "c", "somebody else in the room"))[0] == "user"                          # nothing is playing: a guest may talk to it
    e.whose.heard = e.whose.heard[:3]
    playing[:] = ["com.google.Chrome.helper"]
    who, did = await says("Samantha", "d", "the narrator of a film"); assert who == "noise" and "conversation.item.delete" in did
    assert (await says("Daniel", "f", "but this is me over the film"))[0] == "user" and len(e.whose.heard) == 3
    assert "Chrome" in [r for r in config.rows("history.jsonl") if r.get("text") == "the narrator of a film"][-1]["why"]
    for t in list(e.jobs): t.cancel()


async def test_words_that_are_there_at_once_are_no_fault(monkeypatch):
    """The words had come while it looked whose voice it was: judged, before the wait for them had even begun."""
    from realtalk import health
    from realtalk.engine import Engine
    e = Engine(silent=True, muted=False, mic=True); wrong = []
    monkeypatch.setattr(health, "report", lambda why, *a, **k: wrong.append(repr(why)))

    async def send(kind, **d): return True
    e.send = send; e.connected = True
    await e._take({"type": "input_audio_buffer.speech_started", "item_id": "a"})
    await e._take({"type": "input_audio_buffer.committed", "item_id": "a"})                  # nothing here gives the loop a turn in between
    await e._take({"type": "conversation.item.input_audio_transcription.completed", "item_id": "a", "transcript": "go to the harbour, please"})
    await asyncio.sleep(.05)
    assert wrong == [] and not e.verdicts and not e.speaker.hold
    for t in list(e.jobs): t.cancel()


async def test_an_app_does_not_ask_who_plays_when_it_can_be_the_user(monkeypatch):
    """Asking starts a helper program there, and holds up the answer; it is only worth it when the voice is not theirs."""
    from realtalk import audio
    from realtalk.engine import Engine
    from realtalk.voice import Whose
    e = Engine(silent=True, muted=False, mic=True); asked = []

    async def call(op, timeout=5, **a): asked.append(op); return {"apps": [{"pid": 77, "bundle": "com.google.Chrome.helper"}]}
    e.native = type("N", (), {"call": staticmethod(call)})(); e.whose = Whose([105, 110, 118]); monkeypatch.setattr(config, "KEEPS", False)
    for who, other, times in (("Daniel", "", 0), ("Samantha", "Chrome", 1)):
        d = spoken(who); e.lately.clear(); e.talk_began = time.monotonic()
        for i in range(0, len(d), audio.MS * audio.CHUNK_MS): e.lately.append((time.monotonic(), d[i:i + audio.MS * audio.CHUNK_MS]))
        assert await e._another_voice("a") == other and len(asked) == times


@pytest.mark.parametrize("echo", [0.0, 0.0008])
@pytest.mark.parametrize("who,loud", [("Daniel", .3), ("Samantha", .3), ("Daniel", .1)])
def test_with_headphones_somebody_is_heard_over_it_too(who, loud, echo):
    """Nothing of its own voice comes back, and it waited for that before it listened for anybody. Then it took the first person who spoke for its echo."""
    from realtalk import audio
    c = audio.EchoCanceller(); far = np.frombuffer(spoken("Karen", "It was a dark night, and the wind went around the house. Nobody had seen the old man for days, and the light in the window was still on. " * 2), "<i2")
    near = np.frombuffer(spoken(who, "Stop. Take me home, please."), "<i2").astype(float) * loud; noise = np.random.default_rng(3); size, at, now, first, before = audio.RATE // 25, int(2.8 * audio.RATE), 100., None, 0
    mic = far.astype(float) * echo + noise.normal(0, 12, len(far)); mic[at:at + len(near)] += near
    for i in range(0, at + len(near) - size, size):
        c.played(far[i:i + size].tobytes(), now); now += .04; c.clean(mic[i:i + size].astype("<i2").tobytes(), now)
        before += i < at and c.talker.talking
        if i >= at and c.talker.talking and first is None: first = (i - at) / audio.RATE
    assert before == 0 and first is not None and first < 1.0, first
