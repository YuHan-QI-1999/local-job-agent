from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class AutomationPolicyUpsert(BaseModel):
    enabled: bool = False
    run_time_local: str = "09:00"
    timezone: str = "Asia/Shanghai"
    include_public_search: bool = True
    include_platform_search: bool = True
    platform_connectors: list[str] = []
    search_base_url: str | None = None

    @field_validator("run_time_local")
    @classmethod
    def validate_time(cls, value: str) -> str:
        parts = value.split(":")
        if len(parts) != 2 or not all(part.isdigit() for part in parts):
            raise ValueError("time must use HH:MM")
        hour, minute = map(int, parts)
        if hour > 23 or minute > 59:
            raise ValueError("time must use HH:MM")
        return f"{hour:02d}:{minute:02d}"


class AutomationPolicyResponse(AutomationPolicyUpsert):
    id: str
    target_id: str
    last_run_at: str | None = None
    next_run_at: str | None = None
    last_status: str | None = None
    last_error: str | None = None
    created_at: str
    updated_at: str


class AutomationRunResponse(BaseModel):
    policy: AutomationPolicyResponse
    daily_run_id: str | None = None
    status: str
