"""Import all models here so Alembic autogenerate sees them."""
from .base import TimestampMixin, UUIDMixin
from .auth import Role, User, AuditLog, PasswordResetToken, RefreshToken, RolePermission
from .organization import Organization, Branch, Department, Team, Employee
from .platform import SubscriptionPlan, Subscription, Payment
from .cameras import CameraRegistry, CameraCredential
from .occupancy import Workstation, Seat, OccupancyRecord, OccupancyEvent, OccupancyPolicy
from .notifications import NotificationTemplate, Notification, NotificationPreference, AlertRule

__all__ = [
    "TimestampMixin", "UUIDMixin",
    "Role", "User", "AuditLog", "PasswordResetToken", "RefreshToken", "RolePermission",
    "Organization", "Branch", "Department", "Team", "Employee",
    "SubscriptionPlan", "Subscription", "Payment",
    "CameraRegistry", "CameraCredential",
    "Workstation", "Seat", "OccupancyRecord", "OccupancyEvent", "OccupancyPolicy",
    "NotificationTemplate", "Notification", "NotificationPreference", "AlertRule",
]
