import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import ForbiddenError, NotFoundError
from app.core.tenant import effective_org_id, get_scoped, scoped
from app.models import (CameraCredential, CameraRegistry, Employee, Organization, Role, Seat, User,
                        Workstation, OccupancyEvent)
from app.models.occupancy import EventType
from app.models.notifications import Notification, NotificationChannel


async def _org(db, slug):
    o = Organization(name=slug.title(), slug=slug)
    db.add(o)
    await db.flush()
    return o


async def test_full_chain_and_defaults(db):
    org = await _org(db, "acme")
    cam = CameraRegistry(organization_id=org.id, name="Cam A")
    db.add(cam)
    await db.flush()
    ws = Workstation(organization_id=org.id, camera_id=cam.id, name="Desk 1")
    db.add(ws)
    await db.flush()
    emp = Employee(organization_id=org.id, employee_code="E1", full_name="Asha")
    db.add(emp)
    await db.flush()
    seat = Seat(organization_id=org.id, workstation_id=ws.id, label="S1", assigned_employee_id=emp.id)
    db.add(seat)
    await db.flush()
    ev = OccupancyEvent(organization_id=org.id, seat_id=seat.id, event_type=EventType.SEAT_EMPTY_START,
                        started_at=datetime.now(timezone.utc))
    db.add(ev)
    await db.commit()
    assert ev.is_open is True and seat.current_status.value == "unknown" and org.max_cameras == 5
    assert cam.created_at is not None


def test_camera_credential_has_no_plaintext_password_column():
    assert "password" not in CameraCredential.__table__.columns
    assert "password_hash" in CameraCredential.__table__.columns


async def test_unique_constraints(db):
    org = await _org(db, "one")
    db.add(Employee(organization_id=org.id, employee_code="E1", full_name="A"))
    await db.commit()
    db.add(Employee(organization_id=org.id, employee_code="E1", full_name="B"))
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()
    db.add(Organization(name="dup", slug="one"))
    with pytest.raises(IntegrityError):
        await db.commit()


async def test_tenant_isolation(db):
    a, b = await _org(db, "org-a"), await _org(db, "org-b")
    ca = CameraRegistry(organization_id=a.id, name="A cam")
    cb = CameraRegistry(organization_id=b.id, name="B cam")
    db.add_all([ca, cb])
    await db.commit()

    rows = (await db.execute(scoped(CameraRegistry, a.id))).scalars().all()
    assert [r.name for r in rows] == ["A cam"]
    assert (await get_scoped(db, CameraRegistry, a.id, ca.id)).id == ca.id
    with pytest.raises(NotFoundError):
        await get_scoped(db, CameraRegistry, a.id, cb.id)


def test_effective_org_id_rules():
    org1, org2 = uuid.uuid4(), uuid.uuid4()
    emp = User(email="e@x.io", hashed_password="x", full_name="E", role=Role.EMPLOYEE, organization_id=org1)
    assert effective_org_id(emp) == org1
    assert effective_org_id(emp, org1) == org1
    with pytest.raises(ForbiddenError):
        effective_org_id(emp, org2)
    sa = User(email="s@x.io", hashed_password="x", full_name="S", role=Role.SUPER_ADMIN)
    assert effective_org_id(sa, org2) == org2
    with pytest.raises(ForbiddenError):
        effective_org_id(sa)


async def test_notification_defaults(db):
    org = await _org(db, "n")
    u = User(email="n@x.io", hashed_password="h", full_name="N", organization_id=org.id)
    db.add(u)
    await db.flush()
    n = Notification(organization_id=org.id, user_id=u.id, channel=NotificationChannel.IN_APP, body="hi")
    db.add(n)
    await db.commit()
    assert n.status.value == "pending"
