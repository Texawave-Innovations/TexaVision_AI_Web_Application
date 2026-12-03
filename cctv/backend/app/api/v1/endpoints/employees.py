from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from ....core import audit
from ....core.deps import DbSession, OrgId, perm
from ....core.exceptions import ConflictError, NotFoundError, ValidationError
from ....core.tenant import get_scoped, save, scoped
from ....models.auth import User
from ....models.organization import Branch, Department, Employee, Team
from ....schemas.common import Page
from ....schemas.organizations import EmployeeCreate, EmployeeRead, EmployeeUpdate

router = APIRouter(prefix="/employees", tags=["employees"])


async def _validate_refs(db, org_id: uuid.UUID, data: dict, self_id: uuid.UUID | None = None) -> None:
    for field, model, label in (("branch_id", Branch, "Branch"), ("department_id", Department, "Department"),
                                ("team_id", Team, "Team"), ("user_id", User, "User")):
        ref = data.get(field)
        if ref is None:
            continue
        try:
            await get_scoped(db, model, org_id, ref)
        except NotFoundError:
            raise ValidationError(f"{label} does not belong to this organization")
    if data.get("user_id") is not None:
        q = select(Employee.id).where(Employee.user_id == data["user_id"])
        if self_id:
            q = q.where(Employee.id != self_id)
        if (await db.execute(q)).first():
            raise ConflictError("That user is already linked to another employee")


@router.get("", response_model=Page[EmployeeRead])
async def list_employees(db: DbSession, org_id: OrgId, _: User = perm("employees.read"),
                         department_id: uuid.UUID | None = None, team_id: uuid.UUID | None = None,
                         branch_id: uuid.UUID | None = None, is_active: bool | None = None,
                         q: str | None = Query(None, max_length=100),
                         limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    stmt = scoped(Employee, org_id)
    for col, val in ((Employee.department_id, department_id), (Employee.team_id, team_id),
                     (Employee.branch_id, branch_id), (Employee.is_active, is_active)):
        if val is not None:
            stmt = stmt.where(col == val)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Employee.full_name.ilike(like), Employee.employee_code.ilike(like)))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(Employee.full_name).limit(limit).offset(offset))).scalars().all()
    return Page[EmployeeRead](items=[EmployeeRead.model_validate(r) for r in rows], total=total)


@router.post("", response_model=EmployeeRead, status_code=201)
async def create_employee(body: EmployeeCreate, request: Request, db: DbSession, org_id: OrgId,
                          actor: User = perm("employees.manage")):
    data = body.model_dump()
    await _validate_refs(db, org_id, data)
    emp = Employee(organization_id=org_id, **data)
    db.add(emp)
    try:
        await db.flush()
    except IntegrityError as e:
        raise ConflictError("Employee code already exists in this organization") from e
    audit.record(db, action="employee.create", user=actor, org_id=org_id, resource_type="employee", resource_id=emp.id,
                 request=request)
    return emp


@router.get("/{employee_id}", response_model=EmployeeRead)
async def get_employee(employee_id: uuid.UUID, db: DbSession, org_id: OrgId, _: User = perm("employees.read")):
    return await get_scoped(db, Employee, org_id, employee_id)


@router.patch("/{employee_id}", response_model=EmployeeRead)
async def update_employee(employee_id: uuid.UUID, body: EmployeeUpdate, request: Request, db: DbSession, org_id: OrgId,
                          actor: User = perm("employees.manage")):
    emp = await get_scoped(db, Employee, org_id, employee_id)
    data = body.model_dump(exclude_unset=True)
    await _validate_refs(db, org_id, data, self_id=emp.id)
    for k, v in data.items():
        setattr(emp, k, v)
    try:
        await db.flush()
    except IntegrityError as e:
        raise ConflictError("Employee code already exists in this organization") from e
    audit.record(db, action="employee.update", user=actor, org_id=org_id, resource_type="employee", resource_id=emp.id,
                 detail=",".join(sorted(data)), request=request)
    await save(db, emp)
    return emp


@router.delete("/{employee_id}", status_code=204)
async def deactivate_employee(employee_id: uuid.UUID, request: Request, db: DbSession, org_id: OrgId,
                              actor: User = perm("employees.manage")):
    """Soft delete: the record (and its seat/occupancy history) is kept, but marked inactive."""
    emp = await get_scoped(db, Employee, org_id, employee_id)
    emp.is_active = False
    audit.record(db, action="employee.deactivate", user=actor, org_id=org_id, resource_type="employee",
                 resource_id=emp.id, request=request)
    return Response(status_code=204)
