from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.credibility.scoring import CredibilityInput, score_credibility
from app.connectors.base import RawFetchResult
from app.core.paths import DATA_DIR
from app.db.session import get_connection
from app.evidence.chunking import chunk_text
from app.schemas.evidence import EvidenceDeleteResponse, EvidenceItemResponse, EvidenceTextResponse, TextImportRequest
from app.storage.file_store import write_text_artifact, write_web_artifact
from app.storage.hash import sha256_text, short_hash


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_source(conn: sqlite3.Connection, source_type: str) -> str:
    source_id = f"source_{source_type}"
    now = utc_now()
    conn.execute(
        """
        INSERT OR IGNORE INTO sources
        (id, type, name, base_url, default_credibility, enabled, config_json, created_at, updated_at)
        VALUES (?, ?, ?, NULL, ?, 1, '{}', ?, ?)
        """,
        (source_id, source_type, source_type.replace("_", " ").title(), default_credibility(source_type), now, now),
    )
    return source_id


def default_credibility(source_type: str) -> float:
    weights = {
        "official_site": 0.9,
        "company_career": 0.9,
        "job_board": 0.72,
        "user_upload": 0.7,
        "manual_text": 0.45,
        "forum_interview": 0.55,
    }
    return weights.get(source_type, 0.5)


def import_text_evidence(payload: TextImportRequest) -> EvidenceItemResponse:
    now = utc_now()
    content_hash = sha256_text(payload.text)
    existing = find_existing_evidence(content_hash, payload.item_type, payload.source_url)
    if existing is not None:
        return existing
    artifact_id = f"art_{short_hash(payload.title + content_hash + now)}"
    snapshot_id = f"snap_{artifact_id}"
    evidence_id = f"ev_{short_hash(payload.item_type + content_hash + now)}"
    if payload.raw_original is not None:
        artifact_type = payload.raw_original_type or "raw"
        artifact_path, raw_text_path, snapshot_path = write_web_artifact(
            artifact_id, payload.text, payload.raw_original, artifact_type
        )
        snapshot_type = artifact_type
    else:
        artifact_type = "text"
        artifact_path, snapshot_path = write_text_artifact(artifact_id, payload.text)
        raw_text_path = artifact_path
        snapshot_type = "text"

    conn = get_connection()
    try:
        source_id = ensure_source(conn, payload.source_type)
        conn.execute(
            """
            INSERT INTO raw_artifacts
            (id, source_id, artifact_type, source_url, title, original_path, raw_text_path,
             content_hash, imported_at, collected_at, license_note, user_visibility)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'private')
            """,
            (
                artifact_id,
                source_id,
                artifact_type,
                payload.source_url,
                payload.title,
                artifact_path,
                raw_text_path,
                content_hash,
                now,
                now,
                payload.license_note,
            ),
        )
        conn.execute(
            """
            INSERT INTO source_snapshots
            (id, artifact_id, snapshot_type, snapshot_path, content_hash, captured_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (snapshot_id, artifact_id, snapshot_type, snapshot_path, content_hash, now),
        )
        credibility = compute_base_credibility(conn, payload)
        conn.execute(
            """
            INSERT INTO evidence_items
            (id, artifact_id, item_type, title, body_text, metadata_json, credibility_base, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                evidence_id,
                artifact_id,
                payload.item_type,
                payload.title,
                payload.text,
                json.dumps({"source_url": payload.source_url, **payload.metadata}, ensure_ascii=False),
                credibility,
                now,
            ),
        )
        for index, chunk in enumerate(chunk_text(payload.text)):
            conn.execute(
                """
                INSERT INTO evidence_chunks
                (id, evidence_item_id, chunk_index, text, embedding_id, metadata_json)
                VALUES (?, ?, ?, ?, NULL, '{}')
                """,
                (f"chk_{uuid.uuid4().hex[:16]}", evidence_id, index, chunk),
            )
        conn.commit()
    finally:
        conn.close()
    return get_evidence_item(evidence_id)


def compute_base_credibility(conn: sqlite3.Connection, payload: TextImportRequest) -> float:
    return score_credibility(
        CredibilityInput(
            source_type=payload.source_type,
            has_url=bool(payload.source_url),
            has_snapshot=True,
            cross_source_repetitions=count_cross_source_repetitions(conn, payload),
        )
    )


def count_cross_source_repetitions(conn: sqlite3.Connection, payload: TextImportRequest) -> int:
    target_tokens = credibility_tokens(f"{payload.title}\n{payload.text}")
    if len(target_tokens) < 3:
        return 0
    rows = conn.execute(
        """
        SELECT s.type AS source_type, ei.title, ei.body_text
        FROM evidence_items ei
        JOIN raw_artifacts ra ON ra.id = ei.artifact_id
        JOIN sources s ON s.id = ra.source_id
        WHERE ei.item_type = ?
          AND s.type != ?
        """,
        (payload.item_type, payload.source_type),
    ).fetchall()
    repeated_source_types: set[str] = set()
    for row in rows:
        candidate_tokens = credibility_tokens(f"{row['title']}\n{row['body_text']}")
        if evidence_tokens_overlap(target_tokens, candidate_tokens):
            repeated_source_types.add(row["source_type"])
    return len(repeated_source_types)


