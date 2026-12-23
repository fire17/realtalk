"""Bridge to native/bin/rtnative: the on-screen overlay, the caret, clicks and permissions."""
from __future__ import annotations

import asyncio
import itertools
import json
import shutil
import subprocess

from . import trace
from .config import ROOT

BIN = ROOT / "native" / "bin"


class NativeError(Exception):
    def __init__(self, why: str, code: str = "error"):
        super().__init__(why)
        self.code = code


def built() -> bool:
    return all((BIN / n).exists() for n in ("rtnative", "aecmic", "caps"))


def build() -> None:
    if not shutil.which("swiftc"):
        raise NativeError("Xcode command line tools are missing. Run `xcode-select --install`")
    done = subprocess.run([str(ROOT / "native" / "build.sh")], capture_output=True, text=True, timeout=300)
    if done.returncode:
        raise NativeError("building the macOS helpers failed: " + done.stderr[-400:])


class Native:
    def __init__(self):
        self.proc: asyncio.subprocess.Process | None = None
        self.ids = itertools.count(1)
        self.waiting: dict[int, asyncio.Future] = {}
        self.lock = asyncio.Lock()

    built = 0.0

    def renew(self) -> None:
        """If the helper was built again since it started, the next call starts the new one."""
        if self.proc is not None and self.built and (BIN / "rtnative").stat().st_mtime != self.built:
            self.close()
            self.proc = None

    async def start(self) -> None:
        self.built = (BIN / "rtnative").stat().st_mtime
        self.proc = await asyncio.create_subprocess_exec(
            str(BIN / "rtnative"), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, limit=64 * 1024 * 1024, start_new_session=True)
        asyncio.create_task(self._read(self.proc))

    async def _read(self, proc) -> None:
        while line := await proc.stdout.readline():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            fut = self.waiting.pop(row.get("id"), None)
            if fut and not fut.done():
                fut.set_result(row)
        for fut in self.waiting.values():
            if not fut.done():
                fut.set_exception(NativeError("the overlay helper stopped"))
        self.waiting.clear()

    async def call(self, op: str, timeout: float = 5, **args) -> dict:
        async with self.lock:
            if self.proc is None or self.proc.returncode is not None:
                await self.start()
        i = next(self.ids)
        fut = self.waiting[i] = asyncio.get_running_loop().create_future()
        self.proc.stdin.write((json.dumps({"id": i, "op": op, **args}, ensure_ascii=False) + "\n").encode())
        await self.proc.stdin.drain()
        try:
            row = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise NativeError(f"the overlay helper did not answer {op}") from None
        finally:
            self.waiting.pop(i, None)
        trace.flow(trace.here.get(), f"mac:{op}", "check" if op in ("clipboard", "perms", "apps", "bounds") else op, " ".join(str(args.get(k)) for k in ("text", "app", "combo", "what") if args.get(k)), ok=bool(row.get("ok")))
        if not row.get("ok"):
            raise NativeError(row.get("error", "refused"), row.get("code", "error"))
        return row

    def close(self) -> None:
        """Closing its stdin lets it finish the elements on screen and then leave by itself."""
        if self.proc and self.proc.returncode is None and self.proc.stdin:
            self.proc.stdin.close()
