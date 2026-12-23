"""The live graph in the browser: http://127.0.0.1:PORT/?key=… (realtalk graph opens it).

It sends the page what trace.py records, as it is recorded, and answers "what is inside this?" for any node. It has no
list of what exists: whatever trace mentions is drawn. Only this Mac can connect, and only with the key.
"""
from __future__ import annotations

import asyncio
import json
import secrets
import time
import urllib.parse
from pathlib import Path

from . import config, trace

PAGE = Path(__file__).with_name("view.html")
SHOWN = 12              # records of a file shown as nodes of their own


class View:
    def __init__(self, details=None, port: int = 8377):
        self.details, self.port, self.key = details, port, secrets.token_urlsafe(18)
        self.server, self.watching, self.stamps, self.records = None, 0, {}, {}

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?key={self.key}"

    async def start(self) -> None:
        for port in range(self.port, self.port + 20):
            try:
                self.server = await asyncio.start_server(lambda r, w: self._client(r, w), "127.0.0.1", port)
                self.port = port
                break
            except OSError:
                continue
        config.write_private(config.path("view.json"), json.dumps({"url": self.url}))

    async def _client(self, reader, writer) -> None:
        try:
            request = (await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)).decode("latin1")
            target = request.split(" ", 2)[1]
            headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in request.split("\r\n")[1:])}
            url = urllib.parse.urlsplit(target)
            q = dict(urllib.parse.parse_qsl(url.query))
            # another website cannot reach in: it does not know the key, and a rebound name shows in Host
            if headers.get("host", "").split(":")[0] not in ("127.0.0.1", "localhost") or not secrets.compare_digest(q.get("key", ""), self.key):
                return await self._send(writer, 403, "text/plain", b"Open this page with: realtalk graph")
            if url.path == "/":
                await self._send(writer, 200, "text/html; charset=utf-8", PAGE.read_bytes())
            elif url.path == "/stream":
                await self._stream(writer, int(q.get("after") or 0))
            elif url.path == "/node":
                body = await self.inside(q.get("id", ""))
                await self._send(writer, 200, "application/json", json.dumps(body, ensure_ascii=False, default=str).encode())
            else:
                await self._send(writer, 404, "text/plain", b"not here")
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, asyncio.LimitOverrunError, ConnectionError, IndexError, ValueError):
            pass
        finally:
            writer.close()

    async def _send(self, writer, code, kind, body) -> None:
        writer.write(f"HTTP/1.1 {code} OK\r\nContent-Type: {kind}\r\nContent-Length: {len(body)}\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
                     "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'\r\nConnection: close\r\n\r\n".encode() + body)
        await writer.drain()

    async def _stream(self, writer, after: int) -> None:
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n")
        self.watching += 1
        seq, beat = after, time.monotonic()
        try:
            while True:
                got = trace.since(seq)
                if got["seq"] > seq or time.monotonic() - beat > 5:
                    seq, beat = got["seq"], time.monotonic()
                    writer.write(b"data: " + json.dumps(got, ensure_ascii=False, default=str).encode() + b"\n\n")
                    await writer.drain()
                await asyncio.sleep(0.05)
        finally:
            self.watching -= 1

    async def inside(self, node: str) -> dict:
        """Everything known about one node. Whoever owns the group can say more (trace.describers)."""
        out = {"node": trace.nodes.get(node, {"id": node}), "flows": [f for f in list(trace.flows)[::-1] if node in (f["a"], f["b"])][:60]}
        tell = trace.describers.get(trace.group(node))
        if tell:
            try:
                got = tell(node.partition(":")[2])
                out["inside"] = await got if asyncio.iscoroutine(got) else got
            except Exception as why:
                out["inside"] = f"could not be read: {why}"
        return out

    # ── what realtalk keeps on disk is part of the picture too ───────────────

    async def watch_files(self) -> None:
        """Every file in ~/.realtalk is a node, and its latest records are nodes around it. New files join by themselves."""
        while True:
            for file in sorted(config.HOME.glob("*.json*")) if config.HOME.is_dir() else []:
                if file.suffix not in (".json", ".jsonl") or file.name == "view.json":
                    continue
                try:
                    stat = file.stat()
                    stamp = (stat.st_size, stat.st_mtime_ns)
                    if self.stamps.get(file.name) != stamp:
                        known = file.name in self.stamps
                        self.stamps[file.name] = stamp
                        await asyncio.to_thread(self._read, file, known)
                except (OSError, ValueError):
                    pass
            await asyncio.sleep(0.5)

    def _read(self, file: Path, known: bool) -> None:
        if file.suffix == ".jsonl":
            items = [(str(r.get("id") or r.get("t")), r) for r in config.rows(file.name, 300)]
        else:
            data = json.loads(file.read_text(encoding="utf-8"))
            items = [(str(r.get("id", i)) if isinstance(r, dict) else str(i), r) for i, r in enumerate(data)] if isinstance(data, list) else list(data.items()) if isinstance(data, dict) else []
        me = f"memory:{file.name}"
        trace.state(me, label=file.stem, count=len(items), changed=file.stat().st_mtime)
        now = {}
        for key, r in items[-SHOWN:]:
            label = next((str(r[k]) for k in ("name", "text", "value", "action", "label") if r.get(k)), key) if isinstance(r, dict) else f"{key}: {r}"
            now[f"record:{file.stem}/{key}"] = " ".join(label.split())[:60]
        for old in set(self.records.get(file.name, {})) - set(now):
            trace.forget(old)
        for node, label in now.items():
            fresh = node not in self.records.get(file.name, {})
            trace.state(node, label=label, parent=me)
            if fresh and known:
                trace.flow(me, node, "new record", label)
        self.records[file.name] = now


def describe_memory(name: str):
    return config.rows(name, 40) if name.endswith(".jsonl") else json.loads(config.path(name).read_text(encoding="utf-8"))


def describe_record(name: str):
    stem, _, key = name.partition("/")
    file = next(iter(config.HOME.glob(f"{stem}.json*")))
    if file.suffix == ".jsonl":
        return next((r for r in config.rows(file.name, 300) if str(r.get("id") or r.get("t")) == key), None)
    data = json.loads(file.read_text(encoding="utf-8"))
    return data.get(key) if isinstance(data, dict) else next((r for i, r in enumerate(data) if str(r.get("id", i) if isinstance(r, dict) else i) == key), None)


trace.describers.update(memory=describe_memory, record=describe_record)
