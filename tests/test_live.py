"""New code into a running realtalk, on a copy of it. The screen, the conversation and what it knows must come through."""
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap

import pytest

from realtalk import config

STORY = textwrap.dedent('''
    import asyncio, os, sys
    from pathlib import Path
    HOME = Path(sys.argv[1]); sys.path.insert(0, str(HOME))
    import realtalk.engine as engine_mod, realtalk.quick as quick, realtalk.live as live, realtalk.trace as trace
    assert Path(engine_mod.__file__).parent.parent == HOME
    from realtalk.tui import RealTalk, Line, Main
    from realtalk.engine import Engine

    def change(name, a, b):
        p = HOME / "realtalk" / name; s = p.read_text(); assert a in s, a; p.write_text(s.replace(a, b, 1))

    async def main():
        e = Engine(silent=True, mic=False); sent = []
        async def forever(self): self.connected = True; await asyncio.sleep(999)
        engine_mod.Engine._connection = forever
        async def send(kind, **body): sent.append((kind, body)); return True
        e.send = send
        app = RealTalk(e)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(.3)
            main_screen = app.screen
            e.emit("user", id="u1", text="my first words", done=True); e.emit("reply", id="r1", text="and the answer", done=True, cut=False)
            e.emit("tool", id="c1", name="WhatsApp click Dana", text="clicked Dana, and much more to read", state="ok", tool="computer", args={"target": "Dana"}, secs=.4)
            e.emit("news", text="The echo is fixed.", who="lab")
            trace.flow("you:you", "realtalk", "said", "keep me")
            await pilot.pause(.1)
            bodies = lambda: [l.body for l in main_screen.query(Line)]
            # ── what happens under the hood: one line, everything, nothing
            assert any(b.endswith("WhatsApp click Dana  0.4s") for b in bodies()), bodies()
            await pilot.press("u"); await pilot.pause(.1)
            assert e.settings.hood == "full" and any("much more to read" in b and '"target": "Dana"' in b for b in bodies())
            trace.flow("tool:x", "mac:press", "press", "a button"); await pilot.pause(.2)
            assert any("x → press" in b for b in bodies()), bodies()[-3:]
            await pilot.press("u"); await pilot.press("u"); await pilot.pause(.1)
            assert e.settings.hood == "short" and any(l.has_class("news") for l in main_screen.query(Line))
            assert not any(l.display for l in main_screen.query(".flow"))
            # ── nothing new
            assert "already" in (await e.command({"cmd": "update"}))["text"]
            # ── a mistake in a file: nothing is touched
            old = type(e)
            change("ways.py", "import json", "import json\\n)(")
            try: await e.update(); raise SystemExit("took a broken file")
            except SyntaxError: pass
            assert type(e) is old
            change("ways.py", "import json\\n)(", "import json")
            # ── something that only fails when it is tried: all goes back
            change("engine.py", "    def persona(self) -> str:", "    def persona(self) -> str:\\n        raise RuntimeError('oh no')")
            before = quick.ACTIONS
            try: await e.update(); raise SystemExit("kept something that does not work")
            except RuntimeError as why: assert "oh no" in str(why)
            assert type(e) is old and e.persona() and quick.ACTIONS is before and type(main_screen) is Main
            await pilot.pause(.3)
            change("engine.py", "\\n        raise RuntimeError('oh no')", "")
            # ── a field that cannot be made for somebody who is already alive: all goes back, with its name
            change("tools.py", "        self.front: asyncio.Future | None = None\\n", "        self.front: asyncio.Future | None = None\\n        self.later = settings_of_nobody\\n")
            old = type(e)
            try: await e.update(); raise SystemExit("left somebody without what the new code needs")
            except Exception as why: assert "Tools.later" in str(why), why
            assert type(e) is old and not e.loops["the clock"].done()
            change("tools.py", "        self.later = settings_of_nobody\\n", "")
            # ── those who were alive before get the new fields too. This was missing: it broke background work and "stop" in the running window
            del e.tools.front, e.tools.jobs                      # as in one from before there were any
            change("tools.py", "        self.front: asyncio.Future | None = None\\n", "        self.front: asyncio.Future | None = None\\n        self.born, self.names = 1798, [self.host.session_id]\\n        self.call_me = lambda: self.host.mood()\\n")
            # ── a real update: a new tool, a new word on the screen, a new setting, new colours
            change("quick.py", '"heart": (', '"wave": ("Wave at the user", ""),\\n    "heart": (')
            change("quick.py", "    async def do_heart(", "    async def do_wave(self, a):\\n        return 'waved'\\n\\n    async def do_heart(")
            change("engine.py", 'return "connecting", "off"', 'return "getting ready", "off"')
            change("config.py", '    "learn": True,', '    "brand_new": 7,\\n    "learn": True,')
            change("tui.py", 'INK, PANEL, TEXT, DIM = "#101216", "#1a1d23"', 'INK, PANEL, TEXT, DIM = "#101216", "#203040"')
            change("tui.py", 'Button("Quick", "^K"', 'Button("Fast tools", "^K"'); change("tui.py", "LAYOUT = 2 ", "LAYOUT = 3 ")
            n, flows, loops = len(bodies()), len(trace.flows), dict(e.loops)
            out = await e.command({"cmd": "update", "text": "It can wave now.", "from": "lab"})
            assert out["ok"] and "quick.py" in out["text"], out
            await pilot.pause(.6)
            assert (await e.command({"cmd": "quick", "action": "wave", "args": []}))["text"] == "waved"
            e.connected = False; assert e.mood()[0] == "getting ready"; e.connected = True
            assert e.tools.front is None and e.tools.born == 1798 and e.tools.names == [e.session_id] and isinstance(e.tools.call_me(), tuple)
            assert "nothing has been started" in (await e.command({"cmd": "tool", "name": "jobs", "args": {"action": "list"}}))["text"]
            await e.stop(); await e.reconnect()
            assert (await e.tools.run("script", {"code": "1 + 1", "background": True}))["ok"]
            assert e.settings.brand_new == 7 and type(e) is not old and type(e) is sys.modules["realtalk.engine"].Engine
            assert len(trace.flows) >= flows and any(f["text"] == "keep me" for f in trace.flows)
            assert app.screen is main_screen and len(bodies()) >= n and "my first words" in bodies() and any("It can wave" in b for b in bodies())
            assert all(t.done() for t in loops.values()) and not any(t.done() for t in e.loops.values()), {k: t for k, t in e.loops.items() if t.done()}
            assert main_screen.query_one("#composer").styles.background.hex.lower() == "#203040", main_screen.query_one("#composer").styles.background
            assert main_screen.query_one("#b-quick").label == "Fast tools" and len(main_screen.query(".button")) == 11
            assert any(k == "session.update" for k, _ in sent) and any("wave" in str(b) for k, b in sent if k == "session.update")
            assert "already" in await e.update()
            # ── it is told: a banner with the version, the model knows, and by voice unless that is off
            assert main_screen.query_one("#banner").display and "UPDATED TO 1." in str(main_screen.query_one("#banner").render()) and "It can wave now" in str(main_screen.query_one("#banner").render())
            assert "It can wave now" in e.persona() and any(k == "response.create" for k, _ in sent) and any("Tell them now" in str(b) for _, b in sent)
            await pilot.press("u"); await pilot.pause(.2); assert e.settings.hood == "full"
            # ── and a second one on top of it
            change("engine.py", 'return "getting ready", "off"', 'return "one moment", "off"')
            sent.clear(); e.asked = False; e.settings.set("say_news", False)
            await e.update("Quietly."); assert not any(k == "response.create" for k, _ in sent) and any("say nothing" in str(b) for _, b in sent)
            e.connected = False; assert e.mood()[0] == "one moment"
        print("CAME THROUGH", flush=True); os._exit(0)
    asyncio.run(main())
''')


