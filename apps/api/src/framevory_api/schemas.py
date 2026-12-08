from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from framevory.auth.passwords import MAX_PASSWORD_LENGTH
from framevory.auth.users import MAX_EMAIL_LENGTH


class ApiModel(BaseModel):
    """Base for request and response bodies; unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")


Email = Field(min_length=3, max_length=MAX_EMAIL_LENGTH)
Password = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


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
