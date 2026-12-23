"""Work that goes on by itself: a script in the background, whose result comes back into the conversation when it is there."""
from __future__ import annotations

import asyncio
import collections
import time

from . import health, trace


class Jobs:
    """`done(job)` is told about each one that ends, however it ends."""

    def __init__(self, done):
        self.done, self.every, self.count = done, collections.OrderedDict(), 0

    def start(self, name: str, work) -> dict:
        """`work(job)` is an async function; what it returns is the result. Its steps go into job["lines"]."""
        self.count += 1
        job = {"id": f"j{self.count}", "name": name[:80] or f"job {self.count}", "state": "working", "began": time.time(), "lines": [], "result": ""}
        self.every[job["id"]] = job
        while len(self.every) > 60:
            self.every.popitem(last=False)
        job["task"] = asyncio.create_task(self._run(job, work))
        return job

    async def _run(self, job: dict, work) -> None:
        node = f"job:{job['id']}"
        trace.state(node, label=job["name"], status="working", parent="realtalk")
        with trace.acting(node):
            try:
                job.update(result=str(await work(job) or ""), state="done")
            except asyncio.CancelledError:
                job.update(result="stopped on request", state="stopped")
            except Exception as why:
                if type(why).__name__ != "Stopped":
                    health.report(why, f"the job {job['name']}")
                job.update(result=str(why), state="failed")
        job["secs"] = round(time.time() - job["began"], 1)
        trace.state(node, status="ok" if job["state"] == "done" else job["state"])
        trace.flow(node, "realtalk", job["state"], job["result"], ok=job["state"] != "failed")
        if job["state"] != "stopped":
            try:
                await self.done(job)
            except Exception as why:
                health.report(why, "telling the result of a job")

    def running(self) -> list[dict]:
        return [j for j in self.every.values() if j["state"] == "working"]

    def find(self, which: str) -> dict:
        which = str(which).strip().lower()
        hit = [j for j in self.every.values() if j["id"] == which] or [j for j in self.every.values() if which and which in j["name"].lower()]
        if not hit:
            raise ValueError(f"there is no job {which!r}; " + (self.lines() if self.every else "nothing has been started"))
        return hit[-1]

    def stop(self, which: str = "") -> str:
        """One, or everything that is going on."""
        hit = [self.find(which)] if which and which != "all" else [j for j in self.every.values() if j["state"] == "working"]
        for j in hit:
            if j["state"] == "working":
                j.update(state="stopped", result="stopped on request")          # also one that had not begun yet
                j["task"].cancel()
        return "stopped " + ", ".join(j["name"] for j in hit) if hit else "nothing is running"

    def lines(self) -> str:
        now = time.time()
        return " | ".join(f"{j['id']} {j['name']}: {j['state']}" + (f" for {now - j['began']:.0f}s, last: {j['lines'][-1][:120] if j['lines'] else 'starting'}" if j["state"] == "working" else f", {j['result'][:200]}") for j in reversed(self.every.values())) or "nothing has been started"
