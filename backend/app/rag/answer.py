from __future__ import annotations

from app.rag.retriever import RetrievalHit, retrieve
from app.rag.settings import ensure_default_rag_settings


NO_EVIDENCE_ANSWER = "Insufficient evidence: no local evidence chunk supports this question yet."
LOW_CONFIDENCE_ANSWER_PREFIX = (
    "Low-confidence local evidence only. Treat this as leads to verify, not a confirmed conclusion:"
)


def evidence_search_answer(query: str, limit: int = 5) -> dict:
    status = ensure_default_rag_settings()
    requested_limit = min(limit, status.settings.top_k)
    hits = retrieve(
        query,
        limit=requested_limit,
        retriever=status.settings.retriever,
        min_score=status.settings.min_score,
    )
    retriever_name = hits[0].retriever if hits else status.settings.retriever
    if not hits:
        return {
            "answer": NO_EVIDENCE_ANSWER,
            "citations": [],
            "retriever": retriever_name,
            "low_confidence": True,
        }

    bullet_lines = []
    for index, hit in enumerate(hits, start=1):
        snippet = hit.text.replace("\n", " ")
        if len(snippet) > 220:
            snippet = snippet[:217] + "..."
        bullet_lines.append(f"{index}. {snippet}")
    low_confidence = all(hit.citation.credibility < 0.5 for hit in hits)
    answer_prefix = LOW_CONFIDENCE_ANSWER_PREFIX if low_confidence else "Found relevant local evidence:"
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
