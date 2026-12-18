import os

from fastapi import APIRouter

from framevory import __version__
from framevory_api.deps import ServicesDep
from framevory_api.schemas import About

LICENSE = "AGPL-3.0-only"
# Release images set this to the repository they were built from.
IMAGE_SOURCE = "FRAMEVORY_SOURCE_URL"

router = APIRouter(tags=["about"])


@router.get("/about")
async def about(services: ServicesDep) -> About:
    """Report the instance name, version, license and source code address."""
    instance = services.config.instance
    image_source = os.environ.get(IMAGE_SOURCE, "")
    if instance.source_url:
        source: str | None = str(instance.source_url)
    elif image_source.startswith(("https://", "http://")):
        source = image_source
    else:
        source = None
    return About(name=instance.name, version=__version__, license=LICENSE, source_url=source)
