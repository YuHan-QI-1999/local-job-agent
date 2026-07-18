from __future__ import annotations

from datetime import datetime, timezone

from app.db.session import get_connection
from app.schemas.model_settings import ModelSettingsUpdate


DEFAULT_SETTINGS_ID = "default"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_dict(row) -> dict:
    return {
        "id": row["id"],
        "provider": row["provider"],
        "base_url": row["base_url"],
        "model": row["model"],
        "embedding_model": row["embedding_model"],
        "local_only": bool(row["local_only"]),
        "allow_remote_resume": bool(row["allow_remote_resume"]),
        "allow_remote_evidence": bool(row["allow_remote_evidence"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def ensure_default_model_settings() -> dict:
    now = _utc_now()
    defaults = ModelSettingsUpdate()
    conn = get_connection()
    try:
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
        conn.commit()
        row = conn.execute("SELECT * FROM model_settings WHERE id = ?", (DEFAULT_SETTINGS_ID,)).fetchone()
        if row is None:
            raise RuntimeError("default model settings could not be created")
        return _row_to_dict(row)
    finally:
        conn.close()


def update_default_model_settings(payload: ModelSettingsUpdate) -> dict:
    normalized = ModelSettingsUpdate(**payload.model_dump())
    now = _utc_now()
    ensure_default_model_settings()
    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE model_settings
            SET provider = ?,
                base_url = ?,
                model = ?,
                embedding_model = ?,
                local_only = ?,
                allow_remote_resume = ?,
                allow_remote_evidence = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                normalized.provider,
                normalized.base_url,
                normalized.model,
                normalized.embedding_model,
                int(normalized.local_only),
                int(normalized.allow_remote_resume),
                int(normalized.allow_remote_evidence),
                now,
                DEFAULT_SETTINGS_ID,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM model_settings WHERE id = ?", (DEFAULT_SETTINGS_ID,)).fetchone()
        if row is None:
            raise RuntimeError("default model settings could not be loaded")
        return _row_to_dict(row)
    finally:
        conn.close()
