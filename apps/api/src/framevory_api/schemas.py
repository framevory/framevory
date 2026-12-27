from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from framevory.auth.models import UserStatus
from framevory.auth.passwords import MAX_PASSWORD_LENGTH
from framevory.auth.users import MAX_EMAIL_LENGTH
from framevory.orgs.groups import MAX_GROUP_PRINCIPALS
from framevory.orgs.models import Role
from framevory.sources.access import MAPPABLE_PRINCIPAL
from framevory.sources.models import MAX_PRINCIPAL_LENGTH


class ApiModel(BaseModel):
    """Base for request and response bodies; unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")


Email = Field(min_length=3, max_length=MAX_EMAIL_LENGTH)
Password = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)
Principal = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        max_length=MAX_PRINCIPAL_LENGTH,
        pattern=MAPPABLE_PRINCIPAL,
    ),
]


class LoginRequest(ApiModel):
    """Email and password credentials."""

    email: str = Email
    password: str = Password


class CurrentUser(ApiModel):
    """The signed-in user."""

    id: UUID
    email: str
    display_name: str
    is_instance_admin: bool


class SessionStarted(ApiModel):
    """Result of a login or refresh; the CSRF token is also set in a cookie."""

    user: CurrentUser
    csrf_token: str
    expires_at: datetime


class PasswordChangeRequest(ApiModel):
    """Current and new password."""

    current_password: str = Password
    new_password: str = Password


class PasswordResetCompleteRequest(ApiModel):
    """Reset token and new password."""

    token: str = Field(min_length=16, max_length=128)
    new_password: str = Password


class SessionInfo(ApiModel):
    """One active session of the current user."""

    id: UUID
    auth_method: str
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    current: bool


Name = Field(min_length=1, max_length=200)


class OrganizationCreate(ApiModel):
    """A new organization."""

    name: str = Name
    slug: str = Field(min_length=1, max_length=63)


class OrganizationUpdate(ApiModel):
    """Organization fields that can change."""

    name: str = Name


class OrganizationOut(ApiModel):
    """An organization and the caller's role in it."""

    id: UUID
    name: str
    slug: str
    role: Role
    created_at: datetime
    suspended: bool


class MemberOut(ApiModel):
    """A member of an organization."""

    user_id: UUID
    email: str
    display_name: str
    role: Role
    joined_at: datetime


class RoleUpdate(ApiModel):
    """A new role for a member."""

    role: Role


class InvitationCreate(ApiModel):
    """Whom to invite and with which role."""

    email: str = Email
    role: Role = Role.VIEWER


class InvitationOut(ApiModel):
    """A pending invitation."""

    id: UUID
    email: str
    role: Role
    expires_at: datetime
    created_at: datetime


class InvitationCreated(ApiModel):
    """A new invitation with its one-time link, shown only in this response."""

    invitation: InvitationOut
    accept_url: str


class InvitationToken(ApiModel):
    """The token from an invitation link."""

    token: str = Field(min_length=16, max_length=128)


class InvitationPreviewOut(ApiModel):
    """What an invitation offers."""

    organization_name: str
    email: str
    role: Role
    expires_at: datetime


class InvitationAccept(InvitationToken):
    """Acceptance; new users also choose a display name and password."""

    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    password: str | None = Field(default=None, min_length=1, max_length=MAX_PASSWORD_LENGTH)


class InvitationAccepted(ApiModel):
    """The joined organization; csrf_token is set when a new session started."""

    organization_id: UUID
    role: Role
    user: CurrentUser
    csrf_token: str | None = None


class GroupWrite(ApiModel):
    """A group name."""

    name: str = Name


class GroupPrincipals(ApiModel):
    """Upstream groups and domains whose file access a group's members get."""

    principals: list[Principal] = Field(max_length=MAX_GROUP_PRINCIPALS)


class GroupOut(ApiModel):
    """A group with its size."""

    id: UUID
    name: str
    member_count: int
    created_at: datetime


class UserSummary(ApiModel):
    """Public fields of a user inside an organization."""

    user_id: UUID
    email: str
    display_name: str


class AuditEventOut(ApiModel):
    """One audit event."""

    id: UUID
    actor_user_id: UUID | None
    actor_name: str | None
    action: str
    target_type: str | None
    target_id: str | None
    result: str
    request_id: str | None
    details: dict[str, Any]
    created_at: datetime


class AuditPage(ApiModel):
    """A page of audit events with the cursor for the next one."""

    items: list[AuditEventOut]
    next_cursor: UUID | None


class About(ApiModel):
    """Public instance facts, including where to get the source code."""

    name: str
    version: str
    license: str
    source_url: str | None


class SetupStatus(ApiModel):
    """Whether first-run setup still has to happen."""

    setup_required: bool


class SetupComplete(ApiModel):
    """First instance admin and organization."""

    token: str = Field(min_length=16, max_length=128)
    email: str = Email
    display_name: str = Name
    password: str = Password
    organization_name: str = Name
    organization_slug: str = Field(min_length=1, max_length=63)


class AdminUserOut(ApiModel):
    """An account as seen by an instance admin."""

    id: UUID
    email: str
    display_name: str
    status: UserStatus
    is_instance_admin: bool
    created_at: datetime
    last_login_at: datetime | None


class AdminUserPage(ApiModel):
    """A page of accounts with the cursor for the next one."""

    items: list[AdminUserOut]
    next_cursor: UUID | None


class AdminUserCreate(ApiModel):
    """A new account; the person chooses a password through the returned link."""

    email: str = Email
    display_name: str = Name


class AdminUserCreated(ApiModel):
    """A new account and its one-time password link."""

    user: AdminUserOut
    password_url: str


class AdminUserUpdate(ApiModel):
    """Account fields to change."""

    status: UserStatus | None = None
    is_instance_admin: bool | None = None


class PasswordLink(ApiModel):
    """A one-time password link, shown only in this response."""

    password_url: str
    expires_at: datetime


class AdminOrganizationOut(ApiModel):
    """An organization as seen by an instance admin."""

    id: UUID
    name: str
    slug: str
    created_at: datetime
    suspended_at: datetime | None
    deleted_at: datetime | None


class OidcProviderOut(ApiModel):
    """An external sign-in provider."""

    id: str
    display_name: str


class OidcLinkStart(ApiModel):
    """Where to send the browser to link an external account."""

    authorization_url: str


class IdentityOut(ApiModel):
    """An external account linked to the user."""

    id: UUID
    issuer: str
    created_at: datetime
