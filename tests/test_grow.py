"""What was alive before an update gets what the new code expects."""
import ast

from realtalk import grow
from realtalk.config import Settings
from realtalk.engine import Engine


def test_every_field_of_every_living_part_can_be_made_again():
    """The check that would have caught it: take each field away, one at a time, as if the object were older than it, and see that it comes back or is told."""
    e, came_back = Engine(Settings(), silent=True, mic=False), 0
    for part in (e, e.tools, e.speaker, e.mic, e.desk, e.view, e.gate, e.tools.quick, e.tools.computer, e.tools.learner, e.tools.jobs, e.native):
        assert grow.grow(part) == [], part                         # nobody lacks anything now
        for name, (cls, value) in {n: (c, v) for c in reversed(type(part).__mro__) if grow.ours(c) for n, v in grow.fields(c).items()}.items():
            if name not in vars(part) or any(name in vars(c) for c in type(part).__mro__):
                continue
            was = vars(part).pop(name)
            try:
                assert grow.grow(part) == [name] and type(vars(part)[name]) is type(was) or was is None or vars(part)[name] is None, (part, name)
                came_back += 1
            except grow.CannotGrow as why:
                assert name in str(why) and "default on the class" in str(why)       # then the update is refused, and says what to do
                given = set(cls.__init__.__code__.co_varnames) - {"self"}             # and only for what it was given when it was made
                assert value is None or given & {n.id for n in ast.walk(value) if isinstance(n, ast.Name)}, (part, name, why)
            vars(part)[name] = was
    assert came_back > 60, came_back


def test_only_what_is_missing_is_touched():
    e = Engine(Settings(), silent=True, mic=False)
    e.turns, jobs = 41, e.tools.jobs
    del e.tools.front
    assert grow.grow_all() and e.turns == 41 and e.tools.jobs is jobs and e.tools.front is None
