"""realtalk inside other apps: `realtalk engine`, for real, as the processes they are. Only OpenAI, the microphone and the light are pretended."""
import asyncio
import base64
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import websockets

from realtalk import config
from realtalk.ear import Ear

ROOT = config.ROOT


def last_was(line):
    return line["said"] and line["said"][-1].startswith("long")


class OpenAI:
    """Remembers everything each line was told, and answers from exactly that."""

    def __init__(self): self.lines = []

    async def __call__(self, ws):
        line = {"said": [], "audio": 0, "session": None, "n": 0, "kinds": [], "url": ws.request.path}
        self.lines.append(line)
        send = lambda **e: ws.send(json.dumps(e))
        item, told = 0, 0

        async def reply(text):
            line["n"] += 1; r, i = f"resp{line['n']}", f"it{line['n']}"
            await send(type="response.created", response={"id": r})
            await send(type="response.output_item.added", response_id=r, item={"id": i, "type": "message"})
            await send(type="response.output_audio_transcript.delta", response_id=r, item_id=i, delta=text)
            await send(type="response.output_audio.delta", response_id=r, item_id=i, delta=base64.b64encode(speech("It was a dark night, and the wind went around the house. Nobody had seen the old man for days, and the light in the window was still on. " * 2, "Daniel") if last_was(line) else b"\1\0" * 2400).decode())
            await send(type="response.output_audio.done", response_id=r, item_id=i)
            await send(type="response.done", response={"id": r, "status": "completed", "conversation_id": "c", "usage": {"total_tokens": 10, "input_tokens": 7, "output_tokens": 3}, "output": [{"id": i, "type": "message", "content": [{"transcript": text}]}]})
        async for raw in ws:
            e = json.loads(raw); k = e["type"]; line["kinds"].append(k)
            if k == "session.update":
                line["session"] = e["session"]; await send(type="session.updated", session=e["session"])
            elif k == "conversation.item.create":
                it = e["item"]
                line["said"].append(it.get("output") or " ".join(c.get("text", "") for c in it.get("content") or []))
                if it["type"] == "function_call_output": line["last"] = "result"
                elif it["role"] == "user": line["last"] = line["said"][-1]
            elif k == "response.create":
                last = line.get("last", "")
                if last.startswith("tool:"):
                    line["n"] += 1; line["last"] = ""
                    r = f"resp{line['n']}"
                    await send(type="response.created", response={"id": r})
                    await send(type="response.done", response={"id": r, "status": "completed", "conversation_id": "c", "output": [{"id": "f", "type": "function_call", "status": "completed", "call_id": "c1", "name": last[5:], "arguments": '{"to": "home"}'}]})
                else:
                    await reply("I know: " + " | ".join(line["said"]))
            elif k == "input_audio_buffer.append":
                line["audio"] += len(base64.b64decode(e["audio"])); told += 1
                if line["session"]["type"] == "transcription" and told % 5 == 0:
                    await send(type="conversation.item.input_audio_transcription.delta", item_id=f"u{item}", delta=f"word{told // 5} ")
            elif k == "input_audio_buffer.commit":
                await send(type="conversation.item.input_audio_transcription.completed", item_id=f"u{item}", transcript=f"sentence {item} of {told // 5} words"); item += 1; told = 0


