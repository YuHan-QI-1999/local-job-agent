from __future__ import annotations

from pydantic import BaseModel, Field


class ApplicationCreateRequest(BaseModel):
    job_post_id: str = Field(min_length=1)
    resume_id: str | None = None
    status: str = "draft"
    notes: str | None = None


class ApplicationUpdateRequest(BaseModel):
    resume_id: str | None = None
    status: str | None = None
    notes: str | None = None


class ApplicationMaterials(BaseModel):
    job: dict
    resume: dict | None = None
    confirmed_facts: list[dict]
    denied_facts: list[dict]
    skill_gaps: list[str]
    evidence_gaps: list[str]
    do_not_claim: list[str]
    user_memory: list[dict] = []
    checklist: list[str]
    source_url: str | None = None
    generated_at: str


class ApplicationResponse(BaseModel):
    id: str
    job_post_id: str
    resume_id: str | None = None
    status: str
    source_url: str | None = None
    notes: str | None = None
    materials: ApplicationMaterials | dict
    created_at: str
    updated_at: str


class ApplicationListResponse(BaseModel):
    items: list[ApplicationResponse]


class ApplicationEventCreateRequest(BaseModel):
    event_type: str = "todo"
    status: str = "todo"
    title: str = Field(min_length=1)
    note: str | None = None
    due_at: str | None = None
    source_url: str | None = None


class ApplicationEventUpdateRequest(BaseModel):
    event_type: str | None = None
    status: str | None = None
    title: str | None = None
    note: str | None = None
    due_at: str | None = None
    source_url: str | None = None


class ApplicationEventResponse(BaseModel):
    id: str
    application_id: str
    event_type: str
    status: str
    title: str
    note: str | None = None
    due_at: str | None = None
    source_url: str | None = None
    created_at: str
    updated_at: str


class ApplicationEventListResponse(BaseModel):
    items: list[ApplicationEventResponse]


class ApplicationBrowserAssistResponse(BaseModel):
    application_id: str
    source_url: str | None = None
    manual_steps: list[str]
    prefill_notes: str
    safety_guardrails: list[str]
    event_ids: list[str]


class ResumeExportRequest(BaseModel):
    format: str = "markdown"


class ResumeExportResponse(BaseModel):
    id: str
    application_id: str
    resume_id: str
    job_post_id: str
    format: str
    content_path: str
    content_text: str
    guardrails: dict
    created_at: str


class ResumeOptimizationResponse(BaseModel):
    id: str
    application_id: str
    resume_id: str
    job_post_id: str
    direct_edits: list[dict]
    needs_confirmation: list[dict]
    forbidden_claims: list[dict]
    guardrails: dict
    created_at: str


class ResumeOptimizationApplyItem(BaseModel):
    source: str = "needs_confirmation"
    index: int = Field(ge=0)
    status: str = "confirmed"
    note: str | None = None


class ResumeOptimizationApplyRequest(BaseModel):
    items: list[ResumeOptimizationApplyItem] = Field(min_length=1)


class ResumeOptimizationApplyResponse(BaseModel):
    optimization_id: str
    resume_id: str
    applied_facts: list[dict]
    skipped: list[dict]
    guardrails: dict
