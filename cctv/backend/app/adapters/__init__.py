from ..config import CameraConfig, Settings
from ..services.mediamtx import MediaMTX
from .base import AdapterError, CameraAdapter, State
from .kp2p import Kp2pAdapter
from .rtsp import RtspAdapter


def build_adapter(cfg: CameraConfig, mtx: MediaMTX) -> CameraAdapter:
    """Register new protocols here."""
    if cfg.protocol == "rtsp":
        return RtspAdapter(cfg, mtx)
    if cfg.protocol == "kp2p":
        return Kp2pAdapter(cfg, mtx, Settings())
    raise ValueError(f"Unknown protocol '{cfg.protocol}' for camera {cfg.id}")


__all__ = ["AdapterError", "CameraAdapter", "State", "build_adapter"]
