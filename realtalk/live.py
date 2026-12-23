"""New code into a running realtalk. The connection, the conversation, the sound and the screen all stay as they are.

`realtalk update "what is new"` asks for it. Then, at a moment when nobody is talking:
1. every file is compiled first; one mistake anywhere, and nothing is touched;
2. every module is run again in its own place, so all of them see each other's new parts;
3. everything alive (the engine, the tools, the screen…) becomes an object of its new class, with all it knows;
4. the loops are started again, and the model is told about its new tools;
5. it is tried out. If anything fails, all of it goes back to how it was.

What a module knows and must not forget is named in its KEEP. New fields of what is already alive are made by grow.py; if one cannot be, all of it goes back.
"""
from __future__ import annotations

import ast
import gc
import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).parent
SKIP = {"realtalk.cli", "realtalk.__main__"}
KEEP = ("loaded",)


def modules() -> dict[str, object]:
    return {n: m for n, m in list(sys.modules.items()) if (n == "realtalk" or n.startswith("realtalk.")) and n not in SKIP and getattr(m, "__file__", None) and HERE in Path(m.__file__).parents}


def stamp() -> dict[str, str]:
    return {str(f.relative_to(HERE)): hashlib.sha1(f.read_bytes()).hexdigest() for f in sorted(HERE.rglob("*")) if f.suffix in (".py", ".html") and "__pycache__" not in f.parts}


loaded = stamp()                             # the files as they were when this program started, or last updated


def waiting() -> list[str]:
    """Files that are newer than what is running."""
    now = stamp()
    return sorted(k for k in set(now) | set(loaded) if now.get(k) != loaded.get(k))


def needs(tree: ast.Module, name: str, package: bool) -> set[str]:
    """Which modules of ours this one takes things from while it loads."""
    base, out = name.split(".") if package else name.split(".")[:-1], set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.level:
            at = base[: len(base) - node.level + 1] + ([node.module] if node.module else [])
            out |= {".".join(at)} | {".".join([*at, a.name]) for a in node.names}
    return out


def plan() -> list[tuple[str, object, object]]:
    """(name, module, compiled code), each after the ones it needs. Raises SyntaxError before anything has changed."""
    mods, code, wants = modules(), {}, {}
    for n, m in mods.items():
        text = Path(m.__file__).read_text(encoding="utf-8")
        tree = ast.parse(text, m.__file__)
        code[n], wants[n] = compile(tree, m.__file__, "exec"), needs(tree, n, hasattr(m, "__path__"))
    order, seen = [], set()

    def add(n):
        if n in seen or n not in mods:
            return
        seen.add(n)
        for w in sorted(wants[n]):
            add(w)
        order.append(n)
    for n in sorted(mods):
        add(n)
    return [(n, mods[n], code[n]) for n in order]


def classes(m) -> dict[str, type]:
    return {k: v for k, v in vars(m).items() if isinstance(v, type) and v.__module__ == m.__name__}


def become(swap: dict[type, type]) -> int:
    """Everything alive of an old class is, from now on, of the new one."""
    n = 0
    for o in gc.get_objects():
        new = swap.get(type(o))
        if new is not None and new is not type(o):
            try:
                object.__setattr__(o, "__class__", new)
                n += 1
            except TypeError:                                # laid out differently: it lives on as it was
                pass
    return n


def take(engine, screen=None, try_out=lambda: None) -> str:
    """Do it. Returns what changed; raises, with everything as before, if it cannot be done."""
    global loaded
    new = waiting()
    if not new:
        return "it is already the newest"
    todo = plan()
    before = {m: dict(vars(m)) for _, m, _ in todo}
    was = {(n, k): c for n, m, _ in todo for k, c in classes(m).items()}
    swap: dict[type, type] = {}
    try:
        for n, m, code in todo:
            exec(code, vars(m))
            for k in vars(m).get("KEEP", ()):
                if k in before[m]:
                    setattr(m, k, before[m][k])
        for (n, k), old in was.items():
            now = vars(sys.modules[n]).get(k)
            if isinstance(now, type) and now is not old:
                swap[old] = now
        become(swap)
        engine.renewed()
        if screen is not None:
            screen.renewed()
        try_out()
    except BaseException:
        for m, names in before.items():
            vars(m).clear()
            vars(m).update(names)
        become({now: old for old, now in swap.items()})
        engine.renewed()
        if screen is not None:
            screen.renewed()
        raise
    loaded = stamp()
    return "updated: " + ", ".join(new)