def credibility_tokens(text: str) -> set[str]:
    tokens = set(re.findall(r"[A-Za-z0-9_#+.-]{2,}|[\u4e00-\u9fff]{2,}", text.lower()))
    return {token for token in tokens if len(token.strip()) >= 2}


def evidence_tokens_overlap(left: set[str], right: set[str]) -> bool:
    if not left or not right:
        return False
    overlap = len(left & right)
    if overlap >= 4:
        return True
    smaller = min(len(left), len(right))
    return smaller >= 3 and overlap / smaller >= 0.45


def find_existing_evidence(content_hash: str, item_type: str, source_url: str | None) -> EvidenceItemResponse | None:
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT ei.id
            FROM evidence_items ei
            JOIN raw_artifacts ra ON ra.id = ei.artifact_id
            WHERE ra.content_hash = ?
              AND ei.item_type = ?
              AND COALESCE(ra.source_url, '') = COALESCE(?, '')
            ORDER BY ei.created_at ASC
            LIMIT 1
            """,
            (content_hash, item_type, source_url),
        ).fetchone()
        if row is None:
            return None
        return get_evidence_item(row["id"])
    finally:
        conn.close()


def import_fetch_result(result: RawFetchResult) -> EvidenceItemResponse:
    return import_text_evidence(
        TextImportRequest(
            title=result.title,
            text=result.text,
            source_url=result.source_url,
            source_type=result.source_type,
            item_type=result.item_type,
            license_note=None,
            metadata=result.metadata,
            raw_original=result.raw_content,
            raw_original_type=result.raw_content_type,
        )
    )


def row_to_evidence(row: sqlite3.Row) -> EvidenceItemResponse:
    credibility_user = row["credibility_user"]
    credibility_effective = credibility_user if credibility_user is not None else row["credibility_base"]
    return EvidenceItemResponse(
        id=row["id"],
        artifact_id=row["artifact_id"],
        item_type=row["item_type"],
        title=row["title"],
        body_text=row["body_text"],
        source_url=row["source_url"],
        snapshot_path=row["snapshot_path"],
        content_hash=row["content_hash"],
        credibility_base=row["credibility_base"],
        credibility_user=credibility_user,
        credibility_effective=credibility_effective,
        created_at=row["created_at"],
    )


def list_evidence(
    limit: int = 100,
    item_type: str | None = None,
    source_type: str | None = None,
    query: str | None = None,
    min_credibility: float | None = None,
    sort: str = "created_desc",
) -> list[EvidenceItemResponse]:
    where = []
    params: list[object] = []
    if item_type:
        where.append("ei.item_type = ?")
        params.append(item_type)
    if source_type:
        where.append("s.type = ?")
        params.append(source_type)
    if query:
        where.append("(ei.title LIKE ? OR ei.body_text LIKE ?)")
        pattern = f"%{query}%"
        params.extend([pattern, pattern])
    if min_credibility is not None:
        where.append("COALESCE(ei.credibility_user, ei.credibility_base) >= ?")
        params.append(min_credibility)
    order_by = {
        "created_desc": "ei.created_at DESC",
        "created_asc": "ei.created_at ASC",
        "credibility_desc": "COALESCE(ei.credibility_user, ei.credibility_base) DESC, ei.created_at DESC",
        "credibility_asc": "COALESCE(ei.credibility_user, ei.credibility_base) ASC, ei.created_at DESC",
        "title_asc": "ei.title ASC",
    }.get(sort, "ei.created_at DESC")
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    conn = get_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT ei.*, ra.source_url, ra.content_hash, ss.snapshot_path
            FROM evidence_items ei
            JOIN raw_artifacts ra ON ra.id = ei.artifact_id
            JOIN sources s ON s.id = ra.source_id
            LEFT JOIN source_snapshots ss ON ss.artifact_id = ra.id
            {where_sql}
            ORDER BY {order_by}
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()
        return [row_to_evidence(row) for row in rows]
    finally:
        conn.close()


def get_evidence_item(evidence_id: str) -> EvidenceItemResponse:
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT ei.*, ra.source_url, ra.content_hash, ss.snapshot_path
            FROM evidence_items ei
            JOIN raw_artifacts ra ON ra.id = ei.artifact_id
            LEFT JOIN source_snapshots ss ON ss.artifact_id = ra.id
            WHERE ei.id = ?
            """,
            (evidence_id,),
        ).fetchone()
        if row is None:
            raise KeyError(evidence_id)
        return row_to_evidence(row)
    finally:
        conn.close()


