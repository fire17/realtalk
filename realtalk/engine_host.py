"""`realtalk engine --profile FILE`: realtalk inside another app. JSON lines in, JSON lines out (docs/ENGINE.md).

This is only the keeper. It loads next to nothing, waits without using the processor, and starts a worker (inside.py) for as long as a mode is on.
So ten apps that could talk cost about as much as one browser tab, and a mode always starts with the realtalk that is installed at that moment. When a new
version arrives while a mode is on, the worker leaves at the next quiet moment and the next one goes on with the same conversation.

What was said is kept here, in memory, for exactly that, and only as long as the profile allows. It is never written anywhere.
"""
from __future__ import annotations

import json
import os
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODES = ("off", "dictate", "talk")
V = 1


def main_home() -> str:
    """Of the realtalk of this Mac, also when we are the worker, whose own home is another one."""
    return os.environ.get("REALTALK_MAIN") or os.environ.get("REALTALK_HOME") or os.path.expanduser("~/.realtalk")


def installed() -> Path:
    """The realtalk that was last shipped, whole and tested (ship.py), or the folder it is built in."""
    now = Path(main_home()) / "releases" / "current"
    return now.resolve() if (now / "realtalk" / "inside.py").exists() else ROOT


def version(root: Path) -> str:
    try:
        return json.loads((root / "changes.jsonl").read_text(encoding="utf-8").strip().splitlines()[-1])["version"]
    except (OSError, ValueError, KeyError, IndexError):
        return "?"


