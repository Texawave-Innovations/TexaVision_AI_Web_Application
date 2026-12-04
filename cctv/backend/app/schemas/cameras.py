from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .common import ORMModel

Protocol = Literal["rtsp", "onvif"]
DeviceType = Literal["camera", "nvr", "dvr"]


class _Conn(BaseModel):
    host: str = Field(min_length=1, max_length=253)
    protocol: Protocol = "rtsp"
    manufacturer: str | None = Field(None, max_length=100)
    device_type: DeviceType = "camera"
    channel: int = Field(1, ge=1, le=256)
    rtsp_port: int = Field(554, ge=1, le=65535)
    rtsp_tls: bool = False
    rtsp_path: str = Field("/", max_length=255)
    stream_url_path: str | None = Field(None, max_length=255)
    onvif_port: int = Field(80, ge=1, le=65535)
    onvif_profile_token: str | None = Field(None, max_length=100)

    @field_validator("host")
    @classmethod
    def _host(cls, v: str) -> str:
        return v.strip()

    @field_validator("rtsp_path", "stream_url_path")
    @classmethod
    def _path(cls, v: str | None) -> str | None:
        if v and not v.startswith("/"):
            raise ValueError("path must start with '/'")
        return v


class CameraCreate(_Conn):
    name: str = Field(min_length=1, max_length=255)
    username: str | None = Field(None, max_length=255)
    password: str | None = Field(None, max_length=255, repr=False)
    branch_id: uuid.UUID | None = None
    mac_address: str | None = Field(None, max_length=17)
    model: str | None = Field(None, max_length=100)
    location_description: str | None = None
    ai_detection_enabled: bool = False


class CameraUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    host: str | None = Field(None, min_length=1, max_length=253)
    manufacturer: str | None = Field(None, max_length=100)
    device_type: DeviceType | None = None
    channel: int | None = Field(None, ge=1, le=256)
    rtsp_port: int | None = Field(None, ge=1, le=65535)
    rtsp_tls: bool | None = None
    rtsp_path: str | None = Field(None, max_length=255)
    stream_url_path: str | None = Field(None, max_length=255)
    onvif_port: int | None = Field(None, ge=1, le=65535)
    onvif_profile_token: str | None = Field(None, max_length=100)
    username: str | None = Field(None, max_length=255)
    password: str | None = Field(None, max_length=255, repr=False)   # write-only; rotates the stored credential
    branch_id: uuid.UUID | None = None
    location_description: str | None = None
    is_active: bool | None = None


class ConnectionTest(_Conn):
    username: str | None = Field(None, max_length=255)
    password: str | None = Field(None, max_length=255, repr=False)


class DiscoverRequest(BaseModel):
    timeout_seconds: float = Field(3.0, ge=1.0, le=10.0)


class CameraRuntimeInfo(BaseModel):
    state: str
    message: str
    since: str | None = None


class CameraRead(ORMModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    branch_id: uuid.UUID | None
    name: str
    host: str | None
    protocol: str
    manufacturer: str | None
    model: str | None
    device_type: str
    channel: int
    rtsp_port: int
    rtsp_tls: bool
    rtsp_path: str
    stream_url_path: str | None
    onvif_port: int
    onvif_profile_token: str | None
    mac_address: str | None
    location_description: str | None
    status: str
    is_active: bool
    ai_detection_enabled: bool
    last_checked_at: datetime | None
    last_seen_at: datetime | None
    last_error: str | None
    consecutive_failures: int
    username: str | None = None
    has_credentials: bool = False      # the password itself is never returned
    legacy_camera_id: str | None = None   # set when this camera is a bridge to a cameras.yaml camera (Super Admin only)
    runtime: CameraRuntimeInfo | None = None
    created_at: datetime
    updated_at: datetime