@pytest.fixture
async def world(tmp_path, monkeypatch):
    ai = OpenAI()
    server = await websockets.serve(ai, "127.0.0.1", 0, max_size=None)
    home = tmp_path / "main"; home.mkdir()
    (tmp_path / "light").write_text("off"); (tmp_path / "mic.raw").write_bytes(b"")
    env = {**os.environ, "REALTALK_HOME": str(home), "REALTALK_PRETEND": json.dumps({"server": f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/", "mic": str(tmp_path / "mic.raw"), "light": str(tmp_path / "light")})}
    env.pop("REALTALK_SHARED", None)
    apps = []

    class App:
        def __init__(self, name, **more):
            self.file = tmp_path / f"{name}.json"; self.file.write_text(json.dumps({"v": 1, "name": name, "home": str(tmp_path / f"home-{name}"), **more})); self.got = []

        async def open(self):
            self.p = await asyncio.create_subprocess_exec(sys.executable, "-c", "from realtalk.cli import main; main()", "engine", "--profile", str(self.file), stdin=-1, stdout=-1, cwd=str(ROOT), env=env, limit=1 << 22)
            self.reader = asyncio.create_task(self.read()); apps.append(self)
            await self.until(lambda r: r["is"] == "ready")
            return self

        async def read(self):
            while line := await self.p.stdout.readline(): self.got.append({**json.loads(line), "_t": time.monotonic()})

        def do(self, what, **m): self.p.stdin.write((json.dumps({"do": what, **m}) + "\n").encode())

        async def until(self, test, secs=8, since=0):
            end = time.monotonic() + secs
            while time.monotonic() < end:
                for r in self.got[since:]:
                    if test(r): return r
                await asyncio.sleep(.02)
            raise AssertionError(f"never came; got {[{k: v for k, v in r.items() if k != '_t'} for r in self.got[-12:]]}")

        def mark(self): return len(self.got)

        async def talk(self):
            n = self.mark(); self.do("mode", mode="talk"); return await self.until(lambda r: r["is"] == "ready" and r["mode"] == "talk", since=n)

        async def ask(self, text):
            n = self.mark(); self.do("type", text=text); return (await self.until(lambda r: r["is"] == "reply" and r["done"] and r["text"] and not r.get("cut"), since=n))["text"]      # not the end of the answer before
    monkeypatch.setenv("REALTALK_SHARED", str(home / "ear"))
    yield type("World", (), {"app": App, "ai": ai, "home": home, "dir": tmp_path, "light": tmp_path / "light", "mic": tmp_path / "mic.raw", "env": env})
    for a in apps:
        if a.p.returncode is None: a.p.stdin.close()
        try: await asyncio.wait_for(a.p.wait(), 5)
        except asyncio.TimeoutError: a.p.kill()
        a.reader.cancel()
    server.close(); await asyncio.sleep(.05)


def rss(pid):
    return int(subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout or 0) / 1024


def children(pid):
    return [int(x) for x in subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()]


async def test_ten_that_are_off_cost_next_to_nothing(world):
    many = await asyncio.gather(*(world.app(f"app{i}").open() for i in range(10)))
    await asyncio.sleep(.5)
    cpu = lambda: sum(float(t.split(":")[-1]) for a in many for t in [subprocess.run(["ps", "-o", "time=", "-p", str(a.p.pid)], capture_output=True, text=True).stdout.strip()])
    was = cpu(); await asyncio.sleep(1.5)
    sizes = [rss(a.p.pid) for a in many]
    print(f"\nten that are off: {sum(sizes):.0f} MB together, {max(sizes):.0f} the largest, {cpu() - was:.2f} seconds of processor in 1.5 seconds")
    assert max(sizes) < 22 and cpu() - was <= 0.02 and not any(children(a.p.pid) for a in many) and not world.ai.lines


async def test_nothing_crosses_from_one_to_the_other_or_to_the_disk(world):
    a, b = await world.app("bakery", persona="You sell bread.", tools=[{"name": "oven", "description": "x"}]).open(), await world.app("library", persona="You lend books.", memory="session").open()
    await a.talk(); await b.talk()
    await a.ask("the secret is TANGERINE"); await b.ask("the secret is ACCORDION")
    b.do("context", text="the reader is called QUINCE")
    knows_a, knows_b = await a.ask("what do you know?"), await b.ask("what do you know?")
    assert "TANGERINE" in knows_a and "ACCORDION" not in knows_a and "QUINCE" not in knows_a and "ACCORDION" in knows_b and "QUINCE" in knows_b and "TANGERINE" not in knows_b
    one, two = world.ai.lines[0]["session"], world.ai.lines[1]["session"]
    assert [t["name"] for t in one["tools"]] == ["oven"] and two["tools"] == [] and "sell bread" in one["instructions"] and "sell bread" not in two["instructions"] and "Claude" not in one["instructions"]
    b.do("mode", mode="off"); await b.until(lambda r: r["is"] == "mode" and r["mode"] == "off")
    await b.talk(); assert "ACCORDION" in await b.ask("still?")                         # memory: session
    a.do("mode", mode="off"); await a.until(lambda r: r["is"] == "mode" and r["mode"] == "off")
    await a.talk(); assert "TANGERINE" not in await a.ask("still?")                     # memory: none
    for f in world.dir.rglob("*"):
        if f.is_file(): assert not any(w in f.read_bytes() for w in (b"TANGERINE", b"ACCORDION", b"QUINCE")), f
    assert not (world.dir / "home-bakery").exists() and not any(r["is"] == "problem" for x in (a, b) for r in x.got)


async def test_the_app_does_what_a_tool_asks(world):
    a = await world.app("map", tools=[{"name": "go", "description": "go somewhere", "parameters": {"type": "object", "properties": {"to": {"type": "string"}}}}]).open()
    await a.talk(); n = a.mark(); a.do("type", text="tool:go")
    t = await a.until(lambda r: r["is"] == "tool", since=n)
    assert (t["name"], t["args"]) == ("go", {"to": "home"})
    a.do("result", id="nonsense", output="x"); a.do("result", id=t["id"], output={"ok": True, "now": "at home"})
    r = await a.until(lambda r: r["is"] == "reply" and r["done"], since=n)
    assert "at home" in r["text"] and (await a.until(lambda r: r["is"] == "used"))["tokens"] == 10
    a.do("tools", tools=[{"name": "stay", "description": "x"}]); await asyncio.sleep(.3)
    assert [t["name"] for t in world.ai.lines[-1]["session"]["tools"]] == ["stay"]
    for bad in ({"do": "dance"}, {"do": "mode", "mode": "loud"}, {"do": "tools", "tools": [{"name": "a b"}]}, {"do": "context"}):
        n = a.mark(); a.p.stdin.write((json.dumps(bad) + "\n").encode()); assert not (await a.until(lambda r: r["is"] == "problem", since=n))["fatal"]
    a.p.stdin.write(b"not json\n"); assert "I know" in await a.ask("alive?")


def speech(text="open the map and show me everything that is still open please", voice="Samantha"):
    f = f"/tmp/rt-engine-{os.getpid()}.wav"
    subprocess.run(["/usr/bin/say", "-v", voice, "-o", f, "--data-format=LEI16@24000", text], check=True)
    d = Path(f).read_bytes()[4096:]; os.unlink(f)
    return d


async def test_dictated_words_come_while_they_are_said(world):
    a = await world.app("notes", keywords=["north pier", "a<b>\nc"], languages=["he", "en"]).open()
    a.do("mode", mode="dictate"); await a.until(lambda r: r["is"] == "mic" and r["open"])
    s = world.ai.lines[0]["session"]
    assert s["type"] == "transcription" and s["audio"]["input"]["transcription"]["keywords"] == ["north pier", "a b  c"] and world.light.read_text() == "on"
    await asyncio.sleep(1.2); assert world.ai.lines[0]["audio"] == 0                                 # silence is not sent
    said = speech(); began = time.monotonic(); n = a.mark()
    with open(world.mic, "ab") as fh: fh.write(said + bytes(96000))
    first = await a.until(lambda r: r["is"] == "user" and r["text"], since=n)
    last = await a.until(lambda r: r["is"] == "user" and r["done"], since=n, secs=12)
    long = len(said) / 48000
    assert first["_t"] - began < 1.5 and not first["done"] and last["_t"] - began > long - .3 and last["text"].startswith("sentence 0")
    assert any(r["is"] == "level" and r["v"] > .1 for r in a.got) and not any(r["is"] in ("reply", "tool") for r in a.got) and "response.create" not in world.ai.lines[0]["kinds"]
    world.light.write_text("off")                                                                    # the user's own switch
    m = await a.until(lambda r: r["is"] == "mic" and not r["open"], since=n); assert m["why"] == "light"
    sent = world.ai.lines[0]["audio"]
    with open(world.mic, "ab") as fh: fh.write(said)
    await asyncio.sleep(1.5); assert world.ai.lines[0]["audio"] == sent
    a.do("mode", mode="off"); await a.until(lambda r: r["is"] == "mode" and r["mode"] == "off")
    assert world.light.read_text() == "off" and not children(a.p.pid)


async def test_who_talks_over_it_gets_through(world):
    a = await world.app("map").open(); await a.talk(); await a.ask("hello"); line = world.ai.lines[0]
    n = a.mark(); a.do("type", text="long story, please"); await a.until(lambda r: r["is"] == "speaking" and r["on"], since=n)
    await asyncio.sleep(1); was = line["audio"]; await asyncio.sleep(1)
    assert line["audio"] == was                                                                      # it talks, and nobody else does: nothing is sent
    said = speech()
    with open(world.mic, "ab") as fh: fh.write(said + bytes(48000))
    await asyncio.sleep(2.5); assert line["audio"] - was > 48000, (line["audio"] - was, [{k: v for k, v in r.items() if k != "_t"} for r in a.got])                  # and now they do


async def test_words_to_know_can_come_before_a_mode(world):
    a = await world.app("notes").open(); a.do("keywords", keywords=["north pier"]); a.do("mode", mode="dictate")
    await a.until(lambda r: r["is"] == "mic" and r["open"]); await asyncio.sleep(.3)
    assert world.ai.lines[0]["session"]["audio"]["input"]["transcription"]["keywords"] == ["north pier"] and not any(r["is"] == "problem" for r in a.got)


def test_the_worker_can_be_looked_at_without_changing_anything():
    subprocess.run([sys.executable, "-c", "from realtalk import config, events, trace; a = events.publish, trace.flow; import realtalk.inside; assert config.KEEPS and a == (events.publish, trace.flow)"], check=True, cwd=ROOT)


async def big_one(world, monkeypatch):
    """The main realtalk, here in this process, with its ear."""
    from realtalk import engine as en, inside
    monkeypatch.setattr(en, "caps_is_on", lambda: world.light.read_text() == "on")

    async def set_caps(on): world.light.write_text("on" if on else "off")
    monkeypatch.setattr(en, "set_caps", set_caps)
    e = en.Engine(silent=True, muted=False); e.send = lambda *a, **k: asyncio.sleep(0, True)
    e.mic = inside.FileMic(str(world.mic)); e.connected = True; e.settings.values["caps_gate"] = True
    monkeypatch.setattr(en.Engine, "gated", property(lambda s: True))
    e.muted = world.light.read_text() != "on"; e.caps_seen = not e.muted; e.mic.switch(not e.muted)
    e._start_loops(); await asyncio.sleep(.4)
    return e


@pytest.mark.parametrize("light", ["on", "off"])
@pytest.mark.parametrize("how", ["leaves", "is killed", "is killed with its keeper"])
async def test_one_ear_at_a_time(world, monkeypatch, light, how):
    from realtalk import health, inside, trace  # noqa: F401
    world.light.write_text(light)
    e = await big_one(world, monkeypatch)
    try:
        assert e.mic.on == (light == "on") and not e.yielded
        a = await world.app("map").open(); began = time.monotonic(); await a.talk()
        while not e.yielded: await asyncio.sleep(.02); assert time.monotonic() - began < 5
        assert e.yielded == "map" and not e.mic.on and world.light.read_text() == "on" and e.mood()[0] == "map has the microphone"
        await e.respond(); assert e.want == {} and not e.asked                                         # it does not talk into it
        e.want = None
        kids = children(a.p.pid); assert len(kids) == 1
        began = time.monotonic()
        if how == "leaves": a.do("mode", mode="off")
        elif how == "is killed": os.kill(kids[0], signal.SIGKILL); a.do("mode", mode="off")
        else: os.kill(a.p.pid, signal.SIGKILL); os.kill(kids[0], signal.SIGKILL)
        while e.yielded: await asyncio.sleep(.02); assert time.monotonic() - began < 4, "never got it back"
        took = time.monotonic() - began
        await asyncio.sleep(.5)
        assert took < 2 and e.mic.on == (light == "on") and world.light.read_text() == light and e.muted == (light == "off"), (took, light, e.muted)          # as it was before
    finally:
        e.closing = True
        for t in list(e.jobs): t.cancel()
        e.ear.leave()


async def test_two_apps_the_newest_has_it_and_the_other_gets_it_back(world):
    a, b = await world.app("one").open(), await world.app("two").open()
    await a.talk(); await a.until(lambda r: r["is"] == "ear" and r["held_by"] == "one")
    n = a.mark(); await b.talk()
    await a.until(lambda r: r["is"] == "ear" and r["held_by"] == "two", since=n); await a.until(lambda r: r["is"] == "mic" and not r["open"] and r["why"] == "ear", since=n)
    n, m = a.mark(), b.mark(); assert "I know" in await a.ask("over here")                           # who types into one means that one
    await b.until(lambda r: r["is"] == "ear" and r["held_by"] == "one", since=m); n, m = a.mark(), b.mark(); assert "I know" in await b.ask("and here")
    await a.until(lambda r: r["is"] == "ear" and r["held_by"] == "two", since=n)
    n = a.mark(); b.p.stdin.close()                                                                  # the app is simply closed
    await a.until(lambda r: r["is"] == "ear" and r["held_by"] == "one", since=n); await a.until(lambda r: r["is"] == "mic" and r["open"], since=n)


async def test_a_new_version_comes_in_by_itself_with_the_conversation(world):
    import shutil
    for v in ("9.1", "9.2"):
        shutil.copytree(ROOT / "realtalk", world.home / "releases" / v / "realtalk", ignore=shutil.ignore_patterns("__pycache__"))
        (world.home / "releases" / v / "changes.jsonl").write_text(json.dumps({"version": v}) + "\n")
    link = world.home / "releases" / "current"; link.symlink_to("9.1")
    a = await world.app("map").open(); assert (await a.talk())["version"] == "9.1"
    await a.ask("remember PLUM"); n = a.mark()
    link.unlink(); link.symlink_to("9.2")
    assert (await a.until(lambda r: r["is"] == "ready", since=n))["version"] == "9.2" and not any(r["is"] == "problem" for r in a.got[n:])
    assert "PLUM" in await a.ask("what do you know?")
    b = await world.app("notes").open(); await b.talk(); await a.until(lambda r: r["is"] == "ear" and r["held_by"] == "notes")
    n, m = a.mark(), b.mark(); link.unlink(); link.symlink_to("9.1")                                 # nothing the user did: whoever has the microphone keeps it
    await a.until(lambda r: r["is"] == "ready", since=n); await b.until(lambda r: r["is"] == "ready", since=m); await asyncio.sleep(1)
    assert [r for r in a.got if r["is"] == "ear"][-1]["held_by"] == [r for r in b.got if r["is"] == "ear"][-1]["held_by"] == "notes" and [r for r in b.got if r["is"] == "mic"][-1]["open"]
    b.do("mode", mode="off"); await b.until(lambda r: r["is"] == "mode" and r["mode"] == "off")
    n = a.mark(); os.kill(children(a.p.pid)[0], signal.SIGKILL)                                      # and if it goes down it comes back
    await a.until(lambda r: r["is"] == "ready", since=n); assert any(r["is"] == "problem" for r in a.got[n:]) and "PLUM" in await a.ask("and now?")


def test_the_dead_lose_the_ear_and_who_came_last_has_it(tmp_path, monkeypatch):
    monkeypatch.setenv("REALTALK_SHARED", str(tmp_path / "ear"))
    main, app = Ear("realtalk", main=True), Ear("app")
    main.take(); time.sleep(.01); app.take()
    assert main.look()[0]["name"] == "app"
    p = subprocess.Popen([sys.executable, "-c", "from realtalk.ear import Ear; import time; e=Ear('third'); e.take(light=False); print('x', flush=True); time.sleep(60)"], stdout=-1, cwd=ROOT)
    p.stdout.readline(); assert main.look()[0]["name"] == "third"
    p.kill(); p.wait()
    who, dead = main.look(); assert who["name"] == "app" and dead == [{**dead[0], "name": "third", "light": False}] and main.look()[1] == []
    app.leave(); assert main.look()[0]["mine"]
    began = time.monotonic(); [main.look() for _ in range(200)]; assert (time.monotonic() - began) / 200 < .002
    main.leave(); assert main.look()[0] is None


async def test_opening_the_main_one_gives_it_the_microphone(world, monkeypatch):
    """An app had been left on, its light off. The user opens realtalk to talk to it, and it must not wait for that app."""
    a = await world.app("map").open(); await a.talk(); await a.until(lambda r: r["is"] == "mic" and r["open"])
    world.light.write_text("off"); await a.until(lambda r: r["is"] == "mic" and not r["open"] and r["why"] == "light")
    e = await big_one(world, monkeypatch); n = a.mark()
    try:
        await asyncio.sleep(.5); assert not e.yielded and e.ear.look()[0]["mine"]
        world.light.write_text("on"); await asyncio.sleep(.8)                                            # the light means the one they opened last, and only that one
        assert e.mic.on and not e.muted and not any(r["is"] == "mic" and r["open"] for r in a.got[n:]) and [r for r in a.got if r["is"] == "ear"][-1]["held_by"] == "realtalk"
        n = a.mark(); a.do("mode", mode="talk")                                                           # the app's button, pressed again
        await a.until(lambda r: r["is"] == "mic" and r["open"], since=n); await asyncio.sleep(.4); assert e.yielded == "map" and not e.mic.on
        n = a.mark(); await e.set_muted(True, "key"); await e.set_muted(False, "key"); await asyncio.sleep(.5)      # and Tab in realtalk
        assert not e.yielded and e.mic.on and [r for r in a.got[n:] if r["is"] == "mic"][-1]["open"] is False
    finally:
        e.closing = True
        for t in list(e.jobs): t.cancel()
        e.ear.leave()


def test_a_wrong_profile_is_said_at_once(tmp_path):
    f = tmp_path / "p.json"
    for p in ("{", "[]", "{}", '{"name":"x","memory":"for ever"}', '{"name":"x","tools":[{"name":"a"},{"name":"a"}]}', '{"name":"x","builtin":["script"]}'):
        f.write_text(p)
        got = subprocess.run([sys.executable, "-c", "from realtalk.cli import main; main()", "engine", "--profile", str(f)], capture_output=True, text=True, cwd=ROOT, stdin=subprocess.DEVNULL)
        assert got.returncode == 1 and json.loads(got.stdout)["fatal"], p


async def test_a_fault_in_an_app_reaches_the_lab_without_a_word_of_it(world, monkeypatch):
    from realtalk import health
    a = await world.app("map").open(); await a.talk(); await a.ask("the secret is TANGERINE")
    a.do("context", text=5); await asyncio.sleep(.2)                                                 # not text at all; it goes on
    os.kill(children(a.p.pid)[0], signal.SIGKILL); await a.until(lambda r: r["is"] == "problem" and "went down" in r["text"]); assert "I know" in await a.ask("still there?")
    said = (world.home / "errors.jsonl").read_text(); assert "inside map" in said and "TANGERINE" not in said
    monkeypatch.setattr(health, "path", lambda n: world.home / n); monkeypatch.setattr(health, "rows", lambda n, last=0: [json.loads(x) for x in (world.home / n).read_text().splitlines()]); monkeypatch.setattr(health, "seen", {})
    monkeypatch.setattr(health, "write_private", lambda p, t: p.write_text(t))
    got = []

    async def send(name, text): got.append((name, text))
    assert await health.deliver_once(send, "lab") and got and got[0][0] == "lab" and "inside map" in got[0][1] and "code -9" in got[0][1]
    n = len(got); health.seen.clear(); await health.deliver_once(send, "lab"); assert len(got) == n         # once


@pytest.mark.parametrize("open_", [True, False])
async def test_it_is_sent_on_also_while_the_main_one_is_closed(tmp_path, monkeypatch, open_):
    """It was written down and never sent: with the main realtalk closed, nobody knew that the lab was there."""
    from realtalk import cli, desk, events, health
    from realtalk.desk import Agent
    for n in ("errors.jsonl", "errors-sent.json"): config.path(n).unlink(missing_ok=True)
    monkeypatch.setattr(health, "seen", {}); got = []
    events.save("lab", agent="claude:x", mode="push", kinds=["user"], cursor=0)

    async def refresh(self, *a): return {"claude:x": Agent("claude", "x", name="lab", live=open_)}

    async def message(self, a, text, what="message"): got.append((a.id, text))
    monkeypatch.setattr(desk.Desk, "refresh", refresh); monkeypatch.setattr(desk.Desk, "message", message)
    now = int(time.time() * 1000)
    config.append("errors.jsonl", {"id": "ab", "count": 1, "first": now, "last": now, "what": "KeyError", "where": "x, in the engine inside map", "at": "a.py:1 x", "app": "map", "healed": "", "trace": "", "t": now})
    try:
        assert await cli.send_errors() == (0 if open_ else 1) and len(got) == open_
        health.seen.clear(); await cli.send_errors(); assert len(got) == open_                       # once
        if not open_:
            open_ = True; health.seen.clear(); assert await cli.send_errors() == 0 and len(got) == 1    # nothing was lost
        assert "inside map" in got[0][1]
    finally:
        for f in config.path("listeners").glob("lab*"): f.unlink()
        config.path("errors.jsonl").unlink(missing_ok=True)


async def test_who_types_the_moment_another_app_took_the_microphone_is_answered(world):
    a, b = await world.app("one").open(), await world.app("two").open(); await a.talk(); await a.ask("hello")
    await b.talk()
    for i in range(5):                                   # each takes it from the other, faster than either looks
        assert f"then {i}" in await a.ask(f"then {i}") and f"first {i}" in await b.ask(f"first {i}")


@pytest.mark.parametrize("how", ["a new version", "a fall"])
@pytest.mark.parametrize("closed", [True, False])
async def test_only_a_click_of_the_user_opens_the_microphone(world, how, closed):
    """It happened: a new version came in while the microphone was closed, and the worker turned the light on and listened to an empty room."""
    import shutil
    for v in ("9.1", "9.2"):
        shutil.copytree(ROOT / "realtalk", world.home / "releases" / v / "realtalk", ignore=shutil.ignore_patterns("__pycache__"))
        (world.home / "releases" / v / "changes.jsonl").write_text(json.dumps({"version": v}) + "\n")
    link = world.home / "releases" / "current"; link.symlink_to("9.1")
    a = await world.app("map").open(); await a.talk(); await a.until(lambda r: r["is"] == "mic" and r["open"])
    if closed:
        n = a.mark(); world.light.write_text("off"); await a.until(lambda r: r["is"] == "mic" and not r["open"], since=n)
    seen, stop = [], asyncio.Event()

    async def watch():
        while not stop.is_set(): seen.append(world.light.read_text()); await asyncio.sleep(.01)
    w = asyncio.create_task(watch()); n = a.mark()
    if how == "a fall": os.kill(children(a.p.pid)[0], signal.SIGKILL)
    else: link.unlink(); link.symlink_to("9.2")
    await a.until(lambda r: r["is"] == "ready", since=n); await asyncio.sleep(1.5); stop.set(); await w
    mics = [r["open"] for r in a.got[n:] if r["is"] == "mic"]
    if closed: assert set(seen) == {"off"} and True not in mics and world.ai.lines[-1]["audio"] == 0
    else: assert set(seen) - {""} == {"on"} and mics[-1:] == [True] and world.ai.lines[-1]["audio"] > 0            # it was open, and goes on, without the light going out
    assert not any(r["is"] == "_state" for r in a.got)
    n = a.mark(); a.do("mode", mode="off"); await a.until(lambda r: r["is"] == "mode" and r["mode"] == "off", since=n); assert world.light.read_text() == "off"        # as it was before all of it
    n = a.mark(); await a.talk(); await a.until(lambda r: r["is"] == "mic" and r["open"], since=n); assert world.light.read_text() == "on"                                # and a click does open it


async def test_an_older_keeper_cannot_open_it_either(world):
    """A keeper that was started long ago does not say whether it was a click. Then it was not."""
    env = {**world.env, "REALTALK_MAIN": str(world.home), "REALTALK_SHARED": str(world.home / "ear"), "REALTALK_HOME": str(world.dir / "h"), "PYTHONPATH": str(ROOT)}
    p = await asyncio.create_subprocess_exec(sys.executable, "-m", "realtalk.inside", stdin=-1, stdout=-1, env=env, cwd=str(ROOT))
    p.stdin.write((json.dumps({"profile": {"name": "old"}, "mode": "talk", "turns": [], "known": [], "version": "1"}) + "\n").encode()); await asyncio.sleep(2)
    assert world.light.read_text() == "off" and world.ai.lines[-1]["audio"] == 0
    p.stdin.close(); await asyncio.wait_for(p.wait(), 5)


async def test_a_dictated_sentence_ends_when_the_microphone_is_closed_in_it(world):
    """The light went out in the middle of a sentence: it never ended, its words did not come, and a new version waited for ever for a quiet moment."""
    import shutil
    for v in ("9.1", "9.2"):
        shutil.copytree(ROOT / "realtalk", world.home / "releases" / v / "realtalk", ignore=shutil.ignore_patterns("__pycache__"))
        (world.home / "releases" / v / "changes.jsonl").write_text(json.dumps({"version": v}) + "\n")
    link = world.home / "releases" / "current"; link.symlink_to("9.1")
    a = await world.app("notes").open(); a.do("mode", mode="dictate"); await a.until(lambda r: r["is"] == "mic" and r["open"]); n = a.mark()
    with open(world.mic, "ab") as fh: fh.write(speech() + bytes(480000))
    await a.until(lambda r: r["is"] == "user" and r["text"], since=n); world.light.write_text("off")
    assert (await a.until(lambda r: r["is"] == "user" and r["done"], since=n, secs=3))["text"].startswith("sentence 0")
    n = a.mark(); link.unlink(); link.symlink_to("9.2")
    assert (await a.until(lambda r: r["is"] == "ready", since=n))["version"] == "9.2" and world.light.read_text() == "off"
