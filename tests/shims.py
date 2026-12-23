"""Nothing a test does may reach the Mac it runs on: no app opens, no sound plays, nothing on the screen is looked at. For the offline tests, and for the live ones too.

A live test once really started an app, and took a picture of the screen, because only the part it was about had been pretended."""
import os
import stat
import tempfile
from pathlib import Path

SHIM = Path(tempfile.mkdtemp(prefix="realtalk-shim-"))
ASKED = SHIM / "asked.txt"
for name in ("osascript", "open", "afplay", "say", "screencapture", "pbcopy", "pmset", "launchctl", "killall", "pkill", "shortcuts", "networksetup", "defaults"):
    (SHIM / name).write_text(f'#!/bin/bash\necho "{name} $*" >> "{ASKED}"\n')
    (SHIM / name).chmod(stat.S_IRWXU)
# `say -o FILE` writes a sound file and plays nothing; two tests need a voice to listen to
(SHIM / "say").write_text(f'#!/bin/bash\nfor a in "$@"; do [ "$a" = -o ] && exec /usr/bin/say "$@"; done\necho "say $*" >> "{ASKED}"\n')
os.environ["PATH"] = f"{SHIM}:{os.environ['PATH']}"                             # child processes get it too
