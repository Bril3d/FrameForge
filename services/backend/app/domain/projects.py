from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ProjectStatus = Literal["draft", "active", "archived"]
TargetFramework = Literal["react-tailwind"]


class UserResponse(BaseModel):
    """Authenticated FrameForge user profile."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    auth_user_id: str
    email: str
    display_name: str | None = None
    created_at: datetime
    updated_at: datetime


class ProjectCreate(BaseModel):
    """Request payload for creating a project."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    target_framework: TargetFramework = "react-tailwind"


class ProjectUpdate(BaseModel):
    """Request payload for updating an owned project."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    status: ProjectStatus | None = None


class ProjectResponse(BaseModel):
    """Serialized project representation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    owner_id: UUID
    name: str
    description: str | None
    status: str
    target_framework: str
    created_at: datetime
    updated_at: datetime


class ProjectListResponse(BaseModel):
    """Paginated list of projects owned by the caller."""

    items: list[ProjectResponse]
    total: int
    limit: int
    offset: int
