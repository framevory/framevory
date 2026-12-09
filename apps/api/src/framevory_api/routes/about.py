from fastapi import APIRouter

from framevory import __version__
from framevory_api.deps import ServicesDep
from framevory_api.schemas import About

LICENSE = "AGPL-3.0-only"

router = APIRouter(tags=["about"])


@router.get("/about")
async def about(services: ServicesDep) -> About:
    """Report the instance name, version, license and source code address."""
    instance = services.config.instance
    source = instance.source_url
    return About(
        name=instance.name,
        version=__version__,
        license=LICENSE,
        source_url=str(source) if source else None,
    )
