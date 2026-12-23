"""Closing it by accident, and what may leave this Mac."""
import subprocess

import pytest

from realtalk import config, ship


async def test_copying_nothing_does_not_close_it():
    from realtalk import engine as en
    from realtalk.engine import Engine
    from realtalk.tui import RealTalk
    import asyncio

    async def forever(self): self.connected = True; await asyncio.sleep(99)
    en.Engine._connection, was = forever, en.Engine._connection
    try:
        app = RealTalk(Engine(silent=True, mic=False))
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press("ctrl+c")
            await pilot.pause(.1)
            assert app.is_running and not app.screen.closing
            await pilot.press("ctrl+c")
            await pilot.pause(.8)
            assert app.screen.closing and app.how == "Ctrl+C twice"
    finally:
        en.Engine._connection = was


@pytest.fixture
def project(tmp_path, monkeypatch):
    run = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)
    run("init", "-q")
    monkeypatch.setattr(ship, "ROOT", tmp_path)
    config.path("private-words.txt").write_text("# names\nBlumenkohl\n")
    yield tmp_path
    config.path("private-words.txt").unlink()


def test_nothing_private_gets_out(project):
    (project / "ok.py").write_text("print('hello')  # you@example.com, /Users/you/x\n")
    assert ship.found() == []
    (project / "bad.py").write_text("a\nkey = 'sk-" + "a1" * 12 + "'\n# ask blumenkohl\n# /Users/" + "somebody/x, somebody@" + "mail.com\n")
    (project / "x.bin").write_bytes(b"\xff\xfe\x00")
    got = ship.found()
    assert {g.split(": ")[1] for g in got} == {"a key", "a private word", "a home folder", "an e-mail address", "a file that is not text"} and "bad.py:2: a key" in got
    (project / ".gitignore").write_text("bad.py\nx.bin\n")
    assert ship.found() == []


def test_what_the_user_said_does_not_go_out_as_a_test(project, monkeypatch):
    monkeypatch.setattr(config, "rows", lambda name, last=0: [{"t": 1, "who": "user", "text": "תביא לי שלוש כוסות מים קרים"}, {"t": 1, "who": "noise", "text": "רעש שאף אחד לא אמר כאן"}])
    (project / "a.py").write_text('say("אז תביא לי שלוש כוסות בבקשה")\nsay("רעש שאף אחד לא אמר כאן")\nsay("שלוש כוסות", "מים קרים")\n')
    assert ship.found() == ["a.py:1: something the user said"]


def test_a_version_with_something_private_is_not_shipped(project, capsys):
    (project / "bad.py").write_text("Blumenkohl")
    assert ship.ship(["something new"]) == 1 and "Not shipped" in capsys.readouterr().err
    assert ship.ship([]) == 1


def test_this_project_has_nothing_private(monkeypatch):
    monkeypatch.setattr(config, "rows", lambda name, last=0: [])          # other tests said things here; what the user said is compared when it ships
    assert ship.found() == []


def test_every_version_is_kept_whole_for_the_apps(project):
    """Apps run the last shipped version (engine_host.installed), never the files that are being worked on."""
    from realtalk import engine_host
    git = lambda *a: subprocess.run(["git", "-C", str(project), "-c", "user.name=x", "-c", "user.email=x@example.com", *a], check=True, capture_output=True)
    (project / "realtalk").mkdir(); (project / "native" / "bin").mkdir(parents=True); (project / "native" / "bin" / "helper").write_text("x"); (project / ".gitignore").write_text("native/bin/\n")
    for v in range(1, 7):
        (project / "realtalk" / "inside.py").write_text(f"v = {v}"); (project / "changes.jsonl").write_text('{"version": "0.%d"}\n' % v)
        git("add", "-A"); git("commit", "-qm", "x"); git("tag", f"v0.{v}"); ship.keep(f"0.{v}")
    (project / "realtalk" / "inside.py").write_text("half a sen")
    now = engine_host.installed()
    assert now.name == "0.6" and (now / "realtalk" / "inside.py").read_text() == "v = 6" and (now / "native" / "bin" / "helper").exists() and engine_host.version(now) == "0.6"
    assert sorted(d.name for d in (config.HOME / "releases").iterdir()) == ["0.3", "0.4", "0.5", "0.6", "current"]
