"""`realtalk ship "what is new" [--stable]`: the one way a version gets out, always the same, so that every version can be looked at.

Every version is one commit with a tag (v1.14), pushed at once. A stable one is also a release. Nothing leaves that does not pass the tests, or
that has a secret, a private address or somebody's private words in it. Only then does it go into the realtalk that is open now.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys

from . import changes, config, control

ROOT = config.ROOT
SECRETS = {"a key": r"\bsk-[A-Za-z0-9_-]{16,}|\bAKIA[0-9A-Z]{16}|\bAIza[0-9A-Za-z_-]{30,}|\bgh[pousr]_[A-Za-z0-9]{20,}", "a login": r"\beyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}", "a private key": r"BEGIN [A-Z ]{0,20}PRIVATE KEY",
           "an e-mail address": r"[\w.+-]+@(?!example\.)[\w-]+\.[a-z]{2,}\b", "a home folder": r"/Users/(?!x\b|you\b|name\b)[a-z][\w-]+", "a phone number": r"(?<![\d\w])(?:\+972|05\d)[- ]\d{3}[- ]?\d{4}"}


def git(*a, check=True) -> str:
    p = subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True)
    if check and p.returncode:
        raise RuntimeError(f"git {a[0]}: {(p.stderr or p.stdout).strip()[-300:]}")
    return p.stdout.strip()


def private_words() -> list[str]:
    """Names and words that must never get out: one per line in ~/.realtalk/private-words.txt, which is itself never in the repository."""
    try:
        return [w.strip() for w in config.path("private-words.txt").read_text(encoding="utf-8").splitlines() if w.strip() and not w.startswith("#")]
    except OSError:
        return []


def runs(text: str) -> set[tuple]:
    """Every few words in a row: four when there is Hebrew in them, seven when it is only English, where people say the same things."""
    w = re.findall(r"[א-ת]+|[a-z]+", text.lower())
    return {tuple(w[i:i + 4]) for i in range(len(w) - 3) if sum(bool(re.match("[א-ת]", x)) for x in w[i:i + 4]) > 2} | {tuple(w[i:i + 7]) for i in range(len(w) - 6)}


def spoken() -> set[tuple]:
    """What the user really said, on this Mac. A test needs sentences, and it is easy to take one of theirs; those are theirs, and stay here."""
    from . import hearing
    prompt = config.Settings().transcribe_prompt               # the transcriber sometimes writes down its own instructions; those are ours
    said = [r["text"] for r in config.rows("history.jsonl") if r.get("who") in ("user", "aside") and r.get("text") and not hearing.not_speech(r["text"], prompt)]
    asks = ROOT / "docs" / "ASKS.md"
    said += [x for x in asks.read_text(encoding="utf-8").splitlines() if x.startswith(">")] if asks.exists() else []
    return set().union(*map(runs, said)) if said else set()


def found() -> list[str]:
    """What is in the files that would go out and should not be."""
    out, words, theirs = [], private_words(), spoken()
    for name in git("ls-files", "-co", "--exclude-standard", "-z").split("\0"):
        file = ROOT / name
        if not name or name == "uv.lock" or not file.is_file():
            continue
        try:
            text = file.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            out.append(f"{name}: a file that is not text")
            continue
        for what, rule in SECRETS.items():
            out += [f"{name}:{text.count(chr(10), 0, m.start()) + 1}: {what}" for m in re.finditer(rule, text)]
        out += [f"{name}:{i}: something the user said" for i, x in enumerate(text.splitlines(), 1) if theirs and any(runs(part) & theirs for part in re.split(r'["`]', x))]
        out += [f"{name}:{text.lower().count(chr(10), 0, text.lower().index(w.lower())) + 1}: a private word" for w in words if w.lower() in text.lower()]
    return out


def keep(version: str) -> None:
    """This version as a folder of its own, whole. Apps run it from there (engine_host.py), so they never meet a file that is being changed."""
    import io
    import os
    import shutil
    import tarfile
    home = config.HOME / "releases"
    to, tmp = home / version, home / f".{version}.new"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, mode=0o700)
    data = subprocess.run(["git", "-C", str(ROOT), "archive", f"v{version}"], capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        t.extractall(tmp, filter="data")
    shutil.copytree(ROOT / "native" / "bin", tmp / "native" / "bin")
    shutil.rmtree(to, ignore_errors=True)
    tmp.rename(to)
    link = home / ".current.new"
    link.unlink(missing_ok=True)
    link.symlink_to(to.name)
    os.replace(link, home / "current")                     # from one moment to the next, never half
    old = sorted((d for d in home.iterdir() if d.is_dir() and not d.is_symlink() and not d.name.startswith(".")), key=lambda d: d.stat().st_mtime)
    for d in old[:-4]:
        shutil.rmtree(d, ignore_errors=True)


def notes() -> str:
    return "# What is new\n\nEvery version is a tag; the stable ones are releases.\n\n" + "\n".join(f"- **{r['version']}** ({r['day']}) {r['text']}" for r in reversed([{**r, "day": __import__("time").strftime("%d.%m.%Y", __import__("time").localtime(r["t"] / 1000))} for r in changes.load()])) + "\n"


def ship(rest: list[str]) -> int:
    stable, news = "--stable" in rest, " ".join(r for r in rest if not r.startswith("--")).strip()
    if not news:
        print('say what is new: realtalk ship "…" [--stable]', file=sys.stderr)
        return 1
    if bad := found():
        print("Not shipped. This must not get out:\n  " + "\n  ".join(bad[:20]), file=sys.stderr)
        return 1
    print("testing…", flush=True)
    p = subprocess.run([sys.executable, "-m", "pytest", "--tb=line"], cwd=ROOT, capture_output=True, text=True)
    last = next((x for x in reversed(p.stdout.splitlines()) if "passed" in x), "no tests ran").strip("= ")
    if p.returncode:
        print("Not shipped, the tests fail:\n" + "\n".join(x for x in p.stdout.splitlines() if x.startswith(("FAILED", "ERROR")))[:1500], file=sys.stderr)
        return 1
    if control.running():
        got = control.request({"cmd": "update", "text": news, "from": "lab"}, 90)         # this gives it its number, too
        print(got["text"])
        if not got["ok"]:
            return 1
        version = changes.version()
    else:
        version = changes.add(news)["version"]
    (ROOT / "CHANGELOG.md").write_text(notes(), encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", f"{version}: {news}")
    git("tag", "-a", f"v{version}", "-m", news)
    keep(version)
    print(f"{version}: {last}, committed and tagged")
    if git("remote", check=False):
        git("push", "-q", "--follow-tags", "origin", "HEAD")
        print("pushed to", git("remote", "get-url", "origin"))
        if stable:
            done = subprocess.run(["gh", "release", "create", f"v{version}", "--title", f"realtalk {version}", "--notes", news, "--verify-tag"], cwd=ROOT, capture_output=True, text=True)
            print(done.stdout.strip() or done.stderr.strip()[-300:])
            return done.returncode
    return 0


def main() -> None:
    sys.exit(ship(sys.argv[1:]))


if __name__ == "__main__":
    print(json.dumps(found(), indent=1))
