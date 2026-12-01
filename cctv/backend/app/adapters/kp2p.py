"""KP2P adapter (Jooan / True Cloud, TCP 10000).

Uses the capture-derived protocol client ported from the camera-live project (kp2p_protocol.py).
Pipeline: camera --KP2P--> raw H.264/H.265 -> FFmpeg (H.264 baseline) -> rtsp://127.0.0.1:8554/<id>
-> MediaMTX -> WebRTC in the browser.

Credentials come from backend/.env (never logged):
  CAMn_USER, CAMn_PASSWORD
  CAMn_PASSWORD_FORMAT = plain (default; MD5 of password is sent) | digest (32-hex saved credential)
  CAMn_CHANNEL (default 0), CAMn_STREAM (default 1)
Optional: FFMPEG_PATH to override FFmpeg discovery.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

from ..camera_discovery import tcp_probe
from ..config import CameraConfig, Settings
from ..services.detector import DETECTOR
from ..services.mediamtx import MediaMTX
from .base import AdapterError, CameraAdapter, State
from .kp2p_protocol import Camera

log = logging.getLogger("adapter.kp2p")


def find_ffmpeg() -> str | None:
    cands = [os.environ.get("FFMPEG_PATH", ""), shutil.which("ffmpeg") or ""]
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if local.is_dir():
        cands += [str(p) for p in local.glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe")]
    cands += [str(p) for p in (Path(__file__).resolve().parents[4] / "camera-live" / "vendor").glob("**/ffmpeg*.exe")]
    return next((c for c in cands if c and Path(c).is_file()), None)


class Kp2pAdapter(CameraAdapter):
    def __init__(self, cfg: CameraConfig, mtx: MediaMTX, settings: Settings):
        self.cfg, self.mtx, self.settings = cfg, mtx, settings
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self._camera: Camera | None = None
        self._error: str | None = None
        self._last_video = 0.0

    # ---- worker (blocking, runs in its own thread) -------------------------------------
    def _run(self, ip: str, user: str, password: str, fmt: str, channel: int, stream: int, ffmpeg: str) -> None:
        proc = cam = None
        try:
            cam = Camera(ip, self.cfg.kp2p_port)
            self._camera = cam
            cam.connect(user, password, channel, stream, fmt)
            started = time.monotonic()
            while not self._stop.is_set():
                frame = cam.next_video()
                if not frame or frame["channel"] != channel:
                    if time.monotonic() - (self._last_video or started) > 30:
                        raise TimeoutError("No video received for 30 seconds")
                    continue
                self._last_video = time.monotonic()
                if proc is None:
                    if not frame["key"]:
                        if time.monotonic() - started > 45:
                            raise TimeoutError("No keyframe received within 45 seconds")
                        continue
                    proc = self._launch_ffmpeg(ffmpeg, frame["codec"])
                if proc.poll() is not None:
                    raise RuntimeError("FFmpeg stopped")
                data = memoryview(frame["payload"])
                while data:
                    n = proc.stdin.write(data)
                    if not n:
                        raise BrokenPipeError("FFmpeg input closed")
                    data = data[n:]
        except PermissionError:
            self._error = "Camera login rejected. Check CAM_USER/CAM_PASSWORD and CAM_PASSWORD_FORMAT in backend/.env."
        except (TimeoutError, socket.timeout):
            self._error = "Camera logged in but sent no video / stopped responding."
        except Exception as e:
            if not self._stop.is_set():
                self._error = f"{type(e).__name__}: {str(e)[:150]}"
        finally:
            if cam:
                cam.close()
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()
            self._last_video = 0.0

    def _launch_ffmpeg(self, ffmpeg: str, codec: str) -> subprocess.Popen:
        # Low-latency: no input buffering/probing, no fps filter (it queues frames), pass frames through
        # as they arrive, stamp with wall clock, flush every packet, 1-slice-thread encode, no lookahead.
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error",
               "-fflags", "nobuffer+discardcorrupt", "-flags", "low_delay", "-use_wallclock_as_timestamps", "1",
               "-f", "hevc" if codec == "H265" else "h264", "-probesize", "32768", "-analyzeduration", "0", "-i", "pipe:0",
               "-an", "-fps_mode", "passthrough", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
               "-c:v", "libx264", "-profile:v", "baseline", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
               "-tune", "zerolatency", "-bf", "0", "-refs", "1", "-rc-lookahead", "0", "-threads", "2",
               "-g", "15", "-keyint_min", "15", "-sc_threshold", "0", "-crf", "25",
               "-flush_packets", "1", "-muxdelay", "0", "-muxpreload", "0",
               "-f", "rtsp", "-rtsp_transport", "tcp", f"rtsp://127.0.0.1:{self.settings.rtsp_port}/{self.cfg.id}",
               # second output: small JPEG frames (5/s) for the AI detector; independent of browser video
               "-map", "0:v:0", "-an", "-vf", "fps=5,scale=960:-2", "-c:v", "mjpeg", "-q:v", "5",
               "-f", "image2pipe", "pipe:1"]
        self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), bufsize=0)
        threading.Thread(target=self._read_jpegs, args=(self._proc,), daemon=True).start()
        return self._proc

    def _read_jpegs(self, p: subprocess.Popen) -> None:
        buf = bytearray()
        while True:
            chunk = p.stdout.read(16384)
            if not chunk:
                break
            buf.extend(chunk)
            while True:
                s = buf.find(b"\xff\xd8")
                e = buf.find(b"\xff\xd9", max(s + 2, 0))
                if s < 0:
                    del buf[:-2]
                    break
                if e < 0:
                    del buf[:s]
                    break
                DETECTOR.submit(self.cfg.id, bytes(buf[s:e + 2]))
                del buf[:e + 2]
            if len(buf) > 8 * 1024 * 1024:
                buf.clear()
        DETECTOR.clear(self.cfg.id)

    # ---- adapter contract ---------------------------------------------------------------
    async def start(self, ip: str) -> None:
        if not await tcp_probe(ip, self.cfg.kp2p_port):
            raise AdapterError(State.OFFLINE, f"Camera found at {ip} but TCP {self.cfg.kp2p_port} is not accepting connections.")
        creds = self.cfg.credentials()
        if not creds:
            raise AdapterError(State.NOT_CONFIGURED, f"No credentials: set {self.cfg.credentials_env_prefix}_USER / _PASSWORD in backend/.env")
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise AdapterError(State.ERROR, "FFmpeg not found. Install it or set FFMPEG_PATH in backend/.env.")
        p = self.cfg.credentials_env_prefix
        fmt = os.getenv(f"{p}_PASSWORD_FORMAT", "plain")
        channel, stream = int(os.getenv(f"{p}_CHANNEL", "0")), int(os.getenv(f"{p}_STREAM", "1"))
        await self.stop()
        self._stop = threading.Event()
        self._error = None
        self._thread = threading.Thread(target=self._run, args=(ip, creds[0], creds[1], fmt, channel, stream, ffmpeg),
                                        daemon=True, name=f"kp2p-{self.cfg.id}")
        self._thread.start()
        for _ in range(60):  # login + wait for first keyframe
            if self._error:
                raise AdapterError(State.ERROR, self._error)
            if await self.mtx.path_ready(self.cfg.id):
                log.info("%s KP2P stream is ready", self.cfg.id)
                return
            await asyncio.sleep(1)
        await self.stop()
        raise AdapterError(State.ERROR, self._error or "Camera connected but no video reached MediaMTX within 60 s.")

    async def is_alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._error and await self.mtx.path_ready(self.cfg.id))

    async def stop(self) -> None:
        self._stop.set()
        if self._camera:
            self._camera.close()
        t = self._thread
        if t and t.is_alive():
            await asyncio.get_running_loop().run_in_executor(None, t.join, 10)
        self._thread = self._camera = self._proc = None
