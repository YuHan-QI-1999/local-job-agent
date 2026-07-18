from __future__ import annotations

from pydantic import BaseModel, Field


class MemoryUpsertRequest(BaseModel):
    memory_type: str = Field(min_length=1)
    key: str = Field(min_length=1)
    value: str = Field(min_length=1)
    status: str = "active"
    source: str | None = "user"
    note: str | None = None
    metadata: dict = {}


class MemoryUpdateRequest(BaseModel):
    memory_type: str | None = None
    key: str | None = None
    value: str | None = None
    status: str | None = None
    source: str | None = None
    note: str | None = None
    metadata: dict | None = None


class MemoryResponse(BaseModel):
    id: str
    memory_type: str
    key: str
    value: str
    status: str
    source: str | None = None
    note: str | None = None
    metadata: dict
    created_at: str
    updated_at: str


class MemoryListResponse(BaseModel):
    items: list[MemoryResponse]


class MemoryDeleteResponse(BaseModel):
    deleted: bool
    id: str
