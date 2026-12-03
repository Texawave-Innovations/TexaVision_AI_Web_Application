from __future__ import annotations

from fastapi import APIRouter, Response

from ....core.database import check_db_connection
from ....schemas.common import DbHealth

router = APIRouter(tags=["health"])


@router.get("/health/db", response_model=DbHealth)
async def db_health(response: Response):
    result = await check_db_connection()
    if result["status"] != "ok":
        response.status_code = 503
        result["database"] = "unavailable"  # never leak driver errors / DSNs to clients
    return result