def tell_lab(app: str, what: str, where: str, at: str, trace: str = "", healed: str = "") -> None:
    """A fault of ours, into the same list as every other one (health.py), and on to whoever repairs it, also while the main realtalk is closed. Never with what was said."""
    import hashlib
    sign = hashlib.sha1(f"{app}|{what}|{at.split(':')[0]}|{at.split(' ')[-1]}|{where}".encode()).hexdigest()[:8]
    now = int(time.time() * 1000)
    row = {"id": sign, "count": 1, "first": now, "last": now, "what": what[:200], "where": f"{where}, in the engine inside {app[:60]}", "at": at, "app": app[:60],
           "about": "what was said is left out, because it belongs to that app", "healed": healed, "trace": trace[-5000:], "t": now}
    try:
        os.makedirs(main_home(), mode=0o700, exist_ok=True)
        fd = os.open(os.path.join(main_home(), "errors.jsonl"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        os.write(fd, (json.dumps(row, ensure_ascii=False) + "\n").encode())
        os.close(fd)
        env = {k: v for k, v in os.environ.items() if not k.startswith("REALTALK_")} | {"REALTALK_HOME": main_home(), "PYTHONPATH": str(ROOT)}
        subprocess.Popen([sys.executable, "-m", "realtalk.cli", "errors", "send"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, cwd=str(ROOT), start_new_session=True)
    except OSError:
        pass


def check(p: dict) -> dict:
    """The profile, or a ValueError that says what is wrong with it."""
    if not isinstance(p, dict) or not str(p.get("name") or "").strip():
        raise ValueError("a profile is an object with at least a name")
    if p.get("v", V) != V:
        raise ValueError(f"this realtalk speaks version {V} of the profile")
    if p.get("memory", "none") not in ("none", "session"):
        raise ValueError("memory is none or session")
    for t in p.get("tools") or []:
        if not isinstance(t, dict) or not str(t.get("name") or "").replace("_", "").replace("-", "").isalnum() or not isinstance(t.get("parameters", {}), dict):
            raise ValueError(f"a tool needs a name of letters, digits and _, and its parameters: {str(t)[:80]}")
    if len({t["name"] for t in p.get("tools") or []}) != len(p.get("tools") or []):
        raise ValueError("two tools have the same name")
    if p.get("builtin"):
        raise ValueError("no built-in tool can be used from inside an app yet")
    return p


class Keeper:
    def __init__(self, profile: dict, out=None):
        self.p, self.out = check(profile), out or sys.stdout.buffer
        self.worker: subprocess.Popen | None = None
        self.mode, self.root, self.version = "off", installed(), ""
        self.turns: list[dict] = []                         # what was said, for the next worker
        self.known: list[str] = []                          # what the app told it to know
        self.buffer, self.from_worker, self.began, self.falls = b"", b"", 0.0, 0
        self.leaving, self.asked = False, 0.0                # when the user last asked for this app
        self.state: dict = {}                               # how the worker left the light and the microphone, for the next one

    # ── to the app ───────────────────────────────────────────────────────────

    def say(self, **row) -> None:
        self.out.write((json.dumps(row, ensure_ascii=False) + "\n").encode())
        self.out.flush()

    def ready(self) -> None:
        self.version = version(self.root)
        self.say(**{"is": "ready"}, v=V, version=self.version, name=self.p["name"], mode=self.mode)

    # ── the worker ───────────────────────────────────────────────────────────

    def start(self, click: bool = False) -> None:
        """`click`: the user asked for the mode now. Only that may turn the light on and open the microphone; a new version, or a fall, may not."""
        self.root = installed()
        home = Path(os.path.expanduser(self.p.get("home") or os.path.join(main_home(), "engines", "".join(c if c.isalnum() else "-" for c in self.p["name"].lower()))))
        env = {k: v for k, v in os.environ.items() if not k.startswith("REALTALK_")} | {
            "REALTALK_HOME": str(home), "REALTALK_MAIN": main_home(), "REALTALK_SHARED": os.environ.get("REALTALK_SHARED") or os.path.join(main_home(), "ear"), "PYTHONPATH": str(self.root), "PYTHONUNBUFFERED": "1",
            **({"REALTALK_PRETEND": os.environ["REALTALK_PRETEND"]} if os.environ.get("REALTALK_PRETEND") else {})}
        self.worker = subprocess.Popen([sys.executable, "-m", "realtalk.inside"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env, cwd=str(self.root), start_new_session=True)
        self.from_worker, self.began, self.leaving = b"", time.monotonic(), False
        self.to_worker({"profile": self.p, "mode": self.mode, "turns": self.turns, "known": self.known, "version": version(self.root), "asked": self.asked, "click": click, "state": self.state})

    def to_worker(self, row: dict) -> None:
        if self.worker is not None and self.worker.poll() is None:
            try:
                self.worker.stdin.write((json.dumps(row, ensure_ascii=False) + "\n").encode())
                self.worker.stdin.flush()
            except (BrokenPipeError, OSError):
                pass

    def end(self) -> None:
        """Let go of the microphone, put the light back, and leave. If it does not, it is made to."""
        w, self.worker = self.worker, None
        if w is None:
            return
        try:
            w.stdin.close()
            w.wait(2.5)
        except (OSError, subprocess.TimeoutExpired):
            w.kill()
            w.wait()
        w.stdout.close()

    def set_mode(self, mode: str, why: str = "asked") -> None:
        if mode not in MODES:
            raise ValueError(f"a mode is one of {', '.join(MODES)}")
        if mode == self.mode:
            self.asked = time.time()
            self.to_worker({"do": "here"})                  # asked for again: the microphone comes back here, if something else has it now
            self.say(**{"is": "mode"}, mode=mode, why="already")
            return
        self.end()
        self.mode, self.falls, self.asked = mode, 0, time.time()
        if self.p.get("memory", "none") == "none":
            self.turns = []
        if mode != "off":
            self.state = {}
            self.start(click=True)
        else:
            self.say(**{"is": "ear"}, held_by="")
        self.say(**{"is": "mode"}, mode=mode, why=why)

    def heard(self, line: bytes) -> None:
        """One line of the worker's. Most of it goes to the app as it is."""
        try:
            row = json.loads(line)
        except ValueError:
            return
        if row.get("is") == "_state":                       # between us, not for the app
            self.state.update({k: v for k, v in row.items() if k != "is"})
            return
        if row.get("is") in ("user", "reply") and row.get("done") and row.get("text") and self.mode == "talk":
            self.turns = [*self.turns[-39:], {"who": row["is"], "text": row["text"][:2000]}]
        self.out.write(line + b"\n")
        self.out.flush()

    def gone(self) -> None:
        """The worker is no longer there. Asked to, or not."""
        code, asked = self.worker.wait(), self.leaving
        self.worker.stdout.close()
        self.worker = None
        if self.mode == "off":
            return
        if not asked:
            self.falls = 1 if time.monotonic() - self.began > 60 else self.falls + 1
            if code != 3:                                   # 3: it has said why itself
                tell_lab(self.p["name"], f"the worker ended with code {code}", self.mode, "inside.py:0 main", healed="it is started again" if self.falls <= 3 else "it is off")
            if self.falls > 3:
                self.mode = "off"
                self.say(**{"is": "problem"}, text=f"realtalk could not stay up (code {code}); it is off now", fatal=False)
                self.say(**{"is": "mode"}, mode="off", why="it kept failing")
                return
            self.say(**{"is": "problem"}, text="realtalk went down and is starting again", fatal=False)
        self.start()

    # ── from the app ─────────────────────────────────────────────────────────

    def told(self, line: bytes) -> None:
        try:
            m = json.loads(line)
            do = m.get("do") if isinstance(m, dict) else None
            if do == "mode":
                self.set_mode(str(m.get("mode")))
            elif do == "tools":
                check({**self.p, "tools": m.get("tools") or []})
                self.p["tools"] = m.get("tools") or []
                self.to_worker(m)
            elif do == "context":
                if not str(m.get("text") or "").strip():
                    raise ValueError("there is no text")
                self.known = [*self.known[-29:], str(m["text"])[:4000]]
                self.to_worker(m)
            elif do == "forget":
                self.turns, self.known = [], []
                self.to_worker(m)
            elif do == "keywords":
                self.p["keywords"] = m.get("keywords") or []           # also before a mode: it is known when one begins
                self.to_worker(m)
            elif do in ("event", "type", "stop", "result"):
                if self.worker is None:
                    raise ValueError(f"{do} needs a mode; it is off")
                if do == "type":
                    self.asked = time.time()
                self.to_worker(m)
            else:
                raise ValueError(f"there is no {do!r}")
        except ValueError as why:
            self.say(**{"is": "problem"}, text=str(why)[:300], fatal=False)

    def run(self, inp: int = 0) -> None:
        """Until the app closes our stdin. While nothing is on it sleeps in `select`, and uses no processor at all."""
        self.ready()
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        looked = time.monotonic()
        try:
            while True:
                on = self.worker is not None
                got, _, _ = select.select([inp, *([self.worker.stdout] if on else [])], [], [], 2.0 if on else None)
                if on and self.worker.stdout in got:
                    data = os.read(self.worker.stdout.fileno(), 65536)
                    if not data:
                        self.gone()
                        continue
                    *lines, self.from_worker = (self.from_worker + data).split(b"\n")
                    for line in lines:
                        self.heard(line)
                if inp in got:
                    data = os.read(inp, 65536)
                    if not data:
                        return
                    *lines, self.buffer = (self.buffer + data).split(b"\n")
                    for line in lines:
                        if line.strip():
                            self.told(line)
                if on and not self.leaving and time.monotonic() - looked > 2:
                    looked = time.monotonic()
                    now = installed()
                    if version(now) != version(self.root) or now != self.root and now != ROOT:
                        self.leaving = True
                        self.to_worker({"do": "leave when quiet"})
        finally:
            self.end()


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "--profile":
        print("realtalk engine --profile FILE", file=sys.stderr)
        return 2
    try:
        with open(os.path.expanduser(argv[1]), encoding="utf-8") as fh:
            keeper = Keeper(json.load(fh))
    except (OSError, ValueError) as why:
        print(json.dumps({"is": "problem", "text": str(why)[:300], "fatal": True}, ensure_ascii=False), flush=True)
        return 1
    keeper.run()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
