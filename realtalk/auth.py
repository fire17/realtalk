"""The ChatGPT login the Codex CLI already keeps. Read-only: realtalk never refreshes or rewrites it."""
from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path


class LoginError(Exception):
    pass


def token() -> str:
    file = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "auth.json"
    try:
        value = (json.loads(file.read_text()).get("tokens") or {}).get("access_token")
    except (OSError, ValueError):
        value = None
    if not value:
        raise LoginError("not signed in to ChatGPT on this Mac. Run `codex login`, then try again")
    left = hours_left(value)
    if left is not None and left <= 0:
        raise LoginError("the ChatGPT login has expired. Run `codex` once to renew it, then try again")
    return value


def hours_left(value: str) -> float | None:
    try:
        body = value.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        return (claims["exp"] - time.time()) / 3600
    except (IndexError, KeyError, ValueError):
        return None
