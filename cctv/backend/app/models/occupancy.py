"""Workstation, Seat, OccupancyRecord, OccupancyEvent models.
Implements the seat occupancy workflow: detect → confirm → timer → event → history.
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, DateTime, Enum, Float, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..core.database import Base
from .base import TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from .cameras import CameraRegistry
    from .organization import Branch, Department


class SeatStatus(str, enum.Enum):
    OCCUPIED = "occupied"
    EMPTY = "empty"
    UNKNOWN = "unknown"


class EventType(str, enum.Enum):
    SEAT_EMPTY_START = "seat_empty_start"
    SEAT_EMPTY_END = "seat_empty_end"
    SEAT_OCCUPIED = "seat_occupied"
    CAMERA_OFFLINE = "camera_offline"
    CAMERA_ONLINE = "camera_online"
    DETECTION_ALERT = "detection_alert"


class Workstation(UUIDMixin, TimestampMixin, Base):
    """Physical workstation/desk monitored by a camera."""
    __tablename__ = "workstations"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("branches.id", ondelete="SET NULL"), nullable=True
    )
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True
    )
    camera_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("camera_registry.id", ondelete="SET NULL"), nullable=True
    )
    # Phase 5: the team that owns this workstation (camera -> branch/department/team -> workstation -> seat)
    team_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("teams.id", ondelete="SET NULL"), nullable=True
    )

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Bounding box within camera frame (normalized 0-1) for this workstation
    bbox_x1: Mapped[float | None] = mapped_column(Float, nullable=True)
    bbox_y1: Mapped[float | None] = mapped_column(Float, nullable=True)
    bbox_x2: Mapped[float | None] = mapped_column(Float, nullable=True)
    bbox_y2: Mapped[float | None] = mapped_column(Float, nullable=True)

    camera: Mapped["CameraRegistry | None"] = relationship("CameraRegistry", back_populates="workstations")
    seats: Mapped[list["Seat"]] = relationship(
        "Seat", back_populates="workstation", lazy="select", cascade="all, delete-orphan", passive_deletes=True
    )


class Seat(UUIDMixin, TimestampMixin, Base):
    """Individual seat within a workstation. Linked to an employee."""
    __tablename__ = "seats"

    workstation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workstations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )

    label: Mapped[str] = mapped_column(String(100), nullable=False)
    # Employee reference (employees table) — nullable because seats can be unassigned
    assigned_employee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), nullable=True
    )
    current_status: Mapped[SeatStatus] = mapped_column(
        Enum(SeatStatus), default=SeatStatus.UNKNOWN, nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Phase 5: the seat's region inside the camera frame (normalized 0-1). Detections are matched to seats by this ROI.
    roi_x1: Mapped[float | None] = mapped_column(Float, nullable=True)
    roi_y1: Mapped[float | None] = mapped_column(Float, nullable=True)
    roi_x2: Mapped[float | None] = mapped_column(Float, nullable=True)
    roi_y2: Mapped[float | None] = mapped_column(Float, nullable=True)
    status_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "(roi_x1 IS NULL AND roi_y1 IS NULL AND roi_x2 IS NULL AND roi_y2 IS NULL) OR "
            "(roi_x1 IS NOT NULL AND roi_y1 IS NOT NULL AND roi_x2 IS NOT NULL AND roi_y2 IS NOT NULL AND "
            "roi_x1 >= 0 AND roi_y1 >= 0 AND roi_x2 <= 1 AND roi_y2 <= 1 AND roi_x1 < roi_x2 AND roi_y1 < roi_y2)",
            name="ck_seats_roi_valid",
        ),
    )

    workstation: Mapped["Workstation"] = relationship("Workstation", back_populates="seats")
    occupancy_records: Mapped[list["OccupancyRecord"]] = relationship(
        "OccupancyRecord", back_populates="seat", lazy="select", cascade="all, delete-orphan", passive_deletes=True
    )
    events: Mapped[list["OccupancyEvent"]] = relationship(
        "OccupancyEvent", back_populates="seat", lazy="select", cascade="all, delete-orphan", passive_deletes=True
    )


class OccupancyRecord(UUIDMixin, Base):
    """Continuous time-series record of seat state changes (written by the AI worker)."""
    __tablename__ = "occupancy_records"

    seat_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seats.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    camera_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("camera_registry.id", ondelete="SET NULL"), nullable=True
    )

    status: Mapped[SeatStatus] = mapped_column(Enum(SeatStatus), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    snapshot_path: Mapped[str | None] = mapped_column(String(512), nullable=True)

    __table_args__ = (Index("ix_occupancy_records_seat_detected", "seat_id", "detected_at"),)

    seat: Mapped["Seat"] = relationship("Seat", back_populates="occupancy_records")


class OccupancyEvent(UUIDMixin, TimestampMixin, Base):
    """High-level event: a seat was empty for N seconds, etc.
    Implements the 5-second confirmation + timer workflow.
    """
    __tablename__ = "occupancy_events"

    seat_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seats.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )

    event_type: Mapped[EventType] = mapped_column(Enum(EventType), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)

    snapshot_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Phase 5. started_at = first EMPTY observation of the verified run; confirmed_at = when the 5 s verification
    # completed (the vacancy timer starts here); duration_seconds = ended_at - confirmed_at.
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    camera_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("camera_registry.id", ondelete="SET NULL"), nullable=True
    )
    end_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)  # returned | observation_lost | seat_removed
    confidence_avg: Mapped[float | None] = mapped_column(Float, nullable=True)
    reopen_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # Database-level guarantee: at most ONE open vacancy event per seat, whatever the application does.
        Index("uq_occupancy_one_open_vacancy_per_seat", "seat_id", unique=True,
              postgresql_where=text("is_open AND event_type = 'SEAT_EMPTY_START'"),
              sqlite_where=text("is_open AND event_type = 'SEAT_EMPTY_START'")),
        CheckConstraint("end_reason IS NULL OR end_reason IN ('returned', 'observation_lost', 'seat_removed')",
                        name="ck_occupancy_events_end_reason"),
        Index("ix_occupancy_events_org_started", "organization_id", "started_at"),
    )

    seat: Mapped["Seat"] = relationship("Seat", back_populates="events")


class OccupancyPolicy(UUIDMixin, TimestampMixin, Base):
    """Per-organization verification thresholds. Missing row = built-in defaults (5 s confirmation, etc.)."""
    __tablename__ = "occupancy_policies"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    confirm_seconds: Mapped[float] = mapped_column(Float, default=5.0, server_default="5", nullable=False)
    min_observations: Mapped[int] = mapped_column(Integer, default=3, server_default="3", nullable=False)
    pending_grace_seconds: Mapped[float] = mapped_column(Float, default=2.0, server_default="2", nullable=False)
    return_debounce_seconds: Mapped[float] = mapped_column(Float, default=2.0, server_default="2", nullable=False)
    merge_window_seconds: Mapped[float] = mapped_column(Float, default=10.0, server_default="10", nullable=False)
    stale_seconds: Mapped[float] = mapped_column(Float, default=3.0, server_default="3", nullable=False)
    lost_close_seconds: Mapped[float] = mapped_column(Float, default=30.0, server_default="30", nullable=False)
    min_conf_empty: Mapped[float] = mapped_column(Float, default=0.5, server_default="0.5", nullable=False)
    min_conf_occupied: Mapped[float] = mapped_column(Float, default=0.35, server_default="0.35", nullable=False)
    notify_roles: Mapped[str] = mapped_column(
        String(255), default="company_admin,manager", server_default="company_admin,manager", nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "confirm_seconds >= 1 AND confirm_seconds <= 600 AND min_observations >= 1 AND "
            "pending_grace_seconds >= 0 AND pending_grace_seconds <= stale_seconds AND stale_seconds > 0 AND "
            "return_debounce_seconds >= 0 AND merge_window_seconds >= 0 AND lost_close_seconds > 0 AND "
            "min_conf_empty > 0 AND min_conf_empty <= 1 AND min_conf_occupied > 0 AND min_conf_occupied <= 1",
            name="ck_occupancy_policies_valid",
        ),
    )
