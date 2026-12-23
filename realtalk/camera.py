"""The camera: one ffmpeg writes the newest frame to a file (for the model) and small raw pictures (for the preview)."""
from __future__ import annotations

import asyncio
import shutil
import time

from .config import path

W, H = 64, 36          # preview pixels: 64 columns by 18 rows of half blocks


class Camera:
    def __init__(self, settings, say):
        self.settings, self.say = settings, say
        self.proc = self.task = None
        self.preview: bytes | None = None
        self.at = 0.0

    @property
    def on(self) -> bool:
        return self.task is not None and not self.task.done()

    @property
    def frame(self):
        file = path("camera.jpg")
        return file if self.on and self.preview and file.exists() and time.monotonic() - self.at < 5 else None

    async def start(self) -> None:
        if not self.on:
            self.task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        fps = self.settings.camera_fps
        self.proc = await asyncio.create_subprocess_exec(
            shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "avfoundation", "-framerate", "30",
            "-video_size", "1280x720", "-i", f"{self.settings.camera_device or '0'}:none",
            "-filter_complex", f"[0:v]fps={fps},split[a][b];[a]scale=960:-2[big];[b]scale={W}:{H}[small]",
            "-map", "[big]", "-q:v", "5", "-update", "1", "-atomic_writing", "1", str(path("camera.jpg")),
            "-map", "[small]", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            while True:
                self.preview = await asyncio.wait_for(self.proc.stdout.readexactly(W * H * 3), 10)
                self.at = time.monotonic()
        except (asyncio.IncompleteReadError, asyncio.TimeoutError):
            why = b""
            if self.proc.returncode is None:
                self.proc.kill()
            why = (await self.proc.stderr.read()).decode(errors="replace").strip().splitlines()
            self.say("the camera did not open" + (f": {why[-1][:120]}" if why else ". Check Camera permission for the terminal app"))
        finally:
            self.preview = None
            if self.proc.returncode is None:
                self.proc.kill()
            path("camera.jpg").unlink(missing_ok=True)

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None

    async def restart(self) -> None:
        if self.on:
            await self.stop()
            await self.start()
