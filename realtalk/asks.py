"""What the user asked for, and where each thing stands. Shown in the live window, and with `realtalk asks`.

done = finished and proven · ready = works in tests, still has to be tried for real · working = in work now · open = waiting its turn
"""
from __future__ import annotations

import json

from .config import now_ms, path, write_private

STATES = ("done", "ready", "working", "open")
MARKS = dict(zip(STATES, "✓◐●○"))


def load() -> list[dict]:
    try:
        return json.loads(path("asks.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def put(id_: int | None, state: str = "", note: str | None = None, text: str = "") -> dict:
    """Add one (id None), or change one."""
    every = load()
    if state and state not in STATES:
        raise ValueError(f"a state is one of: {', '.join(STATES)}")
    if id_ is None:
        if not text.strip():
            raise ValueError("what was asked for?")
        row = {"id": max([r["id"] for r in every], default=0) + 1, "text": text.strip(), "state": state or "open", "note": note or "", "asked": now_ms()}
        every.append(row)
    else:
        row = next((r for r in every if r["id"] == id_), None)
        if row is None:
            raise ValueError(f"there is no number {id_}")
        row.update({k: v for k, v in (("state", state), ("text", text)) if v} | ({"note": note} if note is not None else {}))
    row["changed"] = now_ms()
    write_private(path("asks.json"), json.dumps(every, ensure_ascii=False, indent=1))
    return row


def lines() -> str:
    every = load()
    return "\n".join(f"{MARKS[r['state']]} {r['id']:2} {r['text']}" + (f"  ({r['note']})" if r.get("note") else "") for r in every) or "nothing on the list"
