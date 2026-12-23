"""Everything that happens inside realtalk, in one place. The live graph (view.py) draws this and nothing else.

There are two calls. `flow(a, b, what)` says that something went from a to b; `state(node, …)` says what a node is like
now. A node is just a name, "group:name", and exists from the first time it is mentioned, so a new tool, file, agent or
harness shows up in the graph by itself. `here` is who is acting now; it follows the code into tasks and threads, so
whatever a tool touches is drawn as coming from that tool.
"""
from __future__ import annotations

import collections
import contextlib
import contextvars
import threading
import time

here: contextvars.ContextVar[str] = contextvars.ContextVar("here", default="realtalk")
KEPT = 20000
KEEP = ("here", "_lock", "_seq", "flows", "nodes", "changed", "grown", "gone", "describers")        # live.py: not forgotten in an update

_lock = threading.RLock()
_seq = 0
flows: collections.deque = collections.deque(maxlen=KEPT)       # every flow, numbered
nodes: dict[str, dict] = {}                                     # name → state
changed: dict[str, int] = {}                                    # name → the number of its last change
grown: collections.deque = collections.deque(maxlen=KEPT)       # (number, flow) each time a counted stream got longer
gone: collections.deque = collections.deque(maxlen=2000)
describers: dict[str, object] = {}                              # group → function(name) giving its details
MERGE = {"input_audio_buffer.append", "response.output_audio.delta", "sound", "check"}      # many a second: counted, and drawn as one stream


def group(node: str) -> str:
    return node.partition(":")[0]


def _touch(node: str) -> dict:
    global _seq
    if node not in nodes:
        _seq += 1
        nodes[node] = {"id": node, "group": group(node), "label": node.partition(":")[2] or node, "born": time.time(), "in": 0, "out": 0}
        changed[node] = _seq
    return nodes[node]


def flow(a: str, b: str, what: str, text: str = "", ok: bool = True, n: int = 1) -> None:
    global _seq
    with _lock:
        _touch(a)["out"] += n
        _touch(b)["in"] += n
        now = time.time()
        if what in MERGE and flows:
            for f in list(flows)[-12:]:                         # the same stream, moments ago: one flow with a count
                if f["what"] == what and f["a"] == a and f["b"] == b and now - f["t"] < 0.25:
                    f["n"] += n
                    _seq += 1
                    grown.append((_seq, f))
                    return
        _seq += 1
        flows.append({"seq": _seq, "t": now, "a": a, "b": b, "what": what, "text": " ".join(str(text).split())[:400], "ok": ok, "n": n})


def state(node: str, **now) -> None:
    global _seq
    with _lock:
        row = _touch(node)
        if any(row.get(k) != v for k, v in now.items()):
            row.update(now)
            _seq += 1
            changed[node] = _seq


def forget(node: str) -> None:
    global _seq
    with _lock:
        if nodes.pop(node, None) is not None:
            _seq += 1
            changed.pop(node, None)
            gone.append((_seq, node))


def since(seq: int) -> dict:
    """What a viewer that has seen everything up to `seq` still has to see. `missed` counts flows that are no longer kept."""
    with _lock:
        new = [dict(f) for f in reversed(flows) if f["seq"] > seq] if flows and flows[-1]["seq"] > seq else []
        new.reverse()
        grew = {}
        for at, f in reversed(grown):
            if at <= seq:
                break
            if f["seq"] <= seq:                                 # already shown, with a smaller count
                grew[f["seq"]] = f["n"]
        oldest = flows[0]["seq"] if len(flows) == flows.maxlen else 0
        return {"seq": _seq, "flows": new, "grew": [{"seq": k, "n": n} for k, n in grew.items()], "nodes": [dict(nodes[k]) for k, s in changed.items() if s > seq], "gone": [n for s, n in gone if s > seq],
                "missed": bool(seq and oldest and seq < oldest - 1)}


@contextlib.contextmanager
def acting(node: str):
    token = here.set(node)
    try:
        yield
    finally:
        here.reset(token)
