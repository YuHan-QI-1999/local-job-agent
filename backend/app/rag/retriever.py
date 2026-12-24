from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, replace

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


_QUESTION_WORDS = re.compile(r"请问|如何|怎么|什么是|是什么|哪些|为什么|能否|介绍一下|讲一下|谈谈|一下")
_TECH_TERM = re.compile(r"[a-z0-9_]+(?:[.-][a-z0-9_]+)*(?:\+\+|#)?", re.I)


def tokenize(text: str) -> set[str]:
    tokens = set(_TECH_TERM.findall(text.lower()))
    for phrase in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        tokens.update(phrase[index:index + 2] for index in range(len(phrase) - 1))
    return {token for token in tokens if len(token) >= 2}


def _query_terms(query: str) -> tuple[set[str], list[str]]:
    query = _QUESTION_WORDS.sub(" ", query.lower())
    return tokenize(query), re.findall(r"[\u4e00-\u9fff]{3,}", query)


def _relevance(weights: dict[str, float], phrases: list[str], text: str, body: set[str], title: set[str]) -> float:
    # Score query coverage, not the proportion of a long JD occupied by the query.
    matched = weights.keys() & (body | title)
    if not matched:
        return 0.0
    coverage = sum(weights[word] for word in matched) / sum(weights.values())
    if len(weights) >= 4 and len(matched) == 1 and coverage < 0.35:
        return 0.0
    exact = sum(phrase in text for phrase in phrases) / len(phrases) if phrases else 1.0
    title_share = len(matched & title) / len(weights)
    # Title-only matches should never outrank a passage answering the question.
    body_share = len(matched & body) / len(matched)
    return coverage * (0.35 + 0.4 * body_share + 0.15 * exact + 0.1 * title_share)


def lexical_score(query: str, text: str) -> float:
    terms, phrases = _query_terms(query)
    return _relevance(dict.fromkeys(terms, 1.0), phrases, text, tokenize(text), set())


def matching_excerpt(query: str, text: str, size: int = 220) -> str:
    """Center the preview on the densest matching passage, including in long chunks."""
    text = " ".join(text.split())
    if len(text) <= size:
        return text
    terms, phrases = _query_terms(query)
    starts = range(0, len(text), size // 2)

    def strength(start: int):
        window = text[start:start + size].lower()
        return len(terms & tokenize(window)) + sum(phrase in window for phrase in phrases)

    start = min(max(starts, key=strength), len(text) - size)
    return ("…" if start else "") + text[start:start + size] + ("…" if start + size < len(text) else "")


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


def lexical_retrieve(
    query: str, limit: int = 5, min_score: float = 0, *, item_type: str | None = None,
) -> list[RetrievalHit]:
    terms, phrases = _query_terms(query)
    if not terms:
        return []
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
            WHERE (? IS NULL OR ei.item_type = ?)
            ORDER BY ec.id
            """, (item_type, item_type)
        ).fetchall()
    finally:
        conn.close()

    candidates = []
    frequencies = Counter()
    for row in rows:
        body = tokenize(row["chunk_text"]) & terms
        title = tokenize(row["title"]) & terms
        if body or title:
            frequencies.update(body | title)
            candidates.append((row, body, title))
    weights = {term: 1 + math.log((len(rows) + 1) / (frequencies[term] + 1)) for term in terms}
    hits = []
    for row, body, title in candidates:
        score = _relevance(weights, phrases, f"{row['title']} {row['chunk_text']}", body, title)
        if score > 0 and score >= min_score:
            hits.append(_row_to_hit(row, round(score, 4), "lexical"))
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
        # A collision in a small local hash vector is not semantic evidence.
        if config.provider == "local_hash" and not lexical_score(query, row["chunk_text"]):
            continue
        score = cosine_similarity(query_vector, vector_from_json(row["vector_json"]))
        if score <= 0 or score < min_score:
            continue
        hits.append(_row_to_hit(row, round(score, 4), "vector"))
    return sorted(hits, key=lambda hit: hit.citation.score, reverse=True)[:limit]


def hybrid_retrieve(query: str, limit: int = 5, min_score: float = 0) -> list[RetrievalHit]:
    candidates: dict[str, tuple[str, Citation, float, float]] = {}
    for hit in lexical_retrieve(query, limit=limit * 4, min_score=0):
        candidates[hit.citation.chunk_id] = (hit.text, hit.citation, hit.citation.score, 0.0)
    vector_hits = vector_retrieve(query, limit=limit * 4, min_score=0)
    for hit in vector_hits:
        text, citation, lexical, _vector = candidates.get(hit.citation.chunk_id, (hit.text, hit.citation, 0.0, 0.0))
        candidates[hit.citation.chunk_id] = (text, citation, lexical, hit.citation.score)

    hits: list[RetrievalHit] = []
    for text, citation, lexical, vector in candidates.values():
        score = round((0.65 * lexical) + (0.35 * vector), 4) if vector_hits else lexical
        if score <= 0 or score < min_score:
            continue
        hits.append(
            RetrievalHit(
                text=text,
                citation=replace(citation, score=score),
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
