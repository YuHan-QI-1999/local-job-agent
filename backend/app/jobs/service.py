from __future__ import annotations

import json
import uuid
from app.db.session import get_connection
from app.evidence.service import delete_evidence, get_evidence_item, utc_now
from app.jobs.parser import extract_company_name, list_to_json, parse_job_text
from app.schemas.jobs import JobClearResponse, JobPostResponse, JobPostVersionResponse
from app.storage.hash import sha256_text, short_hash


def parse_evidence_as_job(evidence_id: str) -> JobPostResponse:
    evidence = get_evidence_item(evidence_id)
    parsed = parse_job_text(evidence.body_text, fallback_title=evidence.title)
    now = utc_now()
    content_hash = sha256_text(evidence.body_text)
    job_id = resolve_job_id(evidence.source_url, content_hash, parsed.title)

    conn = get_connection()
    try:
        existing = conn.execute("SELECT * FROM job_posts WHERE id = ?", (job_id,)).fetchone()
        if existing is None and evidence.source_url:
            existing = conn.execute("SELECT * FROM job_posts WHERE source_url = ? ORDER BY first_seen_at ASC LIMIT 1", (evidence.source_url,)).fetchone()
            if existing is not None:
                job_id = existing["id"]
        if existing is None and not evidence.source_url:
            existing = conn.execute("SELECT * FROM job_posts WHERE content_hash = ? ORDER BY first_seen_at ASC LIMIT 1", (content_hash,)).fetchone()
            if existing is not None:
                job_id = existing["id"]
        status = "new" if existing is None else ("active" if existing["content_hash"] == content_hash else "updated")
        conn.execute(
            """
            INSERT INTO job_posts
            (id, evidence_item_id, title, company_name_raw, location, city, salary_text,
             education, experience, job_type, description, duties_json, requirements_json,
             nice_to_have_json, skills_json, source_url, posted_at, first_seen_at, last_seen_at,
             status, content_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL,
                    COALESCE((SELECT first_seen_at FROM job_posts WHERE id = ?), ?), ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              evidence_item_id = excluded.evidence_item_id,
              title = excluded.title,
              company_name_raw = excluded.company_name_raw,
              location = excluded.location,
              city = excluded.city,
              salary_text = excluded.salary_text,
              education = excluded.education,
              experience = excluded.experience,
              job_type = excluded.job_type,
              description = excluded.description,
              duties_json = excluded.duties_json,
              requirements_json = excluded.requirements_json,
              nice_to_have_json = excluded.nice_to_have_json,
              skills_json = excluded.skills_json,
              source_url = excluded.source_url,
              last_seen_at = excluded.last_seen_at,
              status = excluded.status,
              content_hash = excluded.content_hash
            """,
            (
                job_id,
                evidence_id,
                parsed.title,
                parsed.company_name_raw,
                parsed.location,
                parsed.city,
                parsed.salary_text,
                parsed.education,
                parsed.experience,
                parsed.job_type,
                parsed.description,
                list_to_json(parsed.duties),
                list_to_json(parsed.requirements),
                list_to_json(parsed.nice_to_have),
                list_to_json(parsed.skills),
                evidence.source_url,
                job_id,
                now,
                now,
                status,
                content_hash,
            ),
        )
        insert_job_version(conn, job_id, evidence_id, content_hash, parsed, now)
        conn.commit()
    finally:
        conn.close()
    return get_job(job_id)


def resolve_job_id(source_url: str | None, content_hash: str, title: str) -> str:
    if source_url:
        return f"job_url_{short_hash(source_url)}"
    return f"job_{short_hash(title + content_hash)}"


def clear_all_jobs() -> JobClearResponse:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT DISTINCT evidence_item_id FROM job_posts").fetchall()
        deleted_jobs = conn.execute("SELECT COUNT(*) FROM job_posts").fetchone()[0]
    finally:
        conn.close()

    removed_files: list[str] = []
    deleted_evidence = 0
    for row in rows:
        result = delete_evidence(row["evidence_item_id"])
        deleted_evidence += int(result.deleted)
        removed_files.extend(result.removed_files)

    conn = get_connection()
    try:
        platforms = ("boss", "liepin", "zhaopin")
        cancelled_browser_tasks = conn.execute(
            "SELECT COUNT(*) FROM browser_tasks WHERE platform IN (?, ?, ?)", platforms
        ).fetchone()[0]
        conn.execute("DELETE FROM browser_tasks WHERE platform IN (?, ?, ?)", platforms)
        cleared_search_runs = conn.execute("SELECT COUNT(*) FROM daily_search_runs").fetchone()[0]
        conn.execute("DELETE FROM daily_search_runs")
        conn.execute("DELETE FROM search_plans")
        conn.commit()
    finally:
        conn.close()
    return JobClearResponse(
        deleted_jobs=deleted_jobs, deleted_evidence=deleted_evidence,
        cancelled_browser_tasks=cancelled_browser_tasks, cleared_search_runs=cleared_search_runs,
        removed_files=list(dict.fromkeys(removed_files)),
    )


