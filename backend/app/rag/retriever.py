from __future__ import annotations

import math
import re
from dataclasses import dataclass

from app.db.session import get_connection
from app.rag.embeddings import EmbeddingProviderError, cosine_similarity, embed_text_with_config, vector_from_json
from app.rag.settings import current_embedding_config


@dataclass(frozen=True)
class Citation:
    evidence_item_id: str
    artifact_id: str
    title: str
    source_url: str | None
    snapshot_path: str | None
    chunk_id: str
    score: float
    credibility: float


@dataclass(frozen=True)
class RetrievalHit:
    text: str
    citation: Citation
    retriever: str = "lexical"


def tokenize(text: str) -> set[str]:
    tokens = set(re.findall(r"[A-Za-z0-9_#+.-]+", text.lower()))
    # Overlapping pairs let Chinese questions match phrases inside longer
    # sentences without adding a tokenizer/model dependency.
    for phrase in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        tokens.update(phrase[index:index + 2] for index in range(len(phrase) - 1))
    return {token for token in tokens if len(token.strip()) >= 2}


def lexical_score(query: str, text: str) -> float:
    query_tokens = tokenize(query)
    text_tokens = tokenize(text)
    if not query_tokens or not text_tokens:
        return 0.0
    overlap = len(query_tokens & text_tokens)
    return overlap / math.sqrt(len(query_tokens) * len(text_tokens))


class RetrieverAdapter:
    name = "base"

    def retrieve(self, query: str, limit: int = 5, min_score: float = 0) -> list[RetrievalHit]:
        raise NotImplementedError


class LexicalRetriever(RetrieverAdapter):
    name = "lexical"

    def retrieve(self, query: str, limit: int = 5, min_score: float = 0) -> list[RetrievalHit]:
        return lexical_retrieve(query, limit=limit, min_score=min_score)


class FallbackRetriever(RetrieverAdapter):
    def __init__(self, requested_name: str):
        self.name = requested_name
        self.fallback = LexicalRetriever()

    def retrieve(self, query: str, limit: int = 5, min_score: float = 0) -> list[RetrievalHit]:
        hits = self.fallback.retrieve(query, limit=limit, min_score=min_score)
        return [
            RetrievalHit(text=hit.text, citation=hit.citation, retriever=f"{self.name}:lexical_fallback")
            for hit in hits
        ]


class VectorRetriever(RetrieverAdapter):
    name = "vector"

    def retrieve(self, query: str, limit: int = 5, min_score: float = 0) -> list[RetrievalHit]:
        return vector_retrieve(query, limit=limit, min_score=min_score)


class HybridRetriever(RetrieverAdapter):
    name = "hybrid"

    def retrieve(self, query: str, limit: int = 5, min_score: float = 0) -> list[RetrievalHit]:
        return hybrid_retrieve(query, limit=limit, min_score=min_score)


def get_retriever(name: str) -> RetrieverAdapter:
    if name == "lexical":
        return LexicalRetriever()
    if name == "vector":
        return VectorRetriever()
    if name == "hybrid":
        return HybridRetriever()
    raise ValueError(f"Unsupported retriever: {name}")


def retrieve(query: str, limit: int = 5, retriever: str = "lexical", min_score: float = 0) -> list[RetrievalHit]:
    return get_retriever(retriever).retrieve(query, limit=limit, min_score=min_score)


