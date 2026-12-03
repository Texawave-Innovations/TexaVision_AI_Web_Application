from fastapi import APIRouter

from .endpoints import audit, auth, cameras, employees, health, occupancy, organizations, roles, users

api_v1 = APIRouter(prefix="/api/v1")
for _r in (health.router, auth.router, users.router, roles.router, organizations.router, employees.router, audit.router, cameras.router, occupancy.router):
    api_v1.include_router(_r)
