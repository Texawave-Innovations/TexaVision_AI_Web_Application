"""FFmpeg publisher: raw H.264/H.265 Annex-B bytes in -> H.264 baseline -> RTSP publish into MediaMTX.

The camera itself has NO RTSP. RTSP here is only the internal hop FFmpeg -> MediaMTX; the browser
gets the stream over WebRTC (WHEP) from MediaMTX.
"""
from __future__ import annotations

import asyncio
import glob
import logging
import os
import shutil
from collections import deque

log = logging.getLogger("ffmpeg")


def find_ffmpeg() -> str:
    p = os.getenv("FFMPEG_PATH") or shutil.which("ffmpeg")
    if p:
        return p
    pattern = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "**", "ffmpeg.exe")
    hits = glob.glob(pattern, recursive=True)
    if hits:
        return hits[0]
    raise FileNotFoundError("ffmpeg not found (set FFMPEG_PATH in backend/.env)")


class FfmpegPublisher:
    def __init__(self, path: str, codec: str = "h264", rtsp_port: int = 8554):
        if codec not in ("h264", "hevc"):
            raise ValueError("codec must be 'h264' or 'hevc'")
        self.path, self.codec, self.rtsp_port = path, codec, rtsp_port
        self.proc: asyncio.subprocess.Process | None = None
        self._err: deque[str] = deque(maxlen=20)
        self._err_task: asyncio.Task | None = None

    async def start(self) -> None:
        cmd = [find_ffmpeg(), "-hide_banner", "-loglevel", "warning",
               "-fflags", "+genpts+nobuffer", "-flags", "low_delay",
               "-f", self.codec, "-i", "pipe:0",
               "-an", "-c:v", "libx264", "-profile:v", "baseline", "-pix_fmt", "yuv420p",
               "-preset", "ultrafast", "-tune", "zerolatency", "-g", "15", "-crf", "25",
               "-f", "rtsp", "-rtsp_transport", "tcp", f"rtsp://127.0.0.1:{self.rtsp_port}/{self.path}"]
        self.proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        self._err_task = asyncio.create_task(self._drain_stderr())

    async def _drain_stderr(self) -> None:
        assert self.proc and self.proc.stderr
        async for line in self.proc.stderr:
            self._err.append(line.decode(errors="replace").strip())

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    def last_errors(self) -> str:
        return " | ".join(self._err)

    async def write(self, data: bytes) -> None:
        if not self.running or not self.proc or not self.proc.stdin:
            raise BrokenPipeError("ffmpeg is not running")
        self.proc.stdin.write(data)
        await self.proc.stdin.drain()

    async def stop(self) -> None:
        if self.proc and self.proc.returncode is None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
                await asyncio.wait_for(self.proc.wait(), 3)
            except (asyncio.TimeoutError, OSError):
                self.proc.kill()
        if self._err_task:
            self._err_task.cancel()
        self.proc = None
