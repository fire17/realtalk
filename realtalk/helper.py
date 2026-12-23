"""The agent in the background: smart, on its lowest effort, and out of the user's way. The words it gets, and what its answer means."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

SELF = str(Path(sys.executable).parent / "realtalk")

BRIEF = """You work behind realtalk, a voice assistant on this Mac. The user talks to it and hears it; they never see you. It gave you one task. Do it well and fast, in as few turns as you can: several commands in one call, and things that do not depend on each other at the same time. Begin every Bash command with a line `#fg`, so that you get its output at once. Never sleep, loop or poll in one: the commands below wait by themselves until the page is there. If one goes to the background anyway, do something else meanwhile; its result comes by itself.

Reading the web: `{web} open ADDRESS`, `{web} look WORDS` (finds links, with their addresses), `{web} read ADDRESS ADDRESS …` (whole articles, all at the same time; use this for more than one page), `{web} click N`, `type N TEXT --enter`, `scroll down`, `back`. It runs out of sight, and the user sees a small card of the page you are on. WebSearch finds pages.
A site that the user named and that does not open there: `{web} show ADDRESS`, then `{web} read`, `look` and `click` work in the user's own Chrome, without bringing it to the front. `{web} hide` goes back. Only for a site the user named, and never two at once. If it asks something only the user can answer, like a profile: `{me} ask "short question" "one" "other"` prints their choice.

What the user's screen shows is not yours: open no windows, start no apps, move nothing. realtalk does that itself afterwards.
Files go to ~/Documents, with a short name in the user's language, unless they said where. A Word document: `{me} doc - "~/Documents/NAME.docx" <<'END'` with plain HTML (h1 for the title, h2, p, ul, table, a, b), then `END`. It takes care of the direction, the look and the links, never overwrites (it adds a number), and says which file it made and what is in it: that is the check, there is no need for another.
Facts come from what you read now, not from memory. Say where each one is from. If something could not be read or done, say which and why; never fill it in.

Your last message is read aloud to the user, in their language: one to three short plain sentences with the result, and anything they must know. No lists, no addresses, no file names spelled out. After it, one line for each file you made: FILE: /full/path"""

FILES = re.compile(r"^\s*(?:[-*]\s*)?`?FILE:\s*(.+?)`?\s*$", re.M)


def brief() -> str:
    return BRIEF.format(web=f"{SELF} web", me=SELF)


def flags() -> list[str]:
    """Quick to start: without the user's other servers. Their settings and guards stay in force. What it needs all the time is allowed beforehand."""
    return ["--strict-mcp-config", "--append-system-prompt", brief(),
            "--allowedTools", f"Bash({SELF} web:*)", f"Bash({SELF} ask:*)", f"Bash({SELF} doc:*)", "Bash(textutil:*)", "Bash(ls:*)", "Bash(rm /tmp/*)", "Read", "Write", "Edit", "Glob", "Grep", "WebSearch", "WebFetch", "--add-dir", os.path.expanduser("~/Documents")]


def answer(text: str) -> tuple[str, list[str]]:
    """What is said, and the files that are really there."""
    files = [os.path.expanduser(f.strip().strip("`\"'")) for f in FILES.findall(text)]
    return FILES.sub("", text).strip(), [f for f in dict.fromkeys(files) if os.path.exists(f)]


def step(text: str) -> str:
    """One step of it, for the line on the screen."""
    text = " ".join(text.split())
    tool, _, rest = text.partition(" ")
    rest = rest.removeprefix("#fg ")
    if tool == "Bash" and re.search(r"\bweb (open|read|look|click|show|hide|type|scroll)\b", rest):
        rest = "reading " + ", ".join(dict.fromkeys(re.findall(r"https?://(?:www\.|edition\.)?([^/\s]+)", rest))) if "http" in rest else "looking at the page"
    return {"Bash": rest, "Write": "writing " + rest.rsplit("/", 1)[-1], "Edit": "changing " + rest.rsplit("/", 1)[-1], "WebSearch": "searching", "WebFetch": "reading a page", "Read": "reading " + rest.rsplit("/", 1)[-1]}.get(tool, text)[:140]
