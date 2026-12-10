from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from framevory.system.metrics import CONTENT_TYPE, render_metrics
from framevory_api.deps import Db, MetricsToken

router = APIRouter(tags=["metrics"])


@router.get("/metrics", response_class=PlainTextResponse)
async def metrics(token: MetricsToken, db: Db) -> PlainTextResponse:
    """Return instance totals for Prometheus; needs a service token with the metrics scope."""
    return PlainTextResponse(await render_metrics(db), media_type=CONTENT_TYPE)
