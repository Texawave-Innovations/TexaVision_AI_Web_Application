"""Super Admin schemas (Phase 8): plans, subscriptions, usage."""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PlanBase(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    tier: Literal["trial", "starter", "professional", "enterprise"]
    max_cameras: int = Field(ge=0, le=100000)
    max_users: int = Field(ge=1, le=100000)
    max_branches: int = Field(ge=1, le=10000)
    price_monthly: float = Field(default=0, ge=0, le=10_000_000)
    price_annual: float = Field(default=0, ge=0, le=100_000_000)
    features: list[str] = Field(default_factory=list, max_length=50)
    is_active: bool = True
    trial_days: int = Field(default=14, ge=0, le=365)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name must not be blank")
        return v

    @field_validator("features")
    @classmethod
    def _features(cls, v: list[str]) -> list[str]:
        out = [f.strip() for f in v if f.strip()]
        if any(len(f) > 100 for f in out):
            raise ValueError("Each feature must be at most 100 characters")
        return out


class PlanCreate(PlanBase):
    pass


class PlanUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    tier: Literal["trial", "starter", "professional", "enterprise"] | None = None
    max_cameras: int | None = Field(default=None, ge=0, le=100000)
    max_users: int | None = Field(default=None, ge=1, le=100000)
    max_branches: int | None = Field(default=None, ge=1, le=10000)
    price_monthly: float | None = Field(default=None, ge=0, le=10_000_000)
    price_annual: float | None = Field(default=None, ge=0, le=100_000_000)
    features: list[str] | None = Field(default=None, max_length=50)
    is_active: bool | None = None
    trial_days: int | None = Field(default=None, ge=0, le=365)


class PlanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    tier: str
    max_cameras: int
    max_users: int
    max_branches: int
    price_monthly: float
    price_annual: float
    features: list[str]
    is_active: bool
    trial_days: int
    subscribers: int = 0

    @field_validator("tier", mode="before")
    @classmethod
    def _tier(cls, v):
        return getattr(v, "value", v)

    @field_validator("features", mode="before")
    @classmethod
    def _features(cls, v):
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except ValueError:
                return []
        return v or []

    @field_validator("price_monthly", "price_annual", mode="before")
    @classmethod
    def _price(cls, v):
        return float(v)


class SubscriptionAssign(BaseModel):
    plan_id: uuid.UUID
    status: Literal["trial", "active"] = "active"
    duration_days: int | None = Field(default=None, ge=1, le=3650, description="Active subscriptions: days until expiry (omit = no expiry)")
    notes: str | None = Field(default=None, max_length=1000)


class SubscriptionUpdate(BaseModel):
    status: Literal["active", "trial", "expired", "cancelled", "suspended"] | None = None
    expires_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=1000)


class SubscriptionRead(BaseModel):
    id: uuid.UUID
    plan_id: uuid.UUID
    plan_name: str
    status: str                   # effective status (an expired trial/active subscription is reported as "expired")
    stored_status: str
    started_at: datetime
    expires_at: datetime | None
    trial_ends_at: datetime | None
    cancelled_at: datetime | None
    notes: str | None


class SuspendBody(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class SubscriptionRenew(BaseModel):
    duration_days: int = Field(ge=1, le=3650)


OFFLINE_METHODS = ("bank_transfer", "cash", "cheque", "upi", "other")


class PaymentCreate(BaseModel):
    """A payment the operator RECEIVED outside the platform (no gateway exists). The operator is accountable: the actor is audited."""
    amount: float = Field(gt=0, le=100_000_000)
    currency: str = Field(default="USD", min_length=3, max_length=3, pattern="^[A-Za-z]{3}$")
    method: Literal["bank_transfer", "cash", "cheque", "upi", "other"]
    reference: str = Field(min_length=1, max_length=255)                  # bank reference / receipt number: required for the audit trail
    paid_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=1000)
    extend_days: int | None = Field(default=None, ge=1, le=3650)         # optionally renew the subscription for this payment


class PaymentRead(BaseModel):
    id: uuid.UUID
    subscription_id: uuid.UUID
    amount: float
    currency: str
    method: str
    reference: str | None
    paid_at: datetime | None
    notes: str | None
    recorded_at: datetime
