from __future__ import annotations

from pydantic import BaseModel, Field


class TargetJobCreateRequest(BaseModel):
    job_post_id: str = Field(min_length=1)
    resume_id: str | None = None
    status: str = "considering"
    priority: int = Field(default=0, ge=0, le=5)
    notes: str | None = None


class TargetJobUpdateRequest(BaseModel):
    resume_id: str | None = None
    status: str | None = None
    priority: int | None = Field(default=None, ge=0, le=5)
    notes: str | None = None


class TargetJobResponse(BaseModel):
    id: str
    job_post_id: str
    resume_id: str | None = None
    status: str
    priority: int
    notes: str | None = None
    created_at: str
    updated_at: str
    job: dict
    resume: dict | None = None
    match_score: float | None = None
    interview_count: int = 0
    preparation_count: int = 0
    application_status: str | None = None


class TargetJobListResponse(BaseModel):
    items: list[TargetJobResponse]


class TargetJobWorkspaceResponse(BaseModel):
    target_job: TargetJobResponse
    latest_match: dict | None = None
    interview_intelligence: dict
    latest_preparation: dict | None = None
    application: dict | None = None
    next_action: dict


class InterviewSearchRunResponse(BaseModel):
    id: str
    target_job_id: str
    status: str
    found_count: int
    imported_count: int
    error_count: int
    queries: list[dict]
    browser_task_ids: list[str]
    created_at: str

