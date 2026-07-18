from __future__ import annotations

import json
from pathlib import Path

from app.core.paths import DATA_DIR
from app.db.session import get_connection
from app.evidence.service import import_text_evidence, utc_now
from app.resumes.parser import parse_resume_profile
from app.schemas.evidence import TextImportRequest
from app.schemas.resumes import (
    ResumeDeleteResponse,
    ResumeFactDiffItem,
    ResumeFactResponse,
    ResumeFactUpsertRequest,
    ResumeImportRequest,
    ResumeProfileDiffItem,
    ResumeResponse,
    ResumeVersionDiffResponse,
    ResumeVersionResponse,
)
from app.storage.hash import sha256_text, short_hash


VALID_FACT_STATUSES = {"confirmed", "inferred", "denied"}


def import_resume(payload: ResumeImportRequest) -> ResumeResponse:
    evidence = import_text_evidence(
        TextImportRequest(
            title=f"Resume: {payload.name}",
            text=payload.text,
            source_type="user_upload",
            item_type="resume",
        )
    )
    now = utc_now()
    resume_id = f"res_{short_hash(payload.name + payload.text + now)}"
    profile = parse_resume_profile(payload.text)
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO resumes
            (id, name, artifact_id, raw_text, profile_json, target_direction, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                resume_id,
                payload.name,
                evidence.artifact_id,
                payload.text,
                json.dumps(profile, ensure_ascii=False),
                payload.target_direction,
                now,
                now,
            ),
        )
        insert_resume_version(
            conn,
            resume_id=resume_id,
            artifact_id=evidence.artifact_id,
            version_type="imported",
            summary="Initial resume import",
            raw_text=payload.text,
            profile=profile,
            facts=[],
            created_at=now,
        )
        conn.commit()
    finally:
        conn.close()
    for skill in profile.get("skills", []):
        upsert_resume_fact(
            resume_id,
            ResumeFactUpsertRequest(fact_type="skill", value=skill, status="inferred", source="resume_parser"),
        )
    return get_resume(resume_id)