def lexical_retrieve(query: str, limit: int = 5, min_score: float = 0) -> list[RetrievalHit]:
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
              ec.id AS chunk_id,
              ec.text AS chunk_text,
              ei.id AS evidence_item_id,
              ei.artifact_id,
              ei.title,
              ei.credibility_base,
              ei.credibility_user,
              ra.source_url,
              ss.snapshot_path
            FROM evidence_chunks ec
            JOIN evidence_items ei ON ei.id = ec.evidence_item_id
            JOIN raw_artifacts ra ON ra.id = ei.artifact_id
            LEFT JOIN source_snapshots ss ON ss.artifact_id = ra.id
            """
        ).fetchall()
    finally:
        conn.close()

    hits: list[RetrievalHit] = []
    for row in rows:
        score = lexical_score(query, row["chunk_text"])
        if score <= 0 or score < min_score:
            continue
        hits.append(
            RetrievalHit(
                text=row["chunk_text"],
                citation=Citation(
                    evidence_item_id=row["evidence_item_id"],
                    artifact_id=row["artifact_id"],
                    title=row["title"],
                    source_url=row["source_url"],
                    snapshot_path=row["snapshot_path"],
                    chunk_id=row["chunk_id"],
                    score=round(score, 4),
                    credibility=row["credibility_user"] if row["credibility_user"] is not None else row["credibility_base"],
                ),
            )
        )
    return sorted(hits, key=lambda hit: hit.citation.score, reverse=True)[:limit]


def vector_retrieve(query: str, limit: int = 5, min_score: float = 0) -> list[RetrievalHit]:
    vector_store, config = current_embedding_config()
    if vector_store != "sqlite":
        return []
    try:
        query_vector = embed_text_with_config(query, config)
    except EmbeddingProviderError:
        return []
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
              ec.id AS chunk_id,
              ec.text AS chunk_text,
              emb.vector_json,
              ei.id AS evidence_item_id,
              ei.artifact_id,
              ei.title,
              ei.credibility_base,
              ei.credibility_user,
              ra.source_url,
              ss.snapshot_path
            FROM rag_embeddings emb
            JOIN evidence_chunks ec ON ec.id = emb.chunk_id
            JOIN evidence_items ei ON ei.id = ec.evidence_item_id
            JOIN raw_artifacts ra ON ra.id = ei.artifact_id
            LEFT JOIN source_snapshots ss ON ss.artifact_id = ra.id
            """
        ).fetchall()
    finally:
        conn.close()

    hits: list[RetrievalHit] = []
    for row in rows:
        score = cosine_similarity(query_vector, vector_from_json(row["vector_json"]))
        if score <= 0 or score < min_score:
            continue
        hits.append(_row_to_hit(row, round(score, 4), "vector"))
    return sorted(hits, key=lambda hit: hit.citation.score, reverse=True)[:limit]


def hybrid_retrieve(query: str, limit: int = 5, min_score: float = 0) -> list[RetrievalHit]:
    candidates: dict[str, tuple[str, Citation, float, float]] = {}
    for hit in lexical_retrieve(query, limit=limit * 4, min_score=0):
        candidates[hit.citation.chunk_id] = (hit.text, hit.citation, hit.citation.score, 0.0)
    for hit in vector_retrieve(query, limit=limit * 4, min_score=0):
        text, citation, lexical, _vector = candidates.get(hit.citation.chunk_id, (hit.text, hit.citation, 0.0, 0.0))
        candidates[hit.citation.chunk_id] = (text, citation, lexical, hit.citation.score)

    hits: list[RetrievalHit] = []
    for text, citation, lexical, vector in candidates.values():
        score = round((0.55 * lexical) + (0.45 * vector), 4)
        if score <= 0 or score < min_score:
            continue
        hits.append(
            RetrievalHit(
                text=text,
                citation=Citation(
                    evidence_item_id=citation.evidence_item_id,
                    artifact_id=citation.artifact_id,
                    title=citation.title,
                    source_url=citation.source_url,
                    snapshot_path=citation.snapshot_path,
                    chunk_id=citation.chunk_id,
                    score=score,
                    credibility=citation.credibility,
                ),
                retriever="hybrid",
            )
        )
    return sorted(hits, key=lambda hit: hit.citation.score, reverse=True)[:limit]


def _row_to_hit(row, score: float, retriever: str) -> RetrievalHit:
    return RetrievalHit(
        text=row["chunk_text"],
        citation=Citation(
            evidence_item_id=row["evidence_item_id"],
            artifact_id=row["artifact_id"],
            title=row["title"],
            source_url=row["source_url"],
            snapshot_path=row["snapshot_path"],
            chunk_id=row["chunk_id"],
            score=score,
            credibility=row["credibility_user"] if row["credibility_user"] is not None else row["credibility_base"],
        ),
        retriever=retriever,
    )