def get_evidence_text(evidence_id: str, kind: str) -> EvidenceTextResponse:
    if kind not in {"raw", "snapshot"}:
        raise ValueError("kind must be raw or snapshot")
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT ei.id AS evidence_id,
                   ei.title AS title,
                   ra.raw_text_path AS raw_text_path,
                   ss.snapshot_path AS snapshot_path
            FROM evidence_items ei
            JOIN raw_artifacts ra ON ra.id = ei.artifact_id
            LEFT JOIN source_snapshots ss ON ss.artifact_id = ra.id
            WHERE ei.id = ?
            """,
            (evidence_id,),
        ).fetchone()
        if row is None:
            raise KeyError(evidence_id)
        selected_path = row["raw_text_path"] if kind == "raw" else row["snapshot_path"]
        if not selected_path:
            raise FileNotFoundError(f"{kind} text is not available for evidence {evidence_id}")
        path = _resolve_data_path(selected_path)
        return EvidenceTextResponse(
            evidence_id=row["evidence_id"],
            title=row["title"],
            kind=kind,
            path=str(path),
            text=path.read_text(encoding="utf-8"),
        )
    finally:
        conn.close()


def _resolve_data_path(path: str) -> Path:
    data_root = DATA_DIR.resolve()
    resolved = Path(path).resolve()
    if data_root != resolved and data_root not in resolved.parents:
        raise ValueError(f"Refusing to read outside data directory: {resolved}")
    if not resolved.exists() or not resolved.is_file():
        raise FileNotFoundError(str(resolved))
    return resolved


def update_evidence_credibility(evidence_id: str, credibility_user: float | None) -> EvidenceItemResponse:
    if credibility_user is not None and (credibility_user < 0 or credibility_user > 1):
        raise ValueError("credibility_user must be between 0 and 1")
    conn = get_connection()
    try:
        row = conn.execute("SELECT id FROM evidence_items WHERE id = ?", (evidence_id,)).fetchone()
        if row is None:
            raise KeyError(evidence_id)
        conn.execute(
            "UPDATE evidence_items SET credibility_user = ? WHERE id = ?",
            (credibility_user, evidence_id),
        )
        conn.commit()
    finally:
        conn.close()
    return get_evidence_item(evidence_id)


def delete_evidence(evidence_id: str) -> EvidenceDeleteResponse:
    conn = get_connection()
    paths_to_remove: list[str] = []
    artifact_id: str | None = None
    try:
        row = conn.execute(
            """
            SELECT ei.id AS evidence_id,
                   ei.artifact_id AS artifact_id,
                   ra.original_path AS original_path,
                   ra.raw_text_path AS raw_text_path,
                   ss.snapshot_path AS snapshot_path
            FROM evidence_items ei
            JOIN raw_artifacts ra ON ra.id = ei.artifact_id
            LEFT JOIN source_snapshots ss ON ss.artifact_id = ra.id
            WHERE ei.id = ?
            """,
            (evidence_id,),
        ).fetchone()
        if row is None:
            raise KeyError(evidence_id)

        artifact_id = row["artifact_id"]
        resume_row = conn.execute("SELECT id FROM resumes WHERE artifact_id = ? LIMIT 1", (artifact_id,)).fetchone()
        if resume_row is not None:
            raise ValueError("Cannot delete evidence that backs a resume; delete the resume record first.")

        raw_text_path = row["raw_text_path"]
        original_path = row["original_path"]
        snapshot_path = row["snapshot_path"]
        if original_path:
            paths_to_remove.append(original_path)
        if raw_text_path and raw_text_path != original_path:
            paths_to_remove.append(raw_text_path)
        if snapshot_path and snapshot_path not in {raw_text_path, original_path}:
            paths_to_remove.append(snapshot_path)

        application_rows = conn.execute(
            """
            SELECT app.id
            FROM applications app
            JOIN job_posts jp ON jp.id = app.job_post_id
            WHERE jp.evidence_item_id = ?
            """,
            (evidence_id,),
        ).fetchall()
        for application_row in application_rows:
            conn.execute("DELETE FROM application_events WHERE application_id = ?", (application_row["id"],))

        match_evidence_rows = conn.execute(
            """
            SELECT ei.id AS evidence_item_id,
                   ei.artifact_id AS artifact_id,
                   ra.original_path AS original_path,
                   ra.raw_text_path AS raw_text_path,
                   ss.snapshot_path AS snapshot_path
            FROM match_reports mr
            JOIN evidence_items ei ON ei.id = mr.evidence_item_id
            JOIN raw_artifacts ra ON ra.id = ei.artifact_id
            LEFT JOIN source_snapshots ss ON ss.artifact_id = ra.id
            WHERE mr.job_post_id IN (SELECT id FROM job_posts WHERE evidence_item_id = ?)
              AND mr.evidence_item_id IS NOT NULL
            """,
            (evidence_id,),
        ).fetchall()
        match_evidence_ids = [row["evidence_item_id"] for row in match_evidence_rows]
        match_artifact_ids = [row["artifact_id"] for row in match_evidence_rows]
        for match_row in match_evidence_rows:
            if match_row["original_path"]:
                paths_to_remove.append(match_row["original_path"])
            if match_row["raw_text_path"] and match_row["raw_text_path"] != match_row["original_path"]:
                paths_to_remove.append(match_row["raw_text_path"])
            if match_row["snapshot_path"] and match_row["snapshot_path"] not in {match_row["raw_text_path"], match_row["original_path"]}:
                paths_to_remove.append(match_row["snapshot_path"])

        browser_capture_rows = conn.execute(
            """SELECT screenshot_path FROM browser_captures
            WHERE evidence_item_id = ? OR evidence_item_id IN (
              SELECT ei.id FROM evidence_items ei
              WHERE ei.id IN (SELECT evidence_item_id FROM match_reports WHERE job_post_id IN (
                SELECT id FROM job_posts WHERE evidence_item_id = ?
              ))
            )""",
            (evidence_id, evidence_id),
        ).fetchall()
        for capture_row in browser_capture_rows:
            if capture_row["screenshot_path"]:
                paths_to_remove.append(capture_row["screenshot_path"])

        conn.execute(
            """
            DELETE FROM resume_exports
            WHERE job_post_id IN (SELECT id FROM job_posts WHERE evidence_item_id = ?)
            """,
            (evidence_id,),
        )
        conn.execute(
            """
            DELETE FROM resume_optimization_reports
            WHERE job_post_id IN (SELECT id FROM job_posts WHERE evidence_item_id = ?)
            """,
            (evidence_id,),
        )
        conn.execute(
            """
            DELETE FROM applications
            WHERE job_post_id IN (SELECT id FROM job_posts WHERE evidence_item_id = ?)
            """,
            (evidence_id,),
        )
        conn.execute(
            """
            DELETE FROM preparation_reports
            WHERE job_post_id IN (SELECT id FROM job_posts WHERE evidence_item_id = ?)
            """,
            (evidence_id,),
        )
        conn.execute(
            """
            DELETE FROM match_reports
            WHERE job_post_id IN (SELECT id FROM job_posts WHERE evidence_item_id = ?)
            """,
            (evidence_id,),
        )
        for match_evidence_id in match_evidence_ids:
            conn.execute("DELETE FROM rag_embeddings WHERE chunk_id IN (SELECT id FROM evidence_chunks WHERE evidence_item_id = ?)", (match_evidence_id,))
            conn.execute("DELETE FROM evidence_chunks WHERE evidence_item_id = ?", (match_evidence_id,))
            conn.execute("DELETE FROM evidence_items WHERE id = ?", (match_evidence_id,))
        for match_artifact_id in match_artifact_ids:
            conn.execute("DELETE FROM source_snapshots WHERE artifact_id = ?", (match_artifact_id,))
            conn.execute("DELETE FROM raw_artifacts WHERE id = ?", (match_artifact_id,))
        conn.execute("DELETE FROM job_post_versions WHERE evidence_item_id = ?", (evidence_id,))
        conn.execute("DELETE FROM search_task_items WHERE evidence_item_id = ? OR job_post_id IN (SELECT id FROM job_posts WHERE evidence_item_id = ?)", (evidence_id, evidence_id))
        conn.execute("DELETE FROM job_posts WHERE evidence_item_id = ?", (evidence_id,))
        conn.execute("DELETE FROM interview_reports WHERE evidence_item_id = ?", (evidence_id,))
        conn.execute("DELETE FROM evidence_chunks WHERE evidence_item_id = ?", (evidence_id,))
        conn.execute("DELETE FROM evidence_items WHERE id = ?", (evidence_id,))
        conn.execute("DELETE FROM source_snapshots WHERE artifact_id = ?", (artifact_id,))
        conn.execute("DELETE FROM raw_artifacts WHERE id = ?", (artifact_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    removed_files = [_remove_data_file(path) for path in paths_to_remove]
    return EvidenceDeleteResponse(deleted=True, evidence_id=evidence_id, artifact_id=artifact_id, removed_files=removed_files)


def _remove_data_file(path: str) -> str:
    data_root = DATA_DIR.resolve()
    resolved = Path(path).resolve()
    if data_root != resolved and data_root not in resolved.parents:
        raise ValueError(f"Refusing to remove outside data directory: {resolved}")
    if resolved.exists() and resolved.is_file():
        resolved.unlink()
    return str(resolved)
