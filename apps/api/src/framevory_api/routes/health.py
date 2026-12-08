from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthStatus(BaseModel):
    """Liveness response."""

    status: Literal["ok"]


@router.get("/health")
async def health() -> HealthStatus:
    """Report that the API process is alive."""
    return HealthStatus(status="ok")
