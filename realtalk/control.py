"""The running conversation listens on ~/.realtalk/run.sock, so other terminals and scripts can drive it."""
from __future__ import annotations

import asyncio
import json
import os
import socket

from .config import path


def request(message: dict, timeout: float = 15) -> dict:
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(timeout)
        s.connect(str(path("run.sock")))
        s.sendall((json.dumps(message, ensure_ascii=False) + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            more = s.recv(65536)
            if not more:
                break
            data += more
    return json.loads(data)


def running() -> bool:
    try:
        return bool(request({"cmd": "ping"}, 2).get("ok"))
    except (OSError, ValueError):
        return False


async def serve(handler):
    file = path("run.sock")
    file.unlink(missing_ok=True)

    async def client(reader, writer):
        try:
            message = json.loads(await reader.readline())
            try:
                answer = await handler(message)
            except Exception as why:
                answer = {"ok": False, "text": str(why)}
            writer.write((json.dumps(answer, ensure_ascii=False) + "\n").encode())
            await writer.drain()
        except (ValueError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_unix_server(client, str(file), limit=4 * 1024 * 1024)
    os.chmod(file, 0o600)
    return server
