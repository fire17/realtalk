"""Finding every harness on this Mac. Built-in ones, plus whatever is dropped into ~/.realtalk/harnesses (.py or .json)."""
from __future__ import annotations

import importlib.util
import inspect
import json

from ..config import path
from .base import Agent, Harness, Step, Unreachable  # noqa: F401
from .claude import Claude
from .codex import Codex
from .command import Command
from .opencode import OpenCode

BUILT_IN = (Claude, Codex, OpenCode)


def load(note=lambda text: None) -> dict[str, Harness]:
    found: dict[str, Harness] = {}
    for kind in BUILT_IN:
        h = kind()
        if h.installed():
            found[h.name] = h
    folder = path("harnesses")
    for file in sorted(folder.iterdir()) if folder.is_dir() else []:
        try:
            if file.suffix == ".json":
                made = [Command(json.loads(file.read_text(encoding="utf-8")))]
            elif file.suffix == ".py":
                spec = importlib.util.spec_from_file_location(f"realtalk_harness_{file.stem}", file)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                made = [c() for c in vars(module).values() if inspect.isclass(c) and issubclass(c, Harness) and not inspect.isabstract(c) and c.__module__ == module.__name__]
            else:
                continue
            for h in made:
                if h.installed():
                    found[h.name] = h                 # the same name replaces a built-in one
        except Exception as why:
            note(f"the harness file {file.name} was not loaded: {why}")
    return found
