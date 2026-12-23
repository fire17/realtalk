"""The guide for agents, and putting it where each harness on this Mac looks for skills."""
from __future__ import annotations

import os
from pathlib import Path

from . import agents
from .config import ROOT

HERE = ROOT / "skills" / "realtalk"
ALIAS = "rtalk"


def show() -> int:
    text = (HERE / "SKILL.md").read_text(encoding="utf-8")
    print(text.split("---\n", 2)[2].strip() if text.startswith("---\n") else text)
    return 0


def link(at: Path, to: str) -> str:
    """A link at `at`, unless something that is not ours is there."""
    if at.is_symlink() and os.readlink(at) == to:
        return "already there"
    if at.is_symlink() and not at.exists():
        at.unlink()                                       # a dead link of an older place
    if at.is_symlink() or at.exists():
        return "left alone: something else is there"
    at.symlink_to(to)
    return "linked"


def install() -> int:
    """One folder, linked everywhere, so there is a single text to keep right."""
    done = 0
    for h in agents.load().values():
        folder = Path(h.skills) if h.skills else None
        if folder is None or not folder.parent.is_dir():
            print(f"{h.label}: no skills folder; its agents can run `realtalk skill`")
            continue
        folder.mkdir(exist_ok=True)
        print(f"{h.label}: {folder / HERE.name} {link(folder / HERE.name, str(HERE))}")
        short = folder / ALIAS                            # a second name has to be a real folder with a linked file: harnesses drop linked folders that repeat
        if not short.is_symlink():
            short.mkdir(exist_ok=True)
            print(f"{h.label}: {short} {link(short / 'SKILL.md', f'../{HERE.name}/SKILL.md')}")
        done += 1
    return 0 if done else 1
