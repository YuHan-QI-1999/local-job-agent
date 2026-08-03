from __future__ import annotations

from pydantic import BaseModel, Field


class ResumeImportRequest(BaseModel):
    name: str = Field(min_length=1)
    text: str = Field(min_length=1)
    target_direction: str | None = None


class ResumeFactResponse(BaseModel):
    id: str
    resume_id: str
    fact_type: str
    value: str
    status: str
    source: str | None = None
    note: str | None = None
    created_at: str
    updated_at: str


class ResumeFactUpsertRequest(BaseModel):
    fact_type: str = Field(min_length=1)
    value: str = Field(min_length=1)
    status: str = "confirmed"
    source: str | None = None
    note: str | None = None


class ResumeResponse(BaseModel):
    id: str
    name: str
    raw_text: str
    profile: dict
    facts: list[ResumeFactResponse] = []
    target_direction: str | None = None
    created_at: str
    updated_at: str


class ResumeListResponse(BaseModel):
    items: list[ResumeResponse]


class ResumeExperienceGroup(BaseModel):
    title: str
    kind: str = "experience"
    period: str | None = None
    highlights: list[str] = []


class ResumeAnalysisResponse(BaseModel):
    resume: ResumeResponse
    summary: str
    skills: list[str] = []
    education: list[str] = []
    experience_highlights: list[str] = []
    experience_groups: list[ResumeExperienceGroup] = []
    direction_candidates: list[str] = []
    ai_enhanced: bool = False
    analysis_reason: str | None = None


class ResumeFactListResponse(BaseModel):
    items: list[ResumeFactResponse]


class ResumeDeleteResponse(BaseModel):
    deleted: bool
    resume_id: str
    artifact_id: str | None = None
    removed_files: list[str] = []


class ResumeVersionResponse(BaseModel):
    id: str
    resume_id: str
    artifact_id: str | None = None
    version_type: str
    summary: str
    raw_text_hash: str
    profile: dict
    facts: list[dict]
    created_at: str


class ResumeVersionListResponse(BaseModel):
    items: list[ResumeVersionResponse]


class ResumeFactDiffItem(BaseModel):
    change_type: str
    fact_type: str
    value: str
    before: dict | None = None
    after: dict | None = None


class ResumeProfileDiffItem(BaseModel):
    field: str
    before: object | None = None
    after: object | None = None


class ResumeVersionDiffResponse(BaseModel):
    resume_id: str
    from_version_id: str
    to_version_id: str
    from_summary: str
    to_summary: str
    profile_changes: list[ResumeProfileDiffItem]
    fact_changes: list[ResumeFactDiffItem]
    fact_change_counts: dict[str, int]
