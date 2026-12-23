"""After an update, everything alive has new code, but only the fields it was born with. This gives it the rest.

Once `Tools` learned to keep jobs, in a field its __init__ makes. The Tools that was already alive never got it, so
background work and even "stop" failed in the running window while every test, which starts anew, passed.

What a field starts as is read from the __init__ of the class itself and worked out for the living object. Only what is
missing is set. If something cannot be worked out, that is an error, and live.py puts everything back as it was.
"""
from __future__ import annotations

import ast
import gc
import inspect
import sys
import textwrap


class CannotGrow(Exception):
    pass


def fields(cls: type) -> dict[str, ast.expr | None]:
    """Every self.x its __init__ sets, with what it is set to. None = only known while it runs."""
    out: dict[str, ast.expr | None] = {}
    init = vars(cls).get("__init__")
    if init is None:
        return out
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(init)))
    except (OSError, TypeError, SyntaxError):
        return out

    def put(target, value):
        if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self":
            out.setdefault(target.attr, value)
        elif isinstance(target, (ast.Tuple, ast.List)):
            parts = value.elts if isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts) else [None] * len(target.elts)
            for t, v in zip(target.elts, parts):
                put(t, v)
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                put(t, n.value)
        elif isinstance(n, ast.AnnAssign) and n.value is not None:
            put(n.target, n.value)
    return out


def ours(cls: type) -> bool:
    """One of ours, and the one in use now. Of an older one, the source is no longer there to read."""
    where = getattr(cls, "__module__", None)
    return isinstance(where, str) and where.partition(".")[0] == "realtalk" and getattr(sys.modules.get(where), cls.__name__, None) is cls


def missing(obj) -> dict[str, tuple[type, ast.expr | None]]:
    have, out = vars(obj), {}
    for cls in type(obj).__mro__:
        if not ours(cls):
            continue
        for name, value in fields(cls).items():
            if name not in have and name not in out and not any(name in vars(c) for c in type(obj).__mro__):
                out[name] = (cls, value)
    return out


def grow(obj) -> list[str]:
    """Give one object what it lacks. The names it got."""
    lacks = missing(obj)
    for name, (cls, value) in lacks.items():
        if value is None:
            raise CannotGrow(f"{cls.__name__}.{name} cannot be made for one that is already alive: give it a default on the class")
        make = ast.Expression(ast.Lambda(args=ast.arguments(posonlyargs=[], args=[ast.arg(arg="self")], kwonlyargs=[], kw_defaults=[], defaults=[]), body=value))
        try:
            start = eval(compile(ast.fix_missing_locations(make), f"<{cls.__name__}.{name}>", "eval"), vars(sys.modules[cls.__module__]))(obj)      # our own code, from our own __init__
        except Exception as why:
            raise CannotGrow(f"{cls.__name__}.{name} cannot be made for one that is already alive ({type(why).__name__}: {why}): give it a default on the class") from why
        object.__setattr__(obj, name, start)
    return list(lacks)


def grow_all() -> list[str]:
    """Everything of ours that is alive."""
    done, seen = [], {}
    for obj in gc.get_objects():
        cls = type(obj)
        if cls not in seen:                                  # most of what is alive is not ours: look once for each kind
            seen[cls] = ours(cls) and not issubclass(cls, (type, BaseException)) and any(fields(c) for c in cls.__mro__ if ours(c))
        if seen[cls] and hasattr(obj, "__dict__") and vars(obj):
            done += [f"{cls.__name__}.{n}" for n in grow(obj)]
    return done
