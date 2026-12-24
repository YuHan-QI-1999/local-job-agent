from __future__ import annotations

import json
import uuid
from app.db.session import get_connection
from app.evidence.service import delete_evidence, get_evidence_item, utc_now
from app.jobs.application_links import fresh, listing_url, official_identity, vacancy_id
from app.jobs.fields import labelled_city, recruitment
from app.jobs.parser import SKILL_KEYWORDS, extract_company_name, list_to_json, parse_job_text
from app.jobs.relevance import contains_term, title_matches_role
from app.schemas.jobs import JobClearResponse, JobPostResponse, JobPostVersionResponse
from app.storage.hash import sha256_text, short_hash


def parse_evidence_as_job(evidence_id: str) -> JobPostResponse:
    evidence = get_evidence_item(evidence_id)
    parsed = parse_job_text(evidence.body_text, fallback_title=evidence.title)
    now = utc_now()
    content_hash = sha256_text(evidence.body_text)
    url = listing_url(evidence.source_url) if evidence.source_url else None
    identity = official_identity(url, parsed.company_name_raw)
    job_id = resolve_job_id(url, content_hash, parsed.title)

    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT * FROM job_posts WHERE id = ?", (job_id,)).fetchone()
        if existing is None and evidence.source_url:
            existing = conn.execute("SELECT * FROM job_posts WHERE source_url = ? ORDER BY first_seen_at ASC LIMIT 1", (evidence.source_url,)).fetchone()
            if existing is not None:
                job_id = existing["id"]
        if existing is None and identity:
            # Only attach to a single unambiguous legacy record. Never merge user records.
            matches = [row for row in conn.execute(
                "SELECT * FROM job_posts WHERE company_name_raw=? AND (external_job_id=? OR external_job_id IS NULL)",
                (parsed.company_name_raw, identity[2]),
            ) if official_identity(row["source_url"], parsed.company_name_raw) == identity]
            if len(matches) == 1:
                existing = matches[0]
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
                url,
                job_id,
                now,
                now,
                status,
                content_hash,
            ),
        )
        conn.execute("UPDATE job_posts SET detail_fetched_at=? WHERE id=?", (now, job_id))
        if (existing is None or existing["content_hash"] != content_hash
                or (url and listing_url(existing["source_url"] or "") != url)):
            conn.execute("""UPDATE job_posts SET external_job_id=?, application_status='unchecked',
                         verified_at=NULL, verification_reason=NULL, apply_url=NULL,
                         detail_url=NULL, check_started_at=NULL WHERE id=?""",
                         (vacancy_id(evidence.source_url), job_id))
        insert_job_version(conn, job_id, evidence_id, content_hash, parsed, now)
        conn.commit()
    finally:
        conn.close()
    return get_job(job_id)


def resolve_job_id(source_url: str | None, content_hash: str, title: str) -> str:
    if source_url:
        return f"job_url_{short_hash(listing_url(source_url))}"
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
    # Correct old parser output without rewriting the user's evidence or snapshots.
    description = row["description"]
    city = labelled_city(description)
    facts = recruitment(row["title"], description, row["source_url"])
    skills = [skill for skill in json.loads(row["skills_json"])
              if skill not in SKILL_KEYWORDS or contains_term(description, skill)]
    status = row["application_status"]
    reason = row["verification_reason"]
    if status == "verified" and not row["apply_url"]:
        status, reason = "unchecked", "缺少申请入口，请重新核实"
    if status == "verified" and not fresh(row["verified_at"]):
        status, reason = "unchecked", "上次验证已超过 24 小时，请重新核实"
    if status == "checking" and not fresh(row["check_started_at"], minutes=3):
        status, reason = "unavailable", "上次检查中断，请重试"
    return JobPostResponse(
        personal_status=row["personal_status"], personal_checked_at=row["personal_checked_at"],
        application_status=status, verification_reason=reason, verified_at=row["verified_at"],
        apply_url=row["apply_url"] if status == "verified" else None, detail_url=row["detail_url"],
        external_job_id=row["external_job_id"] or vacancy_id(row["source_url"]),
        id=row["id"],
        evidence_item_id=row["evidence_item_id"],
        title=row["title"],
        company_name_raw=company_name,
        location=city or row["location"],
        city=city or row["city"],
        salary_text=row["salary_text"],
        education=row["education"],
        experience=row["experience"],
        job_type=facts.label or (row["job_type"] if row["job_type"] not in ("实习", "实习生") else None),
        candidate_channel=facts.channel, employment_type=facts.employment, type_evidence=facts.evidence,
        description=row["description"],
        duties=json.loads(row["duties_json"]),
        requirements=json.loads(row["requirements_json"]),
        nice_to_have=json.loads(row["nice_to_have_json"]),
        skills=skills,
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


def status_group(status: str) -> str:
    if status in {"closed", "broken"}:
        return "invalid"
    return status if status in {"verified", "login_required"} else "pending"


def list_jobs(
    limit: int | None = 100,
    query: str | None = None,
    company: str | None = None,
    city: str | None = None,
    skill: str | None = None,
    review_status: str | None = None,
    sort: str = "first_seen_desc",
    offset: int = 0,
    application_status: str | None = None,
) -> list[JobPostResponse]:
    where = []
    params: list[object] = []
    terms = list(dict.fromkeys((query or "").split()))
    if company:
        where.append("instr(lower(company_name_raw), lower(?)) > 0")
        params.append(company)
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
        sql = f"SELECT * FROM job_posts {where_sql} ORDER BY {order_by}, id"
        if not terms and not city and not skill and not application_status:
            rows = conn.execute(sql + " LIMIT ? OFFSET ?", (*params, limit if limit is not None else -1, offset))
            return [row_to_job(row) for row in rows]
        rows = conn.execute(sql, params)
        results = []
        for row in rows:
            job = row_to_job(row)
            if application_status:
                if application_status not in {job.application_status, status_group(job.application_status)}:
                    continue
            if city and city not in (job.city or job.location or ""):
                continue
            if skill and not any(contains_term(value, skill) for value in job.skills):
                continue
            if terms:
                body = f"{job.company_name_raw or ''} {job.city or ''} {job.description}"
                if not all(title_matches_role(job.title, term) or contains_term(body, term) for term in terms):
                    continue
            results.append(job)
            if limit is not None and len(results) >= offset + limit and sort != "relevance":
                break
        if sort == "relevance" and terms:
            results.sort(key=lambda job: sum(title_matches_role(job.title, term) for term in terms), reverse=True)
        return results[offset:offset + limit if limit is not None else None]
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
