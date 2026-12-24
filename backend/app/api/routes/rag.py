from __future__ import annotations

from fastapi import APIRouter

from app.rag.answer import evidence_search_answer
from app.rag.settings import ensure_default_rag_settings, rebuild_default_rag_index, update_rag_settings
from app.schemas.rag import EvidenceSearchRequest, EvidenceSearchResponse, RagSettingsUpdate, RagStatusResponse

router = APIRouter(prefix="/rag", tags=["rag"])


@router.post("/search", response_model=EvidenceSearchResponse)
def search_evidence(payload: EvidenceSearchRequest) -> EvidenceSearchResponse:
    return EvidenceSearchResponse(**evidence_search_answer(payload.query, limit=payload.limit, interviews_only=payload.interviews_only))


@router.get("/status", response_model=RagStatusResponse)
def get_status() -> RagStatusResponse:
    return ensure_default_rag_settings()


@router.put("/settings", response_model=RagStatusResponse)
def put_settings(payload: RagSettingsUpdate) -> RagStatusResponse:
    return update_rag_settings(payload)


@router.post("/reindex", response_model=RagStatusResponse)
def reindex() -> RagStatusResponse:
    return rebuild_default_rag_index()
