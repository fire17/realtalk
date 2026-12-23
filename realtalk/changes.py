"""What changed, version by version: changes.jsonl in the project. Every `realtalk update "…"` adds one."""
from __future__ import annotations

import json

from .config import ROOT, now_ms

FILE = ROOT / "changes.jsonl"


def load() -> list[dict]:
    try:
        return [json.loads(x) for x in FILE.read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        return []


def version() -> str:
    every = load()
    return every[-1]["version"] if every else "1.0"


def add(text: str) -> dict:
    row = {"version": f"1.{len(load()) + 1}", "t": now_ms(), "text": text}
    with open(FILE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row
