from __future__ import annotations

from pydantic import BaseModel, Field


class TextImportRequest(BaseModel):
    title: str = Field(min_length=1)
    text: str = Field(min_length=1)
    source_url: str | None = None
    source_type: str = "manual_text"
    item_type: str = "user_note"
    license_note: str | None = None
    metadata: dict = Field(default_factory=dict, exclude=True)
    raw_original: str | None = Field(default=None, exclude=True)
    raw_original_type: str | None = Field(default=None, exclude=True)


class UrlImportRequest(BaseModel):
    url: str = Field(min_length=1)
    title: str | None = None
    item_type: str = "web_page"
    parse_as_job: bool = False


class EvidenceItemResponse(BaseModel):
    id: str
    artifact_id: str
    item_type: str
    title: str
    body_text: str
    source_url: str | None = None
    snapshot_path: str | None = None
    content_hash: str
    credibility_base: float
    credibility_user: float | None = None
    credibility_effective: float
    created_at: str


class EvidenceListResponse(BaseModel):
    items: list[EvidenceItemResponse]


class EvidenceCredibilityUpdate(BaseModel):
    credibility_user: float | None = Field(default=None, ge=0, le=1)


class EvidenceTextResponse(BaseModel):
    evidence_id: str
    title: str
    kind: str
    path: str
    text: str


class EvidenceDeleteResponse(BaseModel):
    deleted: bool
    evidence_id: str
    artifact_id: str | None = None
    removed_files: list[str] = []


class StructuredEvidenceImportResponse(BaseModel):
    imported_count: int
    parsed_job_count: int
    skipped_count: int
    items: list[EvidenceItemResponse]
    errors: list[str] = []
