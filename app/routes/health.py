"""Liveness check used by docker compose and by anyone probing the service."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]


@router.get("/health")
async def read_health() -> HealthResponse:
    return HealthResponse(status="ok")
