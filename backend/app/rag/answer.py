from __future__ import annotations

from app.rag.retriever import RetrievalHit, lexical_retrieve, matching_excerpt, retrieve
from app.rag.settings import ensure_default_rag_settings


NO_EVIDENCE_ANSWER = "Insufficient evidence: no local evidence chunk supports this question yet."
LOW_CONFIDENCE_ANSWER_PREFIX = (
    "Low-confidence local evidence only. Treat this as leads to verify, not a confirmed conclusion:"
)


def evidence_search_answer(query: str, limit: int = 5, *, interviews_only: bool = False) -> dict:
    status = ensure_default_rag_settings()
    requested_limit = min(limit, status.settings.top_k)
    retriever_name = "lexical" if interviews_only else status.settings.retriever
    if interviews_only:
        hits = lexical_retrieve(query, requested_limit, status.settings.min_score, item_type="interview_exp")
    else:
        hits = retrieve(query, requested_limit, retriever_name, status.settings.min_score)
    if not hits:
        return {
            "answer": "没有找到匹配的已导入面经。" if interviews_only else NO_EVIDENCE_ANSWER,
            "citations": [],
            "retriever": retriever_name,
            "low_confidence": True,
        }

    bullet_lines = []
    for index, hit in enumerate(hits, start=1):
        snippet = matching_excerpt(query, hit.text)
        bullet_lines.append(f"{index}. {snippet}")
    low_confidence = all(hit.citation.credibility < 0.5 for hit in hits)
    answer_prefix = LOW_CONFIDENCE_ANSWER_PREFIX if low_confidence else "Found relevant local evidence:"
    if interviews_only:
        answer_prefix = "以下面经可信度较低，请核对原文。" if low_confidence else "在本地面经中找到以下片段。"
    return {
        "answer": answer_prefix + "\n" + "\n".join(bullet_lines),
        "citations": [citation_to_dict(hit) for hit in hits],
        "retriever": retriever_name,
        "low_confidence": low_confidence,
    }


def citation_to_dict(hit: RetrievalHit) -> dict:
    citation = hit.citation
    return {
        "evidence_item_id": citation.evidence_item_id,
        "artifact_id": citation.artifact_id,
        "title": citation.title,
        "source_url": citation.source_url,
        "snapshot_path": citation.snapshot_path,
        "chunk_id": citation.chunk_id,
        "score": citation.score,
        "credibility": citation.credibility,
    }
