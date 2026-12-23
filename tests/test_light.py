"""The Caps Lock light and the microphone. The rule: the microphone is never open while the light is off."""
import asyncio

import pytest

from realtalk import audio, engine as engine_mod
from realtalk.config import Settings
from realtalk.quick import Refused


@pytest.fixture
def make(monkeypatch, caps):
    """An engine whose microphone is a real Mic, over a pretend device that notes when it was open."""
    opened, sent = [], []

    async def spawn(self, own):
        class Out:
            async def readexactly(self, n):
                await asyncio.sleep(0.005)
                if not caps.on and mic_open(self_):
                    opened.append("read in the dark")
                return b"\x01\x20" * (n // 2)

        class Proc:
            returncode, pid, stdout = None, 0, Out()
        self_ = self
        self.proc = Proc()
        opened.append("open with the light on" if caps.on else "OPEN IN THE DARK")
        return b"\x01\x20" * (audio.MS * audio.CHUNK_MS // 2)

    def mic_open(m):
        return m.wanted.is_set() and m.proc is not None and m.proc.returncode is None

    def kill(self):
        if self.proc is not None:
            self.proc.returncode = 0
    monkeypatch.setattr(audio.Mic, "_spawn", spawn)
    monkeypatch.setattr(audio.Mic, "kill", kill)

    def go(on=True, **more):
        caps.on = on
        e = engine_mod.Engine(Settings(), silent=True, **more)
        e.connected = True

        async def append(pcm):
            sent.append((caps.on, len(pcm)))
        e._append = append
        e.jobs_ = [asyncio.create_task(e._mic_pump()), asyncio.create_task(e._tick())]
        return e
    go.opened, go.sent, go.open = opened, sent, mic_open
    return go


async def until(test, secs=2):
    for _ in range(int(secs / 0.01)):
        if test():
            return True
        await asyncio.sleep(0.01)
    return False


async def test_it_starts_as_the_light_is(make, caps):
    dark = make(False)
    assert dark.muted
    await asyncio.sleep(0.2)
    assert make.opened == [] and make.sent == [] and caps.log == []               # nothing was opened and the key was not touched
    lit = make(True)
    assert not lit.muted and await until(lambda: "open with the light on" in make.opened)


async def test_pressing_the_key_anywhere_opens_and_closes_it(make, caps):
    e = make(False)
    caps.on = True
    assert await until(lambda: not e.muted and make.open(e.mic) and make.sent)
    caps.on = False
    assert await until(lambda: e.muted and not make.open(e.mic))
    n = len(make.sent)
    await asyncio.sleep(0.15)
    assert len(make.sent) == n and all(lit for lit, _ in make.sent) and "OPEN IN THE DARK" not in make.opened
    assert caps.log == []                                                          # the user's own press is never "corrected"


async def test_opening_it_any_other_way_turns_the_light_on_first(make, caps):
    e = make(False)
    await e.set_muted(False)
    assert caps.log == [True] and caps.on and not e.muted and await until(lambda: make.open(e.mic))
    assert "OPEN IN THE DARK" not in make.opened
    await e.set_muted(True, "asked")
    assert not make.open(e.mic) and caps.log == [True, False] and not caps.on


async def test_no_light_no_microphone(make, caps):
    e = make(False)
    caps.broken = True
    said = []
    e.note = lambda t: said.append(t)
    await e.set_muted(False)
    assert e.muted and make.opened == [] and "stays closed" in " ".join(said)


async def test_a_light_that_will_not_go_off_does_not_keep_it_open(make, caps):
    e = make(True)
    await until(lambda: make.open(e.mic))
    caps.broken = True
    await e.set_muted(True)
    await asyncio.sleep(0.2)
    assert e.muted and not make.open(e.mic)                                        # closed, although the key still says on
    caps.broken, caps.on = False, False
    await asyncio.sleep(0.1)
    caps.on = True
    assert await until(lambda: not e.muted)                                        # and the key works again


async def test_even_with_the_clock_stopped_nothing_is_sent_in_the_dark(make, caps):
    e = make(True)
    e.jobs_[1].cancel()
    assert await until(lambda: make.sent)
    caps.on = False
    await asyncio.sleep(0.1)
    n = len(make.sent)
    await asyncio.sleep(0.1)
    assert len(make.sent) == n and all(lit for lit, _ in make.sent) and e.muted


async def test_the_wake_word_cannot_break_the_rule(make, caps):
    e = make(True)
    with pytest.raises(Refused, match="never happen"):
        await e.set_wake(True)


async def test_turning_the_rule_on_while_talking_brings_the_light(make, caps):
    e = make(False)
    e.settings.set("caps_gate", False)
    await e.set_muted(False)
    assert not e.muted and caps.log == []
    await e.change("caps_gate", True)
    assert caps.on and caps.log == [True] and not e.muted
