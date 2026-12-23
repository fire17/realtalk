"""Tests never touch the Mac they run on. One once set the real volume to 30 on every run, for an hour."""
import os
import tempfile
from pathlib import Path

import pytest

os.environ["REALTALK_HOME"] = tempfile.mkdtemp(prefix="realtalk-test-")        # before anything of realtalk is imported

from shims import ASKED                                                         # child processes get it too


@pytest.fixture
def asked_of_the_mac():
    """What a test tried to have the Mac do. Nothing of it happened."""
    ASKED.unlink(missing_ok=True)
    return lambda: ASKED.read_text() if ASKED.exists() else ""


class Key:
    """A Caps Lock key of our own. The real one, and its light, are never touched."""
    on = True
    broken = False
    log: list


@pytest.fixture(autouse=True)
def caps(monkeypatch):
    from realtalk import engine, quick
    key = Key()
    key.log = []

    async def set_caps(on):
        key.log.append(on)
        if key.broken:
            raise RuntimeError("LED did not follow")
        key.on = on
    monkeypatch.setattr(engine, "caps_is_on", lambda: key.on)
    monkeypatch.setattr(engine, "set_caps", set_caps)
    monkeypatch.setattr(quick, "set_caps", set_caps)
    return key


@pytest.fixture(autouse=True)
def one_hand():
    from realtalk.computer import Computer
    Computer.LOCK = None                                   # a lock belongs to the loop of one test
