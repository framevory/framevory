from collections.abc import AsyncIterator, Iterable, Iterator, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import PurePath
from uuid import UUID

import anyio
from fastapi.responses import StreamingResponse

from framevory.assets.models import Asset
from framevory.common.errors import DomainError
from framevory.common.ids import uuid7
from framevory.common.zip import ARCHIVE_TYPE, ZipBuffer, safe_name
from framevory.sources.models import Source
from framevory.storage.ports import SourceReader, started
from framevory_api.services import Services

NOT_INCLUDED = "not-included.txt"


def unique_names(names: Iterable[str]) -> Iterator[str]:
    """Yield safe file names; a number tells files with the same name apart."""
    used = {NOT_INCLUDED}
    for name in map(safe_name, names):
        path, number, result = PurePath(name), 1, name
        while result.casefold() in used:
            number += 1
            result = f"{path.stem} ({number}){path.suffix}"
        used.add(result.casefold())
        yield result


@asynccontextmanager
async def _open(
    services: Services, source: Source, slug: str
) -> AsyncIterator[SourceReader | None]:
    """Open the files of a source if it answers; close them also when the client goes away."""
    stack = AsyncExitStack()
    try:
        try:
            reader = await stack.enter_async_context(services.sources.open_reader(source, slug))
        except DomainError:
            yield None
        else:
            yield reader
    finally:
        with anyio.CancelScope(shield=True):
            await stack.aclose()


async def _originals(
    services: Services, slug: str, groups: Sequence[tuple[Source, Sequence[Asset]]]
) -> AsyncIterator[bytes]:
    """Yield a ZIP file of originals; a text file in it names those that could not be read."""
    archive = ZipBuffer()
    missing: list[str] = []
    names = unique_names(asset.name for _, assets in groups for asset in assets)
    for source, assets in groups:
        async with _open(services, source, slug) as reader:
            for asset in assets:
                name = next(names)
                if reader is None:
                    missing.append(name)
                    continue
                try:
                    chunks = await started(reader.open_stream(asset.external_id))
                except DomainError:
                    missing.append(name)
                    continue
                with archive.entry(name, asset.modified_at or asset.created_at) as member:
                    async for chunk in chunks:
                        member.write(chunk)
                        yield archive.take()
    if missing:
        with archive.entry(NOT_INCLUDED) as member:
            lines = ["Framevory could not read these files from their source:", *missing, ""]
            member.write("\n".join(lines).encode())
    archive.close()
    yield archive.take()


def stream_originals(
    services: Services,
    tenant_id: UUID,
    slug: str,
    groups: Sequence[tuple[Source, Sequence[Asset]]],
    headers: dict[str, str],
) -> StreamingResponse:
    """Send the originals of visible assets as one ZIP file and meter the bytes sent."""

    async def body() -> AsyncIterator[bytes]:
        sent = 0
        try:
            async for data in _originals(services, slug, groups):
                sent += len(data)
                yield data
        finally:
            with anyio.CancelScope(shield=True):
                await services.quotas.record_egress(
                    services.session_factory, tenant_id, sent, str(uuid7())
                )

    return StreamingResponse(body(), media_type=ARCHIVE_TYPE, headers=headers)
