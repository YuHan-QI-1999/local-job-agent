from __future__ import annotations

from pydantic import BaseModel, Field


class EvidenceSearchRequest(BaseModel):
    interviews_only: bool = False
    query: str = Field(min_length=1)
    limit: int = Field(default=5, ge=1, le=20)


class CitationResponse(BaseModel):
    evidence_item_id: str
    artifact_id: str
    title: str
    source_url: str | None = None
    snapshot_path: str | None = None
    chunk_id: str
    score: float
    credibility: float


class EvidenceSearchResponse(BaseModel):
    answer: str
    citations: list[CitationResponse]
    retriever: str = "lexical"
    low_confidence: bool = False


class RagSettingsResponse(BaseModel):
    id: str
    retriever: str
    vector_store: str
    embedding_provider: str
    embedding_model: str | None = None
    top_k: int
    min_score: float
    created_at: str
    updated_at: str


class RagSettingsUpdate(BaseModel):
    retriever: str = Field(default="lexical")
    vector_store: str = Field(default="none")
    embedding_provider: str = Field(default="none")
    embedding_model: str | None = None
    top_k: int = Field(default=5, ge=1, le=50)
    min_score: float = Field(default=0, ge=0, le=1)


class RagIndexStatusResponse(BaseModel):
    id: str
    retriever: str
    vector_store: str
    embedding_model: str | None = None
    chunk_count: int
    status: str
    last_built_at: str | None = None
    metadata: dict
    updated_at: str


class RagStatusResponse(BaseModel):
    settings: RagSettingsResponse
    index: RagIndexStatusResponse
