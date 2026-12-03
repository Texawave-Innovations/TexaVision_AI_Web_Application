from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from .common import ORMModel


class Roi(BaseModel):
    """Seat region inside the camera frame, normalized 0-1 (same coordinates the live overlay uses)."""
    x1: float = Field(ge=0, le=1)
    y1: float = Field(ge=0, le=1)
    x2: float = Field(ge=0, le=1)
    y2: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _ordered(self):
        if not (self.x1 < self.x2 and self.y1 < self.y2):
            raise ValueError("region must satisfy x1 < x2 and y1 < y2")
        if (self.x2 - self.x1) < 0.01 or (self.y2 - self.y1) < 0.01:
            raise ValueError("region is too small")
        return self


class WorkstationBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(None, max_length=2000)
    camera_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    is_active: bool = True


class WorkstationCreate(WorkstationBase):
    pass


class WorkstationUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = Field(None, max_length=2000)
    camera_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    is_active: bool | None = None


class WorkstationRead(ORMModel):
    id: uuid.UUID
    name: str
    description: str | None
    camera_id: uuid.UUID | None
    branch_id: uuid.UUID | None
    department_id: uuid.UUID | None
    team_id: uuid.UUID | None
    is_active: bool
    seat_count: int = 0


class SeatCreate(BaseModel):
    workstation_id: uuid.UUID
    label: str = Field(min_length=1, max_length=100)
    assigned_employee_id: uuid.UUID | None = None
    roi: Roi | None = None
    is_active: bool = True


class SeatUpdate(BaseModel):
    label: str | None = Field(None, min_length=1, max_length=100)
    assigned_employee_id: uuid.UUID | None = None
    roi: Roi | None = None          # send explicit null to clear the region (seat stops being monitored)
    is_active: bool | None = None


class SeatRead(BaseModel):
    id: uuid.UUID
    workstation_id: uuid.UUID
    label: str
    assigned_employee_id: uuid.UUID | None
    current_status: str
    status_since: datetime | None
    is_active: bool
    roi: Roi | None


class EventRead(BaseModel):
    id: uuid.UUID
    seat_id: uuid.UUID
    seat_label: str | None
    workstation_name: str | None
    camera_id: uuid.UUID | None
    event_type: str
    started_at: datetime
    confirmed_at: datetime | None
    ended_at: datetime | None
    duration_seconds: int | None
    is_open: bool
    end_reason: str | None
    reopen_count: int
    has_snapshot: bool
    notified_at: datetime | None


class PolicyBase(BaseModel):
    confirm_seconds: float = Field(5.0, ge=1, le=600)
    min_observations: int = Field(3, ge=1, le=100)
    pending_grace_seconds: float = Field(2.0, ge=0, le=60)
    return_debounce_seconds: float = Field(2.0, ge=0, le=300)
    merge_window_seconds: float = Field(10.0, ge=0, le=600)
    stale_seconds: float = Field(3.0, gt=0, le=60)
    lost_close_seconds: float = Field(30.0, gt=0, le=3600)
    min_conf_empty: float = Field(0.5, gt=0, le=1)
    min_conf_occupied: float = Field(0.35, gt=0, le=1)
    notify_roles: str = Field("company_admin,manager", max_length=255)

    @model_validator(mode="after")
    def _consistent(self):
        if self.pending_grace_seconds > self.stale_seconds:
            raise ValueError("pending_grace_seconds must be <= stale_seconds")
        return self
