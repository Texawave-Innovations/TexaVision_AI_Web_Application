"""Camera registry and credential models.
Keeps the SaaS camera database separate from cameras.yaml (which continues to work as-is).
Camera credentials are stored encrypted; plaintext passwords are NEVER persisted.
"""
from __future__ import annotations

import enum
import uuid
from typing import TYPE_CHECKING

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..core.database import Base
from .base import TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from .organization import Branch, Organization
    from .occupancy import Workstation


class CameraProtocol(str, enum.Enum):
    KP2P = "kp2p"
    RTSP = "rtsp"
    ONVIF = "onvif"
    HTTP = "http"
    USB = "usb"


class CameraStatus(str, enum.Enum):
    ONLINE = "online"
    OFFLINE = "offline"
    CONNECTING = "connecting"
    ERROR = "error"
    UNCONFIGURED = "unconfigured"


class CameraRegistry(UUIDMixin, TimestampMixin, Base):
    """SaaS camera record. Mirrors cameras.yaml entries but managed via the database.
    The yaml file is preserved and continues to drive the existing backend.
    """
    __tablename__ = "camera_registry"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("branches.id", ondelete="SET NULL"), nullable=True
    )

    # Identity
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(100), nullable=True)  # maps to cameras.yaml id
    # Bridge to a cameras.yaml camera (e.g. 'cam1'): the original KP2P/RTSP pipeline keeps the connection; the platform reads
    # its state and detections. Only a Super Admin can set it (never accepted from tenant API input). Unique across the platform.
    legacy_camera_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    __table_args__ = (Index("uq_camera_registry_legacy", "legacy_camera_id", unique=True,
                            postgresql_where=text("legacy_camera_id IS NOT NULL"), sqlite_where=text("legacy_camera_id IS NOT NULL")),)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    manufacturer: Mapped[str | None] = mapped_column(String(100), nullable=True)
    firmware: Mapped[str | None] = mapped_column(String(50), nullable=True)
    mac_address: Mapped[str | None] = mapped_column(String(17), nullable=True, index=True)
    serial_number: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Network
    host: Mapped[str | None] = mapped_column(String(253), nullable=True)  # IP or DNS name the server connects to
    last_known_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    rtsp_port: Mapped[int] = mapped_column(Integer, default=554, nullable=False)
    rtsp_path: Mapped[str] = mapped_column(String(255), default="/", nullable=False)
    onvif_port: Mapped[int] = mapped_column(Integer, default=80, nullable=False)
    protocol: Mapped[CameraProtocol] = mapped_column(Enum(CameraProtocol), default=CameraProtocol.RTSP, nullable=False)

    # Phase 4: device kind, NVR/DVR channel, RTSP over TLS, ONVIF/health bookkeeping
    device_type: Mapped[str] = mapped_column(String(10), default="camera", server_default="camera", nullable=False)  # camera|nvr|dvr
    channel: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    rtsp_tls: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)  # rtsps://
    stream_url_path: Mapped[str | None] = mapped_column(String(255), nullable=True)  # full path override incl. query
    onvif_profile_token: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)  # sanitized, never contains credentials
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)

    # Status
    status: Mapped[CameraStatus] = mapped_column(Enum(CameraStatus), default=CameraStatus.UNCONFIGURED, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    ai_detection_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Physical location
    location_description: Mapped[str | None] = mapped_column(Text, nullable=True)

    organization: Mapped["Organization"] = relationship("Organization", back_populates="cameras")
    branch: Mapped["Branch | None"] = relationship("Branch")
    credential: Mapped["CameraCredential | None"] = relationship(
        "CameraCredential", back_populates="camera", uselist=False, lazy="select",
        cascade="all, delete-orphan", passive_deletes=True
    )
    workstations: Mapped[list["Workstation"]] = relationship("Workstation", back_populates="camera", lazy="select")

    def __repr__(self) -> str:
        return f"<Camera {self.name} [{self.status.value}]>"


class CameraCredential(UUIDMixin, TimestampMixin, Base):
    """Hashed/encrypted camera credentials. Plaintext password is NEVER stored.
    For RTSP/ONVIF: username stored plaintext, password stored as hashed reference.
    For KP2P: device_id and hashed token only.
    """
    __tablename__ = "camera_credentials"

    camera_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("camera_registry.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Password hash only — never store plaintext
    password_hash: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # Phase 4: reversible Fernet ciphertext (cameras need the real password to authenticate). Never returned by any API.
    password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    # For KP2P P2P devices
    device_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Env prefix for existing cameras.yaml integration
    env_prefix: Mapped[str | None] = mapped_column(String(50), nullable=True)

    camera: Mapped["CameraRegistry"] = relationship("CameraRegistry", back_populates="credential")