def row_to_resume(row) -> ResumeResponse:
    return ResumeResponse(
        id=row["id"],
        name=row["name"],
        raw_text=row["raw_text"],
        profile=json.loads(row["profile_json"]),
        facts=list_resume_facts(row["id"]),
        target_direction=row["target_direction"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_resumes(limit: int = 100) -> list[ResumeResponse]:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM resumes ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [row_to_resume(row) for row in rows]
    finally:
        conn.close()


def get_resume(resume_id: str) -> ResumeResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()
        if row is None:
            raise KeyError(resume_id)
        return row_to_resume(row)
    finally:
        conn.close()


def delete_resume(resume_id: str) -> ResumeDeleteResponse:
    conn = get_connection()
    paths_to_remove: list[str] = []
    artifact_id: str | None = None
    try:
        row = conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()
        if row is None:
            raise KeyError(resume_id)
        artifact_id = row["artifact_id"]

        if artifact_id:
            artifact_row = conn.execute(
                """
                SELECT ra.raw_text_path AS raw_text_path,
                       ss.snapshot_path AS snapshot_path
                FROM raw_artifacts ra
                LEFT JOIN source_snapshots ss ON ss.artifact_id = ra.id
                WHERE ra.id = ?
                """,
                (artifact_id,),
            ).fetchone()
            if artifact_row is not None:
                if artifact_row["raw_text_path"]:
                    paths_to_remove.append(artifact_row["raw_text_path"])
                if artifact_row["snapshot_path"] and artifact_row["snapshot_path"] != artifact_row["raw_text_path"]:
                    paths_to_remove.append(artifact_row["snapshot_path"])

        export_rows = conn.execute("SELECT content_path FROM resume_exports WHERE resume_id = ?", (resume_id,)).fetchall()
        paths_to_remove.extend(row["content_path"] for row in export_rows if row["content_path"])
        match_evidence_rows = conn.execute(
            """
            SELECT ei.id AS evidence_item_id,
                   ei.artifact_id AS artifact_id,
                   ra.raw_text_path AS raw_text_path,
                   ss.snapshot_path AS snapshot_path
            FROM match_reports mr
            JOIN evidence_items ei ON ei.id = mr.evidence_item_id
            JOIN raw_artifacts ra ON ra.id = ei.artifact_id
            LEFT JOIN source_snapshots ss ON ss.artifact_id = ra.id
            WHERE mr.resume_id = ? AND mr.evidence_item_id IS NOT NULL
            """,
            (resume_id,),
        ).fetchall()
        match_evidence_ids = [row["evidence_item_id"] for row in match_evidence_rows]
        match_artifact_ids = [row["artifact_id"] for row in match_evidence_rows]
        for match_row in match_evidence_rows:
            if match_row["raw_text_path"]:
                paths_to_remove.append(match_row["raw_text_path"])
            if match_row["snapshot_path"] and match_row["snapshot_path"] != match_row["raw_text_path"]:
                paths_to_remove.append(match_row["snapshot_path"])

        now = utc_now()
        conn.execute("DELETE FROM resume_exports WHERE resume_id = ?", (resume_id,))
        conn.execute("DELETE FROM resume_optimization_reports WHERE resume_id = ?", (resume_id,))
        conn.execute("DELETE FROM preparation_reports WHERE resume_id = ?", (resume_id,))
        conn.execute("DELETE FROM match_reports WHERE resume_id = ?", (resume_id,))
        for evidence_id in match_evidence_ids:
            conn.execute("DELETE FROM rag_embeddings WHERE chunk_id IN (SELECT id FROM evidence_chunks WHERE evidence_item_id = ?)", (evidence_id,))
            conn.execute("DELETE FROM evidence_chunks WHERE evidence_item_id = ?", (evidence_id,))
            conn.execute("DELETE FROM evidence_items WHERE id = ?", (evidence_id,))
        for match_artifact_id in match_artifact_ids:
            conn.execute("DELETE FROM source_snapshots WHERE artifact_id = ?", (match_artifact_id,))
            conn.execute("DELETE FROM raw_artifacts WHERE id = ?", (match_artifact_id,))
        conn.execute("DELETE FROM resume_facts WHERE resume_id = ?", (resume_id,))
        conn.execute(
            """
            UPDATE applications
            SET resume_id = NULL,
                materials_json = '{}',
                updated_at = ?
            WHERE resume_id = ?
            """,
            (now, resume_id),
        )
        conn.execute("DELETE FROM resumes WHERE id = ?", (resume_id,))
        if artifact_id:
            conn.execute(
                """
                DELETE FROM rag_embeddings
                WHERE chunk_id IN (
                  SELECT ec.id
                  FROM evidence_chunks ec
                  JOIN evidence_items ei ON ei.id = ec.evidence_item_id
                  WHERE ei.artifact_id = ?
                )
                """,
                (artifact_id,),
            )
            conn.execute(
                """
                DELETE FROM evidence_chunks
                WHERE evidence_item_id IN (SELECT id FROM evidence_items WHERE artifact_id = ?)
                """,
                (artifact_id,),
            )
            conn.execute("DELETE FROM evidence_items WHERE artifact_id = ?", (artifact_id,))
            conn.execute("DELETE FROM source_snapshots WHERE artifact_id = ?", (artifact_id,))
            conn.execute("DELETE FROM raw_artifacts WHERE id = ?", (artifact_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    removed_files = [_remove_data_file(path) for path in dict.fromkeys(paths_to_remove)]
    return ResumeDeleteResponse(deleted=True, resume_id=resume_id, artifact_id=artifact_id, removed_files=removed_files)


def validate_fact_payload(payload: ResumeFactUpsertRequest) -> ResumeFactUpsertRequest:
    status = payload.status.strip()
    if status not in VALID_FACT_STATUSES:
        raise ValueError("fact status must be confirmed, inferred, or denied")
    return ResumeFactUpsertRequest(
        fact_type=payload.fact_type.strip(),
        value=payload.value.strip(),
        status=status,
        source=payload.source.strip() if payload.source else None,
        note=payload.note.strip() if payload.note else None,
    )


def upsert_resume_fact(resume_id: str, payload: ResumeFactUpsertRequest) -> ResumeFactResponse:
    get_resume_without_facts(resume_id)
    normalized = validate_fact_payload(payload)
    now = utc_now()
    fact_id = f"fact_{short_hash(resume_id + normalized.fact_type.lower() + normalized.value.lower())}"
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO resume_facts
            (id, resume_id, fact_type, value, status, source, note, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              status = excluded.status,
              source = excluded.source,
              note = excluded.note,
              updated_at = excluded.updated_at
            """,
            (
                fact_id,
                resume_id,
                normalized.fact_type,
                normalized.value,
                normalized.status,
                normalized.source,
                normalized.note,
                now,
                now,
            ),
        )
        sync_resume_fact_chunk(conn, resume_id, fact_id, normalized)
        resume_row = conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()
        fact_rows = conn.execute("SELECT * FROM resume_facts WHERE resume_id = ? ORDER BY updated_at DESC", (resume_id,)).fetchall()
        insert_resume_version(
            conn,
            resume_id=resume_id,
            artifact_id=resume_row["artifact_id"],
            version_type="fact_upsert",
            summary=f"{normalized.status} {normalized.fact_type}: {normalized.value}",
            raw_text=resume_row["raw_text"],
            profile=json.loads(resume_row["profile_json"]),
            facts=[fact_row_to_dict(row) for row in fact_rows],
            created_at=now,
        )
        conn.commit()
    finally:
        conn.close()
    return get_resume_fact(fact_id)


def sync_resume_fact_chunk(
    conn,
    resume_id: str,
    fact_id: str,
    fact: ResumeFactUpsertRequest,
) -> None:
    row = conn.execute(
        """
        SELECT ei.id AS evidence_item_id
        FROM resumes r
        JOIN evidence_items ei ON ei.artifact_id = r.artifact_id
        WHERE r.id = ?
        ORDER BY ei.created_at ASC
        LIMIT 1
        """,
        (resume_id,),
    ).fetchone()
    if row is None:
        return
    text = render_resume_fact_chunk(fact)
    conn.execute(
        """
        INSERT INTO evidence_chunks
        (id, evidence_item_id, chunk_index, text, embedding_id, metadata_json)
        VALUES (?, ?, ?, ?, NULL, ?)
        ON CONFLICT(id) DO UPDATE SET
          text = excluded.text,
          metadata_json = excluded.metadata_json
        """,
        (
            f"chk_fact_{short_hash(fact_id)}",
            row["evidence_item_id"],
            10_000,
            text,
            json.dumps(
                {
                    "derived_type": "resume_fact",
                    "resume_id": resume_id,
                    "fact_id": fact_id,
                    "status": fact.status,
                    "fact_type": fact.fact_type,
                },
                ensure_ascii=False,
            ),
        ),
    )


def render_resume_fact_chunk(fact: ResumeFactUpsertRequest) -> str:
    parts = [
        "Resume fact",
        f"status: {fact.status}",
        f"type: {fact.fact_type}",
        f"value: {fact.value}",
    ]
    if fact.source:
        parts.append(f"source: {fact.source}")
    if fact.note:
        parts.append(f"note: {fact.note}")
    if fact.status == "denied":
        parts.append("guardrail: do not claim this fact without new user confirmation")
    return "\n".join(parts)


def insert_resume_version(
    conn,
    *,
    resume_id: str,
    artifact_id: str | None,
    version_type: str,
    summary: str,
    raw_text: str,
    profile: dict,
    facts: list[dict],
    created_at: str,
) -> None:
    payload_hash = sha256_text(raw_text + json.dumps(profile, ensure_ascii=False, sort_keys=True) + json.dumps(facts, ensure_ascii=False, sort_keys=True))
    version_id = f"resver_{short_hash(resume_id + version_type + payload_hash)}"
    conn.execute(
        """
        INSERT OR IGNORE INTO resume_versions
        (id, resume_id, artifact_id, version_type, summary, raw_text_hash, profile_json, facts_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            version_id,
            resume_id,
            artifact_id,
            version_type,
            summary,
            sha256_text(raw_text),
            json.dumps(profile, ensure_ascii=False),
            json.dumps(facts, ensure_ascii=False),
            created_at,
        ),
    )


def list_resume_facts(resume_id: str, status: str | None = None) -> list[ResumeFactResponse]:
    conn = get_connection()
    try:
        if status:
            rows = conn.execute(
                "SELECT * FROM resume_facts WHERE resume_id = ? AND status = ? ORDER BY updated_at DESC",
                (resume_id, status),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM resume_facts WHERE resume_id = ? ORDER BY updated_at DESC",
                (resume_id,),
            ).fetchall()
        return [row_to_fact(row) for row in rows]
    finally:
        conn.close()


def get_resume_fact(fact_id: str) -> ResumeFactResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM resume_facts WHERE id = ?", (fact_id,)).fetchone()
        if row is None:
            raise KeyError(fact_id)
        return row_to_fact(row)
    finally:
        conn.close()


def list_resume_versions(resume_id: str) -> list[ResumeVersionResponse]:
    get_resume_without_facts(resume_id)
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM resume_versions WHERE resume_id = ? ORDER BY created_at DESC",
            (resume_id,),
        ).fetchall()
        return [row_to_resume_version(row) for row in rows]
    finally:
        conn.close()


def get_resume_version_diff(
    resume_id: str,
    from_version_id: str | None = None,
    to_version_id: str | None = None,
) -> ResumeVersionDiffResponse:
    versions = list_resume_versions(resume_id)
    if len(versions) < 2 and (from_version_id is None or to_version_id is None):
        raise ValueError("at least two resume versions are required for a diff")

    version_by_id = {version.id: version for version in versions}
    if from_version_id is None and to_version_id is None:
        to_version = versions[0]
        from_version = versions[1]
    elif from_version_id is not None and to_version_id is not None:
        try:
            from_version = version_by_id[from_version_id]
            to_version = version_by_id[to_version_id]
        except KeyError as exc:
            raise KeyError(str(exc)) from exc
    else:
        raise ValueError("from_version_id and to_version_id must be provided together")

    profile_changes = diff_profiles(from_version.profile, to_version.profile)
    fact_changes = diff_facts(from_version.facts, to_version.facts)
    counts = {"added": 0, "removed": 0, "changed": 0}
    for item in fact_changes:
        counts[item.change_type] = counts.get(item.change_type, 0) + 1

    return ResumeVersionDiffResponse(
        resume_id=resume_id,
        from_version_id=from_version.id,
        to_version_id=to_version.id,
        from_summary=from_version.summary,
        to_summary=to_version.summary,
        profile_changes=profile_changes,
        fact_changes=fact_changes,
        fact_change_counts=counts,
    )


def diff_profiles(before: dict, after: dict) -> list[ResumeProfileDiffItem]:
    changes: list[ResumeProfileDiffItem] = []
    for field in sorted(set(before) | set(after)):
        before_value = before.get(field)
        after_value = after.get(field)
        if before_value != after_value:
            changes.append(ResumeProfileDiffItem(field=field, before=before_value, after=after_value))
    return changes


def diff_facts(before: list[dict], after: list[dict]) -> list[ResumeFactDiffItem]:
    before_map = {fact_diff_key(fact): fact for fact in before}
    after_map = {fact_diff_key(fact): fact for fact in after}
    changes: list[ResumeFactDiffItem] = []
    for key in sorted(set(before_map) | set(after_map)):
        before_fact = before_map.get(key)
        after_fact = after_map.get(key)
        fact = after_fact or before_fact or {}
        if before_fact is None:
            changes.append(
                ResumeFactDiffItem(
                    change_type="added",
                    fact_type=fact.get("fact_type", ""),
                    value=fact.get("value", ""),
                    before=None,
                    after=after_fact,
                )
            )
        elif after_fact is None:
            changes.append(
                ResumeFactDiffItem(
                    change_type="removed",
                    fact_type=fact.get("fact_type", ""),
                    value=fact.get("value", ""),
                    before=before_fact,
                    after=None,
                )
            )
        elif comparable_fact(before_fact) != comparable_fact(after_fact):
            changes.append(
                ResumeFactDiffItem(
                    change_type="changed",
                    fact_type=fact.get("fact_type", ""),
                    value=fact.get("value", ""),
                    before=before_fact,
                    after=after_fact,
                )
            )
    return changes


def fact_diff_key(fact: dict) -> tuple[str, str]:
    return (str(fact.get("fact_type", "")).lower(), str(fact.get("value", "")).lower())


def comparable_fact(fact: dict) -> dict:
    return {
        "status": fact.get("status"),
        "source": fact.get("source"),
        "note": fact.get("note"),
    }


def get_resume_without_facts(resume_id: str) -> ResumeResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()
        if row is None:
            raise KeyError(resume_id)
        return ResumeResponse(
            id=row["id"],
            name=row["name"],
            raw_text=row["raw_text"],
            profile=json.loads(row["profile_json"]),
            facts=[],
            target_direction=row["target_direction"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
    finally:
        conn.close()


def row_to_fact(row) -> ResumeFactResponse:
    return ResumeFactResponse(
        id=row["id"],
        resume_id=row["resume_id"],
        fact_type=row["fact_type"],
        value=row["value"],
        status=row["status"],
        source=row["source"],
        note=row["note"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def row_to_resume_version(row) -> ResumeVersionResponse:
    return ResumeVersionResponse(
        id=row["id"],
        resume_id=row["resume_id"],
        artifact_id=row["artifact_id"],
        version_type=row["version_type"],
        summary=row["summary"],
        raw_text_hash=row["raw_text_hash"],
        profile=json.loads(row["profile_json"]),
        facts=json.loads(row["facts_json"]),
        created_at=row["created_at"],
    )


def fact_row_to_dict(row) -> dict:
    return {
        "id": row["id"],
        "resume_id": row["resume_id"],
        "fact_type": row["fact_type"],
        "value": row["value"],
        "status": row["status"],
        "source": row["source"],
        "note": row["note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _remove_data_file(path: str) -> str:
    data_root = DATA_DIR.resolve()
    resolved = Path(path).resolve()
    if data_root != resolved and data_root not in resolved.parents:
        raise ValueError(f"Refusing to remove outside data directory: {resolved}")
    if resolved.exists() and resolved.is_file():
        resolved.unlink()
    return str(resolved)
