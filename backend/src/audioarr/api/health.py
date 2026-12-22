"""Unauthenticated liveness endpoint for the container healthcheck and monitoring."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from audioarr.api.deps import SessionDep

router = APIRouter(tags=["health"])


class Health(BaseModel):
    status: Literal["ok"]


@router.get("/healthz")
async def healthz(session: SessionDep) -> Health:
    # Fails with a 500 if the database is not usable, which is what the healthcheck should see.
    await session.execute(text("SELECT 1"))
    return Health(status="ok")
