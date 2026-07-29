from __future__ import annotations

import json
import os
import urllib.parse
from datetime import datetime, timezone

from app.db.session import get_connection
from app.rag.embeddings import (
    LOCAL_HASH_DIMENSIONS,
    LOCAL_HASH_EMBEDDING_MODEL,
    EmbeddingProviderError,
    EmbeddingRequestConfig,
    embed_text_with_config,
    vector_to_json,
)
from app.schemas.rag import RagIndexStatusResponse, RagSettingsResponse, RagSettingsUpdate, RagStatusResponse
from app.schemas.model_settings import ModelSettingsUpdate
from app.llm.secrets import get_api_key
from app.settings.model_settings import DEFAULT_SETTINGS_ID, ensure_default_model_settings


DEFAULT_RAG_SETTINGS_ID = "default"
DEFAULT_RAG_INDEX_ID = "default"
SUPPORTED_RETRIEVERS = {"lexical", "hybrid", "vector"}
SUPPORTED_VECTOR_STORES = {"none", "sqlite", "qdrant", "chroma"}
SUPPORTED_EMBEDDING_PROVIDERS = {"none", "local_hash", "ollama", "openai_compatible", "lmstudio"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_default_rag_settings() -> RagStatusResponse:
    now = utc_now()
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO rag_settings
            (id, retriever, vector_store, embedding_provider, embedding_model, top_k, min_score, created_at, updated_at)
            VALUES (?, 'lexical', 'none', 'none', NULL, 5, 0, ?, ?)
            """,
            (DEFAULT_RAG_SETTINGS_ID, now, now),
        )
        chunk_count = count_chunks(conn)
        conn.execute(
            """
            INSERT OR IGNORE INTO rag_indexes
            (id, retriever, vector_store, embedding_model, chunk_count, status, last_built_at, metadata_json, updated_at)
            VALUES (?, 'lexical', 'none', NULL, ?, 'ready', ?, ?, ?)
            """,
            (
                DEFAULT_RAG_INDEX_ID,
                chunk_count,
                now,
                json.dumps({"fallback": True, "note": "lexical retriever uses evidence_chunks directly"}),
                now,
            ),
        )
        conn.commit()
        return get_rag_status(conn)
    finally:
        conn.close()


def update_rag_settings(payload: RagSettingsUpdate) -> RagStatusResponse:
    validate_rag_settings(payload)
    ensure_default_rag_settings()
    now = utc_now()
    embedding_model = payload.embedding_model.strip() if payload.embedding_model else None
    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE rag_settings
            SET retriever = ?,
                vector_store = ?,
                embedding_provider = ?,
                embedding_model = ?,
                top_k = ?,
                min_score = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                payload.retriever,
                payload.vector_store,
                payload.embedding_provider,
                embedding_model,
                payload.top_k,
                payload.min_score,
                now,
                DEFAULT_RAG_SETTINGS_ID,
            ),
        )
        conn.commit()
        return rebuild_rag_index(conn)
    finally:
        conn.close()


def rebuild_default_rag_index() -> RagStatusResponse:
    ensure_default_rag_settings()
    conn = get_connection()
    try:
        return rebuild_rag_index(conn)
    finally:
        conn.close()


def rebuild_rag_index(conn) -> RagStatusResponse:
    settings = conn.execute("SELECT * FROM rag_settings WHERE id = ?", (DEFAULT_RAG_SETTINGS_ID,)).fetchone()
    if settings is None:
        raise RuntimeError("RAG settings are not initialized")
    now = utc_now()
    chunk_count = count_chunks(conn)
    if settings["vector_store"] == "sqlite":
        try:
            indexed_count, dimensions, embedding_model = rebuild_sqlite_vector_index(conn, now, settings)
            status = "ready"
            metadata = {
                "fallback": False,
                "message": f"sqlite vector index is ready using {settings['embedding_provider']} embeddings",
                "embedding_provider": settings["embedding_provider"],
                "dimensions": dimensions,
                "indexed_chunk_count": indexed_count,
            }
            if settings["embedding_provider"] != "local_hash":
                metadata["base_url"] = embedding_config_from_settings(settings, conn).base_url
            if embedding_model:
                metadata["embedding_model"] = embedding_model
        except EmbeddingProviderError as exc:
            conn.execute("DELETE FROM rag_embeddings")
            status = "embedding_error"
            metadata = {
                "fallback": True,
                "message": "sqlite vector index could not be built because the embedding provider failed",
                "embedding_provider": settings["embedding_provider"],
                "error": str(exc),
                "indexed_chunk_count": 0,
            }
    elif settings["retriever"] == "lexical":
        conn.execute("DELETE FROM rag_embeddings")
        status = "ready"
        metadata = {
            "fallback": True,
            "message": "lexical retriever uses evidence_chunks directly",
        }
    else:
        conn.execute("DELETE FROM rag_embeddings")
        status = "pending_adapter"
        metadata = {
            "fallback": True,
            "message": "non-sqlite vector stores are adapter placeholders until their clients are connected",
        }
    conn.execute(
        """
        INSERT INTO rag_indexes
        (id, retriever, vector_store, embedding_model, chunk_count, status, last_built_at, metadata_json, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          retriever = excluded.retriever,
          vector_store = excluded.vector_store,
          embedding_model = excluded.embedding_model,
          chunk_count = excluded.chunk_count,
          status = excluded.status,
          last_built_at = excluded.last_built_at,
          metadata_json = excluded.metadata_json,
          updated_at = excluded.updated_at
        """,
        (
            DEFAULT_RAG_INDEX_ID,
            settings["retriever"],
            settings["vector_store"],
            settings["embedding_model"],
            chunk_count,
            status,
            now,
            json.dumps(metadata, ensure_ascii=False),
            now,
        ),
    )
    conn.commit()
    return get_rag_status(conn)


def get_rag_status(existing_conn=None) -> RagStatusResponse:
    if existing_conn is not None:
        return _get_rag_status(existing_conn)
    ensure_default_rag_settings()
    conn = get_connection()
    try:
        return _get_rag_status(conn)
    finally:
        conn.close()


def _get_rag_status(conn) -> RagStatusResponse:
    settings = conn.execute("SELECT * FROM rag_settings WHERE id = ?", (DEFAULT_RAG_SETTINGS_ID,)).fetchone()
    index = conn.execute("SELECT * FROM rag_indexes WHERE id = ?", (DEFAULT_RAG_INDEX_ID,)).fetchone()
    if settings is None or index is None:
        raise RuntimeError("RAG status is not initialized")
    return RagStatusResponse(settings=row_to_settings(settings), index=row_to_index(index))


def count_chunks(conn) -> int:
    row = conn.execute("SELECT COUNT(*) AS count FROM evidence_chunks").fetchone()
    return int(row["count"])


def rebuild_sqlite_vector_index(conn, now: str, settings) -> tuple[int, int, str]:
    rows = conn.execute("SELECT id, text FROM evidence_chunks ORDER BY id").fetchall()
    conn.execute("DELETE FROM rag_embeddings")
    config = embedding_config_from_settings(settings, conn)
    embedding_model = config.model or LOCAL_HASH_EMBEDDING_MODEL
    dimensions = 0
    for row in rows:
        vector = embed_text_with_config(row["text"], config)
        if dimensions == 0:
            dimensions = len(vector)
        elif len(vector) != dimensions:
            raise EmbeddingProviderError("embedding provider returned vectors with inconsistent dimensions")
        conn.execute(
            """
            INSERT INTO rag_embeddings
            (chunk_id, embedding_model, dimensions, vector_json, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (row["id"], embedding_model, dimensions, vector_to_json(vector), now),
        )
    if dimensions == 0:
        dimensions = LOCAL_HASH_DIMENSIONS if config.provider == "local_hash" else 0
    return len(rows), dimensions, embedding_model


def embedding_config_from_settings(settings, conn=None) -> EmbeddingRequestConfig:
    provider = settings["embedding_provider"]
    if provider in {"none", "local_hash"}:
        return EmbeddingRequestConfig(provider="local_hash", model=LOCAL_HASH_EMBEDDING_MODEL)

    model_settings = model_settings_from_connection(conn) if conn is not None else ensure_default_model_settings()
    model = settings["embedding_model"] or model_settings["embedding_model"]
    if provider == "ollama":
        default_base_url = model_settings["base_url"] if model_settings["provider"] == "ollama" else "http://127.0.0.1:11434"
    elif provider == "lmstudio":
        default_base_url = model_settings["base_url"] if model_settings["provider"] == "lmstudio" else "http://127.0.0.1:1234/v1"
    else:
        default_base_url = model_settings["base_url"]
    base_url = os.environ.get("LOCAL_JOB_AGENT_EMBEDDING_BASE_URL") or default_base_url
    api_key = (
        os.environ.get("LOCAL_JOB_AGENT_EMBEDDING_API_KEY")
        or get_api_key(model_settings["provider"])
        or os.environ.get("OPENAI_API_KEY")
    )
    if not is_local_base_url(base_url) and not model_settings["allow_remote_evidence"]:
        raise EmbeddingProviderError("remote embedding endpoint is blocked until allow_remote_evidence is enabled")
    return EmbeddingRequestConfig(
        provider=provider,
        model=model,
        base_url=base_url,
        api_key=api_key,
        timeout=float(os.environ.get("LOCAL_JOB_AGENT_EMBEDDING_TIMEOUT", "30")),
    )


def model_settings_from_connection(conn) -> dict:
    defaults = ModelSettingsUpdate()
    now = utc_now()
    conn.execute(
        """
        INSERT OR IGNORE INTO model_settings
        (id, provider, base_url, model, embedding_model, local_only,
         allow_remote_resume, allow_remote_evidence, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            DEFAULT_SETTINGS_ID,
            defaults.provider,
            defaults.base_url,
            defaults.model,
            defaults.embedding_model,
            int(defaults.local_only),
            int(defaults.allow_remote_resume),
            int(defaults.allow_remote_evidence),
            now,
            now,
        ),
    )
    row = conn.execute("SELECT * FROM model_settings WHERE id = ?", (DEFAULT_SETTINGS_ID,)).fetchone()
    if row is None:
        raise RuntimeError("default model settings could not be loaded")
    return {
        "provider": row["provider"],
        "base_url": row["base_url"],
        "model": row["model"],
        "embedding_model": row["embedding_model"],
        "local_only": bool(row["local_only"]),
        "allow_remote_resume": bool(row["allow_remote_resume"]),
        "allow_remote_evidence": bool(row["allow_remote_evidence"]),
    }


def is_local_base_url(base_url: str) -> bool:
    parsed = urllib.parse.urlparse(base_url)
    host = (parsed.hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1"} or host.startswith("192.168.") or host.startswith("10.")


def current_embedding_config() -> tuple[str, EmbeddingRequestConfig]:
    ensure_default_rag_settings()
    conn = get_connection()
    try:
        settings = conn.execute("SELECT * FROM rag_settings WHERE id = ?", (DEFAULT_RAG_SETTINGS_ID,)).fetchone()
        if settings is None:
            raise RuntimeError("RAG settings are not initialized")
        return settings["vector_store"], embedding_config_from_settings(settings)
    finally:
        conn.close()


def validate_rag_settings(payload: RagSettingsUpdate) -> None:
    if payload.retriever not in SUPPORTED_RETRIEVERS:
        raise ValueError(f"Unsupported retriever: {payload.retriever}")
    if payload.vector_store not in SUPPORTED_VECTOR_STORES:
        raise ValueError(f"Unsupported vector store: {payload.vector_store}")
    if payload.embedding_provider not in SUPPORTED_EMBEDDING_PROVIDERS:
        raise ValueError(f"Unsupported embedding provider: {payload.embedding_provider}")
    if payload.retriever == "lexical" and (payload.vector_store != "none" or payload.embedding_provider != "none"):
        raise ValueError("lexical retriever must use vector_store='none' and embedding_provider='none'")
    if payload.retriever in {"vector", "hybrid"} and payload.embedding_provider == "none":
        raise ValueError("vector or hybrid retriever requires an embedding provider")
    if payload.vector_store == "sqlite" and payload.embedding_provider == "none":
        raise ValueError("sqlite vector store requires an embedding provider")
    if payload.embedding_provider == "local_hash" and payload.vector_store != "sqlite":
        raise ValueError("local_hash embeddings require vector_store='sqlite'")


def row_to_settings(row) -> RagSettingsResponse:
    return RagSettingsResponse(
        id=row["id"],
        retriever=row["retriever"],
        vector_store=row["vector_store"],
        embedding_provider=row["embedding_provider"],
        embedding_model=row["embedding_model"],
        top_k=row["top_k"],
        min_score=row["min_score"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def row_to_index(row) -> RagIndexStatusResponse:
    return RagIndexStatusResponse(
        id=row["id"],
        retriever=row["retriever"],
        vector_store=row["vector_store"],
        embedding_model=row["embedding_model"],
        chunk_count=row["chunk_count"],
        status=row["status"],
        last_built_at=row["last_built_at"],
        metadata=json.loads(row["metadata_json"]),
        updated_at=row["updated_at"],
    )
