"""Adapter contract. One adapter instance per camera; protocols are never assumed identical."""
from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum


class State(str, Enum):
    CONNECTING = "CONNECTING"
    LIVE = "LIVE"
    OFFLINE = "OFFLINE"
    ERROR = "ERROR"
    NOT_CONFIGURED = "NOT_CONFIGURED"


class AdapterError(Exception):
    """Raised by adapters. `state` says how the dashboard should show the camera.
    Messages must never contain credentials."""

    def __init__(self, state: State, message: str):
        super().__init__(message)
        self.state, self.message = state, message


class CameraAdapter(ABC):
    @abstractmethod
    async def start(self, ip: str) -> None:
        """Begin publishing this camera into MediaMTX. Must raise AdapterError on failure."""

    @abstractmethod
    async def is_alive(self) -> bool:
        """True while video is actually flowing into MediaMTX."""

    @abstractmethod
    async def stop(self) -> None:
        """Release resources."""
