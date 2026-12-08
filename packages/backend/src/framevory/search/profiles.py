from sqlalchemy import exists, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.common.errors import ConflictError, NotFoundError
from framevory.config.schema import EmbeddingTaskConfig
from framevory.jobs.runner import PermanentJobError
from framevory.media.models import EmbeddingProfile


async def ensure_profile(
    db: AsyncSession, settings: EmbeddingTaskConfig, *, default: bool
) -> EmbeddingProfile:
    """Return the profile of a configuration; the default one becomes active if none is."""
    await db.execute(
        insert(EmbeddingProfile)
        .values(name=settings.profile, model=settings.model, dimensions=settings.dimensions)
        .on_conflict_do_nothing(index_elements=[EmbeddingProfile.name])
    )
    profile = await db.scalar(
        select(EmbeddingProfile).where(EmbeddingProfile.name == settings.profile)
    )
    if profile is None or (profile.model, profile.dimensions) != (
        settings.model,
        settings.dimensions,
    ):
        raise PermanentJobError("embedding_profile_mismatch")
    if default and not profile.active:
        others = exists().where(EmbeddingProfile.active)
        await db.execute(
            update(EmbeddingProfile)
            .where(EmbeddingProfile.id == profile.id, ~others)
            .values(active=True)
        )
        await db.refresh(profile)
    return profile


async def active_profile(db: AsyncSession) -> EmbeddingProfile | None:
    """Return the profile whose vectors search uses, if there is one."""
    profile: EmbeddingProfile | None = await db.scalar(
        select(EmbeddingProfile).where(EmbeddingProfile.active)
    )
    return profile


async def named_profile(db: AsyncSession, name: str) -> EmbeddingProfile | None:
    """Return the profile with this name, if it exists."""
    profile: EmbeddingProfile | None = await db.scalar(
        select(EmbeddingProfile).where(EmbeddingProfile.name == name)
    )
    return profile


async def activate_profile(db: AsyncSession, name: str) -> EmbeddingProfile:
    """Make one profile the active one in a single transaction."""
    profile = await db.scalar(
        select(EmbeddingProfile).where(EmbeddingProfile.name == name).with_for_update()
    )
    if profile is None:
        raise NotFoundError(f"The embedding profile {name} does not exist")
    if profile.active:
        raise ConflictError(f"The embedding profile {name} is already active")
    await db.execute(update(EmbeddingProfile).where(EmbeddingProfile.active).values(active=False))
    await db.flush()
    profile.active = True
    await db.flush()
    return profile
