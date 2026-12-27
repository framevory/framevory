from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.ai.gateway import AiGateway
from framevory.ai.instance import Origin
from framevory.ai.registry import AiTask
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.errors import ConflictError, NotFoundError
from framevory.config.schema import SearchConfig
from framevory.search.methods import SearchMethod
from framevory.search.models import StoredSearchSettings

SETTINGS_ID = 1
SETTINGS_LOCK_KEY = 7_270_008  # arbitrary advisory lock id reserved for search settings changes


@dataclass(frozen=True)
class SearchSettings:
    """How search finds files by meaning and how many files the model compares."""

    method: SearchMethod
    compared_files: int
    origin: Origin


@dataclass(frozen=True)
class SearchSettingsView:
    """The settings with what decides whether they fit the instance."""

    settings: SearchSettings
    editable: bool
    embeddings_ready: bool
    ai_ready: bool
    largest_library: int


class SearchSettingsLoader:
    """Read the search settings: what an admin stored replaces the configuration file."""

    def __init__(self, config: SearchConfig, *, editable: bool) -> None:
        self._configured = SearchSettings(
            config.method, config.matching.max_candidates, Origin.CONFIG
        )
        self.editable = editable

    async def read(self, db: AsyncSession) -> SearchSettings:
        """Return the settings that apply now."""
        stored = await db.get(StoredSearchSettings, SETTINGS_ID) if self.editable else None
        if stored is None:
            return self._configured
        return SearchSettings(SearchMethod(stored.method), stored.compared_files, Origin.DATABASE)


class SearchSettingsEditor:
    """Let instance admins select the search method."""

    def __init__(
        self, loader: SearchSettingsLoader, gateway: AiGateway, audit: AuditLog, *, embeddings: bool
    ) -> None:
        self._loader = loader
        self._gateway = gateway
        self._audit = audit
        self._embeddings = embeddings

    async def view(self, db: AsyncSession) -> SearchSettingsView:
        """Describe the settings, the models that exist and the size of the largest library."""
        largest = await db.scalar(text("SELECT largest_library()"))
        return SearchSettingsView(
            settings=await self._loader.read(db),
            editable=self._loader.editable,
            embeddings_ready=self._embeddings,
            ai_ready=await self._gateway.available(None, AiTask.ASSISTANT),
            largest_library=int(largest or 0),
        )

    async def set(
        self, db: AsyncSession, actor_id: UUID, method: SearchMethod, compared_files: int
    ) -> None:
        """Store the settings; a method with one model needs that model."""
        await self._begin(db)
        if method is SearchMethod.EMBEDDINGS and not self._embeddings:
            raise ConflictError("No embedding model is configured", code="search_model_missing")
        if method is SearchMethod.AI and not await self._gateway.available(None, AiTask.ASSISTANT):
            raise ConflictError("No assistant model is configured", code="search_model_missing")
        stored = await db.get(StoredSearchSettings, SETTINGS_ID)
        if stored is None:
            stored = StoredSearchSettings(id=SETTINGS_ID)
            db.add(stored)
        stored.method = method.value
        stored.compared_files = compared_files
        stored.updated_by = actor_id
        await db.flush()
        await self._record(
            db,
            actor_id,
            "search.settings.set",
            method=method.value,
            compared_files=str(compared_files),
        )

    async def delete(self, db: AsyncSession, actor_id: UUID) -> None:
        """Return to the settings of the configuration file."""
        await self._begin(db)
        stored = await db.get(StoredSearchSettings, SETTINGS_ID)
        if stored is None:
            raise NotFoundError("The search settings are not stored")
        await db.delete(stored)
        await db.flush()
        await self._record(db, actor_id, "search.settings.delete")

    async def _begin(self, db: AsyncSession) -> None:
        """Refuse changes of locked settings, then serialize the others."""
        if not self._loader.editable:
            raise ConflictError(
                "The configuration file locks the AI settings", code="ai_settings_locked"
            )
        await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": SETTINGS_LOCK_KEY})

    async def _record(self, db: AsyncSession, actor_id: UUID, action: str, **details: str) -> None:
        """Audit a change."""
        await self._audit.record(
            db,
            AuditEntry(
                action=action,
                result=AuditResult.SUCCESS,
                actor_user_id=actor_id,
                target_type="search_settings",
                target_id="instance",
                details=details,
            ),
        )
