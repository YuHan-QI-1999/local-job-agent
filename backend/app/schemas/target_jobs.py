from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class TargetJobCreateRequest(BaseModel):
    job_post_id: str = Field(min_length=1)
    resume_id: str | None = None
    status: str = "considering"
    priority: int = Field(default=0, ge=0, le=5)
    notes: str | None = None


class TargetCampaignCreateRequest(BaseModel):
    job_post_id: str = Field(min_length=1)
    resume_id: str | None = None
    collect_interviews: bool = True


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
    readiness: dict = {}
    brief: dict = {}
    practice_summary: dict = {}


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


class PracticeItemCreateRequest(BaseModel):
    prompt: str = Field(min_length=1)
    answer_outline: str = ""


class PracticeItemUpdateRequest(BaseModel):
    user_answer: str | None = None
    status: Literal["todo", "practicing", "ready"] | None = None


class PracticeItemResponse(BaseModel):
    id: str
    target_job_id: str
    source_type: str
    prompt: str
    answer_outline: str
    user_answer: str
    status: Literal["todo", "practicing", "ready"]
    source_ref: str | None = None
    created_at: str
    updated_at: str


class InterviewDebriefCreateRequest(BaseModel):
    stage: str = Field(min_length=1)
    happened_at: str | None = None
    outcome: Literal["pending", "passed", "rejected", "unknown"] = "pending"
    difficulty: int | None = Field(default=None, ge=1, le=5)
    questions: list[str] = []
    went_well: list[str] = []
    gaps: list[str] = []
    notes: str | None = None
    next_action: str | None = None


class InterviewDebriefResponse(InterviewDebriefCreateRequest):
    id: str
    target_job_id: str
    evidence_item_id: str | None = None
    created_at: str
    updated_at: str