def insert_job_version(conn, job_id: str, evidence_id: str, content_hash: str, parsed, observed_at: str) -> None:
    version_id = f"jobver_{short_hash(job_id + content_hash)}"
    snapshot = {
        "title": parsed.title,
        "company_name_raw": parsed.company_name_raw,
        "location": parsed.location,
        "city": parsed.city,
        "salary_text": parsed.salary_text,
        "education": parsed.education,
        "experience": parsed.experience,
        "job_type": parsed.job_type,
        "duties": parsed.duties,
        "requirements": parsed.requirements,
        "nice_to_have": parsed.nice_to_have,
        "skills": parsed.skills,
    }
    conn.execute(
        """
        INSERT OR IGNORE INTO job_post_versions
        (id, job_post_id, evidence_item_id, content_hash, title, snapshot_json, observed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (version_id, job_id, evidence_id, content_hash, parsed.title, json.dumps(snapshot, ensure_ascii=False), observed_at),
    )


def row_to_job(row) -> JobPostResponse:
    company_name = row["company_name_raw"] or extract_company_name(row["description"])
    return JobPostResponse(
        id=row["id"],
        evidence_item_id=row["evidence_item_id"],
        title=row["title"],
        company_name_raw=company_name,
        location=row["location"],
        city=row["city"],
        salary_text=row["salary_text"],
        education=row["education"],
        experience=row["experience"],
        job_type=row["job_type"],
        description=row["description"],
        duties=json.loads(row["duties_json"]),
        requirements=json.loads(row["requirements_json"]),
        nice_to_have=json.loads(row["nice_to_have_json"]),
        skills=json.loads(row["skills_json"]),
        source_url=row["source_url"],
        posted_at=row["posted_at"],
        status=row["status"],
        review_status=row["review_status"],
        first_seen_at=row["first_seen_at"],
        last_seen_at=row["last_seen_at"],
    )


def row_to_job_version(row) -> JobPostVersionResponse:
    return JobPostVersionResponse(
        id=row["id"],
        job_post_id=row["job_post_id"],
        evidence_item_id=row["evidence_item_id"],
        content_hash=row["content_hash"],
        title=row["title"],
        snapshot=json.loads(row["snapshot_json"]),
        observed_at=row["observed_at"],
    )


def list_jobs(
    limit: int = 100,
    query: str | None = None,
    company: str | None = None,
    city: str | None = None,
    skill: str | None = None,
    review_status: str | None = None,
    sort: str = "first_seen_desc",
) -> list[JobPostResponse]:
    where = []
    params: list[object] = []
    if query:
        where.append("(title LIKE ? OR description LIKE ? OR requirements_json LIKE ?)")
        pattern = f"%{query}%"
        params.extend([pattern, pattern, pattern])
    if company:
        where.append("company_name_raw LIKE ?")
        params.append(f"%{company}%")
    if city:
        where.append("(city LIKE ? OR location LIKE ?)")
        params.extend([f"%{city}%", f"%{city}%"])
    if skill:
        where.append("skills_json LIKE ?")
        params.append(f"%{skill}%")
    if review_status:
        where.append("review_status=?")
        params.append(review_status)
    order_by = {
        "first_seen_desc": "first_seen_at DESC",
        "first_seen_asc": "first_seen_at ASC",
        "title_asc": "title ASC",
        "company_asc": "company_name_raw ASC, title ASC",
    }.get(sort, "first_seen_at DESC")
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    conn = get_connection()
    try:
        rows = conn.execute(
            f"SELECT * FROM job_posts {where_sql} ORDER BY {order_by} LIMIT ?",
            (*params, limit),
        ).fetchall()
        return [row_to_job(row) for row in rows]
    finally:
        conn.close()


def get_job(job_id: str) -> JobPostResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM job_posts WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(job_id)
        return row_to_job(row)
    finally:
        conn.close()


def update_job_review_status(job_id: str, review_status: str, reason: str | None = None,
                             target_id: str | None = None) -> JobPostResponse:
    if review_status not in {"inbox", "shortlisted", "ignored"}:
        raise ValueError(f"invalid review status: {review_status}")
    get_job(job_id)
    conn = get_connection()
    try:
        conn.execute("UPDATE job_posts SET review_status=? WHERE id=?", (review_status, job_id))
        if reason:
            conn.execute(
                "INSERT INTO job_feedback (id, job_post_id, target_id, feedback_type, reason, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (f"feedback_{uuid.uuid4().hex[:16]}", job_id, target_id, review_status, reason.strip(), utc_now()),
            )
        conn.commit()
    finally:
        conn.close()
    return get_job(job_id)


def list_job_versions(job_id: str) -> list[JobPostVersionResponse]:
    get_job(job_id)
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM job_post_versions WHERE job_post_id = ? ORDER BY observed_at DESC",
            (job_id,),
        ).fetchall()
        return [row_to_job_version(row) for row in rows]
    finally:
        conn.close()