def test_it_takes_in_new_code_while_running(tmp_path):
    root = tmp_path / "copy"
    shutil.copytree(config.ROOT / "realtalk", root / "realtalk", ignore=shutil.ignore_patterns("__pycache__"))
    (root / "native").symlink_to(config.ROOT / "native")
    (tmp_path / "story.py").write_text(STORY)
    got = subprocess.run([sys.executable, str(tmp_path / "story.py"), str(root)], capture_output=True, text=True, timeout=60, cwd=str(tmp_path), env={**os.environ, "REALTALK_HOME": tempfile.mkdtemp(prefix="rt-"), "PYTHONDONTWRITEBYTECODE": "1"})
    assert "CAME THROUGH" in got.stdout, (got.stdout + got.stderr)[-3000:]


@pytest.mark.parametrize("text,saying,more,ignored", [
    ("Come, לא עשיתי שום דבר.", "אני כאן. לא עשיתי שום דבר, ואני מחכה", True, True), ("אני כאן מחד.", "כן. אני כאן ומחכה בשקט", True, True), ("עקותו, אני לא מת", "הכול טוב. אני לא מתקן שום דבר", True, True),
    ("Hi.", "כן, אני מבין למה זה קורה", True, True), ("Nice.", "The sky is blue because", True, True), ("כן", "המעבדה כבר שמעה את זה", True, True),
    ("רגע", "המעבדה כבר שמעה את זה", True, False), ("Stop.", "The sky is blue because", True, False), ("תעצור שנייה", "המעבדה כבר שמעה", True, False), ("no, the other one", "I opened the other one", True, False),
    ("כן", "אתה רוצה שאמחק את זה?", False, False), ("the big one", "Do you want the small one or the big one?", False, False),
    ("תפתח לי את הווטסאפ ותחפש את דניאל", "המעבדה כבר שמעה את זה כשאמרת", True, False), ("what about the weather tomorrow", "The sky is blue because the air scatters light", True, False)])
def test_what_stops_it_while_it_talks(text, saying, more, ignored):
    from realtalk.hearing import over_us
    assert bool(over_us(text, saying, more)) == ignored
