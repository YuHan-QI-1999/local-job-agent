from __future__ import annotations

import json

from app.db.session import get_connection
from app.evidence.service import utc_now
from app.schemas.memory import MemoryDeleteResponse, MemoryResponse, MemoryUpdateRequest, MemoryUpsertRequest
from app.storage.hash import short_hash


VALID_MEMORY_STATUSES = {"active", "archived"}
VALID_MEMORY_TYPES = {"preference", "constraint", "fact", "strategy", "note"}


def list_memory_items(memory_type: str | None = None, status: str | None = "active") -> list[MemoryResponse]:
    where = []
    params: list[object] = []
    if memory_type:
        where.append("memory_type = ?")
        params.append(memory_type)
    if status:
        where.append("status = ?")
        params.append(status)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    conn = get_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT * FROM user_memory_items
            {clause}
            ORDER BY updated_at DESC, created_at DESC
            """,
            tuple(params),
        ).fetchall()
        return [row_to_memory(row) for row in rows]
    finally:
        conn.close()


def upsert_memory_item(payload: MemoryUpsertRequest) -> MemoryResponse:
    normalized = normalize_memory_payload(payload)
    now = utc_now()
    memory_id = f"mem_{short_hash(normalized.memory_type.lower() + normalized.key.lower())}"
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO user_memory_items
            (id, memory_type, key, value, status, source, note, metadata_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              value = excluded.value,
              status = excluded.status,
              source = excluded.source,
              note = excluded.note,
              metadata_json = excluded.metadata_json,
              updated_at = excluded.updated_at
            """,
            (
                memory_id,
                normalized.memory_type,
                normalized.key,
                normalized.value,
                normalized.status,
                normalized.source,
                normalized.note,
                json.dumps(normalized.metadata, ensure_ascii=False),
                now,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_memory_item(memory_id)


def update_memory_item(memory_id: str, payload: MemoryUpdateRequest) -> MemoryResponse:
    current = get_memory_item(memory_id)
    next_payload = MemoryUpsertRequest(
        memory_type=payload.memory_type if payload.memory_type is not None else current.memory_type,
        key=payload.key if payload.key is not None else current.key,
        value=payload.value if payload.value is not None else current.value,
        status=payload.status if payload.status is not None else current.status,
        source=payload.source if payload.source is not None else current.source,
        note=payload.note if payload.note is not None else current.note,
        metadata=payload.metadata if payload.metadata is not None else current.metadata,
    )
    normalized = normalize_memory_payload(next_payload)
    now = utc_now()
    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE user_memory_items
            SET memory_type = ?, key = ?, value = ?, status = ?, source = ?, note = ?,
                metadata_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                normalized.memory_type,
                normalized.key,
                normalized.value,
                normalized.status,
                normalized.source,
                normalized.note,
                json.dumps(normalized.metadata, ensure_ascii=False),
                now,
                memory_id,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_memory_item(memory_id)


def delete_memory_item(memory_id: str) -> MemoryDeleteResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT id FROM user_memory_items WHERE id = ?", (memory_id,)).fetchone()
        if row is None:
            raise KeyError(memory_id)
        conn.execute("DELETE FROM user_memory_items WHERE id = ?", (memory_id,))
        conn.commit()
    finally:
        conn.close()
    return MemoryDeleteResponse(deleted=True, id=memory_id)


def get_memory_item(memory_id: str) -> MemoryResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM user_memory_items WHERE id = ?", (memory_id,)).fetchone()
        if row is None:
            raise KeyError(memory_id)
        return row_to_memory(row)
    finally:
        conn.close()


def normalize_memory_payload(payload: MemoryUpsertRequest) -> MemoryUpsertRequest:
    memory_type = payload.memory_type.strip().lower()
    status = payload.status.strip().lower()
    if memory_type not in VALID_MEMORY_TYPES:
        raise ValueError(f"memory_type must be one of: {', '.join(sorted(VALID_MEMORY_TYPES))}")
    if status not in VALID_MEMORY_STATUSES:
        raise ValueError("status must be active or archived")
    key = payload.key.strip()
    value = payload.value.strip()
    if not key or not value:
        raise ValueError("memory key and value cannot be empty")
    return MemoryUpsertRequest(
        memory_type=memory_type,
        key=key,
        value=value,
        status=status,
        source=payload.source.strip() if payload.source else None,
        note=payload.note.strip() if payload.note else None,
        metadata=payload.metadata,
    )


def row_to_memory(row) -> MemoryResponse:
    return MemoryResponse(
        id=row["id"],
        memory_type=row["memory_type"],
        key=row["key"],
        value=row["value"],
        status=row["status"],
        source=row["source"],
        note=row["note"],
        metadata=json.loads(row["metadata_json"] or "{}"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
