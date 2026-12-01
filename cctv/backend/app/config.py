"""Settings + camera registry loading. Secrets come from environment only."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")


@dataclass(frozen=True)
class CameraConfig:
    id: str
    name: str
    model: str
    device_id: str
    firmware: str
    mac: str
    last_known_ip: str | None
    protocol: str
    kp2p_port: int = 10000
    rtsp_port: int = 554
    rtsp_path: str = "/"
    credentials_env_prefix: str = ""

    def credentials(self) -> tuple[str, str] | None:
        """Read credentials from env at call time. Never log or return these to clients."""
        if not self.credentials_env_prefix:
            return None
        user = os.getenv(f"{self.credentials_env_prefix}_USER", "")
        pwd = os.getenv(f"{self.credentials_env_prefix}_PASSWORD", "")
        return (user, pwd) if user else None


@dataclass(frozen=True)
class Settings:
    mediamtx_api: str = field(default_factory=lambda: os.getenv("MEDIAMTX_API", "http://127.0.0.1:9997"))
    webrtc_port: int = field(default_factory=lambda: int(os.getenv("MEDIAMTX_WEBRTC_PORT", "8889")))
    rtsp_port: int = field(default_factory=lambda: int(os.getenv("MEDIAMTX_RTSP_PORT", "8554")))
    scan_subnet: str | None = field(default_factory=lambda: os.getenv("SCAN_SUBNET") or None)
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    cameras_file: Path = BACKEND_DIR / "config" / "cameras.yaml"


def normalize_mac(mac: str) -> str:
    return mac.strip().upper().replace("-", ":")


def load_cameras(path: Path) -> list[CameraConfig]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cams = []
    for c in raw.get("cameras", []):
        rtsp = c.get("rtsp") or {}
        cams.append(CameraConfig(
            id=c["id"], name=c["name"], model=c.get("model", ""), device_id=str(c.get("device_id", "")),
            firmware=str(c.get("firmware", "")), mac=normalize_mac(c["mac"]),
            last_known_ip=c.get("last_known_ip"), protocol=c.get("protocol", "kp2p"),
            kp2p_port=int(c.get("kp2p_port", 10000)), rtsp_port=int(rtsp.get("port", 554)),
            rtsp_path=rtsp.get("path", "/"), credentials_env_prefix=c.get("credentials_env_prefix", ""),
        ))
    ids = [c.id for c in cams]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate camera ids in cameras.yaml")
    return cams
