from __future__ import annotations

from pydantic import BaseModel, Field


class ConnectorResponse(BaseModel):
    name: str
    source_type: str
    risk_level: str
    available: bool = True
    details: str | None = None
    requirements: list[str] = Field(default_factory=list)


class ConnectorListResponse(BaseModel):
    items: list[ConnectorResponse]
