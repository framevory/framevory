from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.assets.access import asset_visible
from framevory.assets.models import Asset, AssetStatus
from framevory.assets.service import AssetService
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.errors import ConflictError, NotFoundError, PermissionDeniedError
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role
from framevory.orgs.policies import PolicyService
from framevory.people.models import AssetPerson, Person

HIDDEN_STATUSES = (AssetStatus.DELETED, AssetStatus.MISSING)


@dataclass(frozen=True)
class PersonSummary:
    """A person with the number of tagged assets the member may see."""

    person: Person
    asset_count: int


class PeopleService:
    """Manual people tags; nothing is ever matched or suggested from appearance."""

    def __init__(self, assets: AssetService, policies: PolicyService, audit: AuditLog) -> None:
        self._assets = assets
        self._policies = policies
        self._audit = audit

    async def enabled(self, db: AsyncSession, access: OrgAccess) -> bool:
        """Tell whether the organization turned people tags on."""
        return (await self._policies.get(db, access.tenant_id)).people_tags_enabled

    async def list_people(self, db: AsyncSession, access: OrgAccess) -> list[PersonSummary]:
        """Return the people of the organization by name."""
        await self._require_enabled(db, access)
        counted = await db.execute(
            select(AssetPerson.person_id, func.count())
            .join(
                Asset,
                (Asset.tenant_id == AssetPerson.tenant_id) & (Asset.id == AssetPerson.asset_id),
            )
            .where(
                AssetPerson.tenant_id == access.tenant_id,
                asset_visible(access),
                Asset.status.not_in(HIDDEN_STATUSES),
            )
            .group_by(AssetPerson.person_id)
        )
        counts: dict[UUID, int] = dict(counted.tuples().all())
        people = await db.scalars(
            select(Person)
            .where(Person.tenant_id == access.tenant_id)
            .order_by(Person.name, Person.id)
        )
        return [PersonSummary(person, counts.get(person.id, 0)) for person in people]

    async def get(self, db: AsyncSession, access: OrgAccess, person_id: UUID) -> Person:
        """Return a person of the organization or raise not found."""
        await self._require_enabled(db, access)
        person = await db.scalar(
            select(Person).where(Person.tenant_id == access.tenant_id, Person.id == person_id)
        )
        if person is None:
            raise NotFoundError("Person not found")
        return person

    async def create(
        self, db: AsyncSession, access: OrgAccess, name: str, directory_ref: str | None
    ) -> Person:
        """Add a person to the directory; admins only."""
        await self._require_enabled(db, access)
        access.require(Role.ADMIN)
        reference = await self._free_reference(db, access, directory_ref, None)
        person = Person(
            tenant_id=access.tenant_id,
            name=name.strip(),
            directory_ref=reference,
            created_by=access.user_id,
        )
        db.add(person)
        await db.flush()
        await self._record(db, access, "person.create", person.id)
        return person

    async def update(
        self,
        db: AsyncSession,
        access: OrgAccess,
        person_id: UUID,
        name: str,
        directory_ref: str | None,
    ) -> Person:
        """Correct a person's name or directory reference; admins only."""
        access.require(Role.ADMIN)
        person = await self.get(db, access, person_id)
        person.name = name.strip()
        person.directory_ref = await self._free_reference(db, access, directory_ref, person.id)
        await db.flush()
        await self._record(db, access, "person.update", person.id)
        return person

    async def delete(self, db: AsyncSession, access: OrgAccess, person_id: UUID) -> None:
        """Erase a person and every tag of that person; admins only."""
        access.require(Role.ADMIN)
        person = await self.get(db, access, person_id)
        await db.delete(person)
        await self._record(db, access, "person.delete", person_id)

    async def tag(
        self, db: AsyncSession, access: OrgAccess, asset_id: UUID, person_id: UUID
    ) -> None:
        """Say by hand that a person appears in a visible asset; editors and admins only."""
        access.require(Role.EDITOR)
        await self.get(db, access, person_id)
        await self._assets.get(db, access, asset_id)
        added = await db.scalar(
            insert(AssetPerson)
            .values(
                tenant_id=access.tenant_id,
                asset_id=asset_id,
                person_id=person_id,
                tagged_by=access.user_id,
            )
            .on_conflict_do_nothing()
            .returning(AssetPerson.person_id)
        )
        if added is not None:
            await self._record(db, access, "person.tag", person_id, {"asset_id": str(asset_id)})

    async def untag(
        self, db: AsyncSession, access: OrgAccess, asset_id: UUID, person_id: UUID
    ) -> None:
        """Remove a people tag from a visible asset; editors and admins only."""
        access.require(Role.EDITOR)
        await self.get(db, access, person_id)
        await self._assets.get(db, access, asset_id)
        removed = await db.scalar(
            delete(AssetPerson)
            .where(
                AssetPerson.tenant_id == access.tenant_id,
                AssetPerson.asset_id == asset_id,
                AssetPerson.person_id == person_id,
            )
            .returning(AssetPerson.person_id)
        )
        if removed is None:
            raise NotFoundError("This person is not tagged in the asset")
        await self._record(db, access, "person.untag", person_id, {"asset_id": str(asset_id)})

    async def of_asset(self, db: AsyncSession, access: OrgAccess, asset_id: UUID) -> list[Person]:
        """Return the people tagged in an asset; empty when people tags are off."""
        if not await self.enabled(db, access):
            return []
        return list(
            await db.scalars(
                select(Person)
                .join(
                    AssetPerson,
                    (AssetPerson.tenant_id == Person.tenant_id)
                    & (AssetPerson.person_id == Person.id),
                )
                .where(Person.tenant_id == access.tenant_id, AssetPerson.asset_id == asset_id)
                .order_by(Person.name)
            )
        )

    async def list_assets(
        self,
        db: AsyncSession,
        access: OrgAccess,
        person_id: UUID,
        *,
        limit: int,
        before: UUID | None = None,
    ) -> Sequence[Asset]:
        """Return the visible assets tagged with a person, newest first."""
        await self.get(db, access, person_id)
        statement = (
            select(Asset)
            .join(
                AssetPerson,
                (AssetPerson.tenant_id == Asset.tenant_id) & (AssetPerson.asset_id == Asset.id),
            )
            .where(
                AssetPerson.tenant_id == access.tenant_id,
                AssetPerson.person_id == person_id,
                asset_visible(access),
                Asset.status.not_in(HIDDEN_STATUSES),
            )
            .order_by(Asset.id.desc())
            .limit(limit)
        )
        if before is not None:
            statement = statement.where(Asset.id < before)
        return (await db.scalars(statement)).all()

    async def _require_enabled(self, db: AsyncSession, access: OrgAccess) -> None:
        """Refuse people tags while the organization has them turned off."""
        if not await self.enabled(db, access):
            raise PermissionDeniedError(
                "People tags are turned off in this organization", code="people_tags_disabled"
            )

    @staticmethod
    async def _free_reference(
        db: AsyncSession, access: OrgAccess, directory_ref: str | None, person_id: UUID | None
    ) -> str | None:
        """Return a cleaned directory reference that no other person of the organization uses."""
        reference = (directory_ref or "").strip() or None
        if reference is None:
            return None
        statement = select(Person.id).where(
            Person.tenant_id == access.tenant_id, Person.directory_ref == reference
        )
        if person_id is not None:
            statement = statement.where(Person.id != person_id)
        if await db.scalar(statement) is not None:
            raise ConflictError(
                "Another person has this directory reference", code="directory_ref_taken"
            )
        return reference

    async def _record(
        self,
        db: AsyncSession,
        access: OrgAccess,
        action: str,
        person_id: UUID,
        details: dict[str, str] | None = None,
    ) -> None:
        """Audit a people change by id only; names stay out of the audit log."""
        await self._audit.record(
            db,
            AuditEntry(
                action,
                AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="person",
                target_id=str(person_id),
                details=details or {},
            ),
        )
