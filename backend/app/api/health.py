from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.spicedb.client import check_spicedb_health

router = APIRouter(tags=["health"])


class ServiceStatus(BaseModel):
    ok: bool
    detail: str


class HealthResponse(BaseModel):
    status: str
    postgres: ServiceStatus
    spicedb: ServiceStatus


@router.get("/health", response_model=HealthResponse)
async def health_check(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> HealthResponse:
    try:
        await db.execute(text("SELECT 1"))
        pg_status = ServiceStatus(ok=True, detail="connected")
    except Exception as exc:  # noqa: BLE001
        pg_status = ServiceStatus(ok=False, detail=str(exc))

    spicedb_ok, spicedb_detail = await check_spicedb_health(request.app.state.spicedb)
    spicedb_status = ServiceStatus(ok=spicedb_ok, detail=spicedb_detail)

    overall = "ok" if (pg_status.ok and spicedb_status.ok) else "degraded"
    return HealthResponse(
        status=overall,
        postgres=pg_status,
        spicedb=spicedb_status,
    )
