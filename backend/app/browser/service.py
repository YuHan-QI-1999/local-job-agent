from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import uuid
import urllib.parse
from datetime import datetime, timedelta, timezone

from app.connectors.base import RawFetchResult
from app.db.session import get_connection
from app.evidence.service import import_fetch_result, utc_now
from app.jobs.service import parse_evidence_as_job
from app.interview.service import create_interview_report_from_evidence, link_report_to_target
from app.schemas.browser import (
    BrowserCaptureRequest,
    BrowserCaptureResponse,
    BrowserEventRequest,
    BrowserPairResponse,
    BrowserPairStatusResponse,
    BrowserDisconnectResponse,
    BrowserTaskCreateRequest,
    BrowserTaskEventResponse,
    BrowserTaskResponse,
)
from app.storage.file_store import write_screenshot


PLATFORM_DOMAINS = {
    "boss": ("zhipin.com",),
    "liepin": ("liepin.com",),
    "zhaopin": ("zhaopin.com",),
    "nowcoder": ("nowcoder.com",),
    # Domains are supplied per task and verified against the company's saved
    # career URL; this platform is intentionally not tied to one vendor.
    "company_official": (),
}
CONNECTOR_TO_PLATFORM = {
    "boss_browser": "boss",
    "liepin_browser": "liepin",
    "zhaopin_browser": "zhaopin",
    "company_official_browser": "company_official",
}
SUPPORTED_MODES = {"condition_form", "search_url", "current_page"}


def create_pairing(name: str, expires_in_days: int | None = None) -> BrowserPairResponse:
    token = secrets.token_urlsafe(32)
    pairing_id = f"browser_{uuid.uuid4().hex[:16]}"
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=expires_in_days) if expires_in_days else None
    conn = get_connection()
    try:
        conn.execute("UPDATE browser_pairings SET status='revoked' WHERE name=? AND status='active'", (name,))
        conn.execute(
            """INSERT INTO browser_pairings
            (id, name, token_hash, status, created_at, expires_at)
            VALUES (?, ?, ?, 'active', ?, ?)""",
            (pairing_id, name, _token_hash(token), now.isoformat(), expires_at.isoformat() if expires_at else None),
        )
        conn.commit()
    finally:
        conn.close()
    return BrowserPairResponse(pairing_id=pairing_id, token=token, expires_at=expires_at.isoformat() if expires_at else None)


def get_pairing_status() -> BrowserPairStatusResponse:
    now = utc_now()
    conn = get_connection()
    try:
        row = conn.execute(
            """SELECT * FROM browser_pairings
            WHERE status='active' AND (expires_at IS NULL OR expires_at > ?)
            ORDER BY created_at DESC LIMIT 1""",
            (now,),
        ).fetchone()
        if row is None:
            return BrowserPairStatusResponse(state="not_configured")
        return BrowserPairStatusResponse(
            state="connected" if row["last_seen_at"] else "waiting_verification",
            pairing_id=row["id"], name=row["name"], created_at=row["created_at"],
            last_seen_at=row["last_seen_at"], expires_at=row["expires_at"],
        )
    finally:
        conn.close()


def disconnect_pairing(pairing_id: str) -> BrowserDisconnectResponse:
    conn = get_connection()
    try:
        cursor = conn.execute("UPDATE browser_pairings SET status='revoked' WHERE id=? AND status='active'", (pairing_id,))
        if cursor.rowcount == 0:
            raise KeyError(pairing_id)
        conn.commit()
    finally:
        conn.close()
    return BrowserDisconnectResponse(disconnected=True, pairing_id=pairing_id)


def authenticate_browser(token: str | None) -> str:
    if not token:
        raise PermissionError("missing browser pairing token")
    now = utc_now()
    conn = get_connection()
    try:
        row = conn.execute(
            """SELECT id FROM browser_pairings
            WHERE token_hash=? AND status='active' AND (expires_at IS NULL OR expires_at > ?)""",
            (_token_hash(token), now),
        ).fetchone()
        if row is None:
            raise PermissionError("invalid or expired browser pairing token")
        # A successfully verified local extension remains paired until the user
        # explicitly disconnects it. This also upgrades older expiring pairings.
        conn.execute("UPDATE browser_pairings SET last_seen_at=?, expires_at=NULL WHERE id=?", (now, row["id"]))
        conn.commit()
        return row["id"]
    finally:
        conn.close()


def create_browser_task(payload: BrowserTaskCreateRequest) -> BrowserTaskResponse:
    platform = payload.platform.strip().lower()
    mode = payload.mode.strip().lower()
    if platform not in PLATFORM_DOMAINS:
        raise ValueError(f"unsupported browser platform: {platform}")
    if mode not in SUPPORTED_MODES:
        raise ValueError(f"unsupported browser mode: {mode}")
    task_id = f"btask_{uuid.uuid4().hex[:16]}"
    now = utc_now()
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE browser_tasks SET status='cancelled', updated_at=? WHERE platform=? AND mode=? AND status='ready'",
            (now, platform, mode),
        )
        conn.execute(
            """INSERT INTO browser_tasks
            (id, search_plan_step_id, platform, mode, query_json, status, max_pages, max_jobs,
             requires_user_action, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'ready', ?, ?, 0, ?, ?)""",
            (
                task_id, payload.search_plan_step_id, platform, mode,
                json.dumps(payload.query, ensure_ascii=False), payload.max_pages, payload.max_jobs, now, now,
            ),
        )
        _insert_event(conn, task_id, "created", "Browser task is ready for the paired extension.", {}, now)
        conn.commit()
    finally:
        conn.close()
    return get_browser_task(task_id)


def ensure_task_for_plan_step(step) -> BrowserTaskResponse:
    platform = CONNECTOR_TO_PLATFORM.get(step.connector_id)
    if platform is None:
        raise ValueError(f"not a browser plan step: {step.connector_id}")
    conn = get_connection()
    try:
        existing = conn.execute(
            "SELECT id FROM browser_tasks WHERE search_plan_step_id=? ORDER BY created_at DESC LIMIT 1", (step.id,)
        ).fetchone()
    finally:
        conn.close()
    if existing:
        return get_browser_task(existing["id"])
    return create_browser_task(
        BrowserTaskCreateRequest(
            platform=platform,
            mode=step.mode,
            query=step.query,
            search_plan_step_id=step.id,
            max_pages=int(step.query.get("max_pages") or 2),
            max_jobs=int(step.query.get("max_jobs") or 12),
        )
    )


def claim_next_task(pairing_id: str, lease_seconds: int = 120) -> BrowserTaskResponse | None:
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat()
    expires = (now_dt + timedelta(seconds=lease_seconds)).isoformat()
    conn = get_connection()
    try:
        row = conn.execute(
            """SELECT id FROM browser_tasks
            WHERE status='ready' OR (status IN ('claimed','running') AND lease_expires_at < ?)
            ORDER BY created_at ASC LIMIT 1""",
            (now,),
        ).fetchone()
        if row is None:
            return None
        cursor = conn.execute(
            """UPDATE browser_tasks
            SET status='claimed', claimed_by=?, claimed_at=?, heartbeat_at=?, lease_expires_at=?,
                requires_user_action=0, user_action_reason=NULL, updated_at=?
            WHERE id=? AND (status='ready' OR lease_expires_at < ?)""",
            (pairing_id, now, now, expires, now, row["id"], now),
        )
        if cursor.rowcount != 1:
            conn.rollback()
            return None
        _insert_event(conn, row["id"], "claimed", "Task claimed by browser extension.", {}, now)
        conn.commit()
        task_id = row["id"]
    finally:
        conn.close()
    return get_browser_task(task_id)


def heartbeat_task(
    task_id: str, pairing_id: str, page_number: int | None = None,
    discovered_count: int | None = None, lease_seconds: int = 120,
) -> BrowserTaskResponse:
    _require_task_owner(task_id, pairing_id)
    now_dt = datetime.now(timezone.utc)
    updates = ["status='running'", "heartbeat_at=?", "lease_expires_at=?", "updated_at=?"]
    values: list[object] = [now_dt.isoformat(), (now_dt + timedelta(seconds=lease_seconds)).isoformat(), now_dt.isoformat()]
    if page_number is not None:
        updates.append("page_number=?")
        values.append(page_number)
    if discovered_count is not None:
        updates.append("discovered_count=?")
        values.append(discovered_count)
    values.append(task_id)
    conn = get_connection()
    try:
        conn.execute(f"UPDATE browser_tasks SET {', '.join(updates)} WHERE id=?", tuple(values))
        conn.commit()
    finally:
        conn.close()
    return get_browser_task(task_id)


def add_task_event(task_id: str, pairing_id: str, payload: BrowserEventRequest) -> BrowserTaskResponse:
    _require_task_owner(task_id, pairing_id)
    conn = get_connection()
    try:
        _insert_event(conn, task_id, payload.event_type, payload.message, payload.metadata, utc_now())
        conn.commit()
    finally:
        conn.close()
    return get_browser_task(task_id)


def pause_task(task_id: str, pairing_id: str, reason: str, message: str | None, metadata: dict) -> BrowserTaskResponse:
    _require_task_owner(task_id, pairing_id)
    now = utc_now()
    conn = get_connection()
    try:
        conn.execute(
            """UPDATE browser_tasks SET status='waiting_user', requires_user_action=1,
            user_action_reason=?, heartbeat_at=?, lease_expires_at=NULL, updated_at=? WHERE id=?""",
            (reason, now, now, task_id),
        )
        _insert_event(conn, task_id, "waiting_user", message or reason, metadata, now)
        conn.commit()
    finally:
        conn.close()
    _sync_plan_step(task_id, "waiting_user", reason)
    return get_browser_task(task_id)


def resume_task(task_id: str) -> BrowserTaskResponse:
    now = utc_now()
    conn = get_connection()
    try:
        conn.execute(
            """UPDATE browser_tasks SET status='ready', claimed_by=NULL, claimed_at=NULL,
            heartbeat_at=NULL, lease_expires_at=NULL, requires_user_action=0,
            user_action_reason=NULL, error=NULL, updated_at=? WHERE id=?""",
            (now, task_id),
        )
        _insert_event(conn, task_id, "resumed", "User resumed browser task.", {}, now)
        conn.commit()
    finally:
        conn.close()
    _sync_plan_step(task_id, "running", None)
    return get_browser_task(task_id)


def complete_task(task_id: str, pairing_id: str, status: str, message: str | None) -> BrowserTaskResponse:
    _require_task_owner(task_id, pairing_id)
    if status not in {"completed", "partial_failed", "failed"}:
        raise ValueError("invalid completion status")
    now = utc_now()
    conn = get_connection()
    try:
        conn.execute(
            """UPDATE browser_tasks SET status=?, requires_user_action=0, user_action_reason=NULL,
            lease_expires_at=NULL, finished_at=?, updated_at=? WHERE id=?""",
            (status, now, now, task_id),
        )
        _insert_event(conn, task_id, status, message or status, {}, now)
        conn.commit()
    finally:
        conn.close()
    _sync_plan_step(task_id, status, message)
    _sync_interview_query(task_id, status)
    return get_browser_task(task_id)


def capture_job(task_id: str, pairing_id: str, payload: BrowserCaptureRequest) -> BrowserCaptureResponse:
    task = _require_task_owner(task_id, pairing_id)
    _validate_platform_url(task.platform, payload.source_url, task.query)
    capture_id = f"bcapture_{uuid.uuid4().hex[:16]}"
    metadata = {
        **payload.metadata,
        "browser_task_id": task_id,
        "search_plan_step_id": task.search_plan_step_id,
        "platform": task.platform,
        "platform_job_id": payload.platform_job_id,
        "capture_mode": task.mode,
    }
    artifact_kind = str(task.query.get("artifact_kind") or "job_post")
    is_interview = artifact_kind == "interview_experience"
    if not is_interview:
        _validate_job_capture_quality(payload, task.query)
    company_name = str(task.query.get("company_name") or "").strip()
    capture_text = payload.text
    if task.platform == "company_official" and company_name:
        capture_text = f"{payload.title}\n公司：{company_name}\n{payload.text}"
    evidence = import_fetch_result(
        RawFetchResult(
            title=payload.title,
            text=capture_text,
            source_url=payload.source_url,
            source_type="forum_interview" if is_interview else "company_career" if task.platform == "company_official" else "job_board",
            item_type="interview_exp" if is_interview else "job_post",
            metadata=metadata,
            raw_content=payload.html,
            raw_content_type="html",
        )
    )
    job = None
    report = None
    if is_interview:
        report = create_interview_report_from_evidence(evidence.id)
        target_job_id = task.query.get("target_job_id")
        if target_job_id:
            link_report_to_target(report.id, str(target_job_id))
    else:
        job = parse_evidence_as_job(evidence.id)
    screenshot_path = _save_screenshot(capture_id, payload.screenshot_data_url)
    now = utc_now()
    conn = get_connection()
    try:
        conn.execute(
            """INSERT OR IGNORE INTO browser_captures
            (id, task_id, platform_job_id, source_url, evidence_item_id, job_post_id,
             content_hash, screenshot_path, captured_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                capture_id, task_id, payload.platform_job_id, payload.source_url,
                evidence.id, job.id if job else None, evidence.content_hash, screenshot_path, now,
            ),
        )
        conn.execute(
            """UPDATE browser_tasks SET captured_count=(SELECT COUNT(*) FROM browser_captures WHERE task_id=?),
            heartbeat_at=?, updated_at=? WHERE id=?""",
            (task_id, now, now, task_id),
        )
        _insert_event(conn, task_id, "captured", payload.title, {"source_url": payload.source_url}, now)
        conn.commit()
    finally:
        conn.close()
    row = _capture_row(capture_id)
    if row is None:
        row = _capture_by_identity(task_id, payload.source_url, evidence.content_hash)
    return _capture_from_row(row)


def _validate_job_capture_quality(payload: BrowserCaptureRequest, query: dict) -> None:
    normalize = lambda value: re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(value or "").lower())
    title = normalize(payload.title)
    haystack = normalize(f"{payload.title} {payload.text}")
    if not title or len(payload.text.strip()) < 40 or any(value in title for value in ("下载app", "不错过boss", "职位详情", "请登录", "首页")):
        raise ValueError("captured page is not a valid job detail")
    excluded = [normalize(item) for item in query.get("exclude_keywords", []) if normalize(item)]
    if any(item in haystack for item in excluded):
        raise ValueError("captured job matches an excluded keyword")
    roles = [normalize(item) for item in [*query.get("roles", []), *query.get("role_aliases", [])] if normalize(item)]
    if roles and not any(item in haystack for item in roles):
        explore = [normalize(item) for item in query.get("keywords", []) if normalize(item)] if query.get("search_mode") == "explore" else []
        if not any(item in haystack for item in explore):
            raise ValueError("captured job does not match the configured direction")


def _sync_interview_query(task_id: str, status: str) -> None:
    conn = get_connection()
    try:
        query_row = conn.execute(
            "SELECT id, run_id FROM interview_search_queries WHERE browser_task_id=?", (task_id,)
        ).fetchone()
        if query_row is None:
            return
        captured = conn.execute(
            "SELECT COUNT(*) FROM browser_captures WHERE task_id=?", (task_id,)
        ).fetchone()[0]
        conn.execute(
            "UPDATE interview_search_queries SET status=?, found_count=? WHERE id=?",
            (status, captured, query_row["id"]),
        )
        totals = conn.execute(
            """SELECT COUNT(*) AS total,
                      SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END) AS completed,
                      SUM(found_count) AS found,
                      SUM(CASE WHEN status IN ('failed','partial_failed') THEN 1 ELSE 0 END) AS errors
               FROM interview_search_queries WHERE run_id=?""",
            (query_row["run_id"],),
        ).fetchone()
        if totals["total"] == totals["completed"]:
            run_status = "completed"
        elif totals["total"] == (totals["completed"] or 0) + (totals["errors"] or 0):
            run_status = "partial_failed"
        else:
            run_status = "running"
        conn.execute(
            """UPDATE interview_search_runs SET status=?, found_count=?, imported_count=?, error_count=?,
               started_at=COALESCE(started_at, ?), finished_at=? WHERE id=?""",
            (
                run_status, totals["found"] or 0, totals["found"] or 0, totals["errors"] or 0,
                utc_now(), utc_now() if run_status in {"completed", "partial_failed"} else None, query_row["run_id"],
            ),
        )
        conn.commit()
    finally:
        conn.close()


def list_browser_tasks(limit: int = 100) -> list[BrowserTaskResponse]:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT id FROM browser_tasks ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    finally:
        conn.close()
    return [get_browser_task(row["id"], include_details=False) for row in rows]


def get_browser_task(task_id: str, include_details: bool = True) -> BrowserTaskResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM browser_tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise KeyError(task_id)
        event_rows = conn.execute(
            "SELECT * FROM browser_task_events WHERE task_id=? ORDER BY created_at", (task_id,)
        ).fetchall() if include_details else []
        capture_rows = conn.execute(
            "SELECT * FROM browser_captures WHERE task_id=? ORDER BY captured_at", (task_id,)
        ).fetchall() if include_details else []
    finally:
        conn.close()
    return BrowserTaskResponse(
        id=row["id"], search_plan_step_id=row["search_plan_step_id"], platform=row["platform"], mode=row["mode"],
        query=json.loads(row["query_json"]), status=row["status"], claimed_by=row["claimed_by"],
        heartbeat_at=row["heartbeat_at"], lease_expires_at=row["lease_expires_at"], page_number=row["page_number"],
        discovered_count=row["discovered_count"], captured_count=row["captured_count"], max_pages=row["max_pages"],
        max_jobs=row["max_jobs"], requires_user_action=bool(row["requires_user_action"]),
        user_action_reason=row["user_action_reason"], error=row["error"], created_at=row["created_at"],
        updated_at=row["updated_at"], finished_at=row["finished_at"],
        events=[BrowserTaskEventResponse(id=item["id"], event_type=item["event_type"], message=item["message"], metadata=json.loads(item["metadata_json"]), created_at=item["created_at"]) for item in event_rows],
        captures=[_capture_from_row(item) for item in capture_rows],
    )


def _require_task_owner(task_id: str, pairing_id: str) -> BrowserTaskResponse:
    task = get_browser_task(task_id, include_details=False)
    if task.claimed_by != pairing_id:
        raise PermissionError("browser task is not claimed by this pairing")
    return task


def _sync_plan_step(task_id: str, status: str, message: str | None) -> None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT search_plan_step_id FROM browser_tasks WHERE id=?", (task_id,)).fetchone()
        if row and row["search_plan_step_id"]:
            step_row = conn.execute("SELECT plan_id FROM search_plan_steps WHERE id=?", (row["search_plan_step_id"],)).fetchone()
            conn.execute(
                "UPDATE search_plan_steps SET status=?, error=?, updated_at=? WHERE id=?",
                (status, message if status in {"failed", "partial_failed"} else None, utc_now(), row["search_plan_step_id"]),
            )
            if step_row:
                statuses = {
                    item["status"]
                    for item in conn.execute("SELECT status FROM search_plan_steps WHERE plan_id=?", (step_row["plan_id"],)).fetchall()
                }
                if statuses and statuses <= {"completed"}:
                    plan_status, finished_at = "completed", utc_now()
                elif "failed" in statuses or "partial_failed" in statuses:
                    plan_status, finished_at = "partial_failed", utc_now()
                elif "waiting_user" in statuses:
                    plan_status, finished_at = "waiting_user", None
                else:
                    plan_status, finished_at = "running", None
                conn.execute(
                    "UPDATE search_plans SET status=?, finished_at=? WHERE id=?",
                    (plan_status, finished_at, step_row["plan_id"]),
                )
                _sync_daily_run(conn, step_row["plan_id"], plan_status, finished_at)
            conn.commit()
    finally:
        conn.close()


def _sync_daily_run(conn, plan_id: str, plan_status: str, finished_at: str | None) -> None:
    run = conn.execute(
        "SELECT id, target_id FROM daily_search_runs WHERE plan_id=? ORDER BY created_at DESC LIMIT 1",
        (plan_id,),
    ).fetchone()
    if run is None:
        return
    found_count = conn.execute(
        "SELECT COALESCE(SUM(result_count), 0) FROM search_plan_steps WHERE plan_id=?", (plan_id,)
    ).fetchone()[0]
    if plan_status == "completed":
        summary = f"本轮搜索已完成，共整理 {found_count} 个岗位线索。"
    elif plan_status == "partial_failed":
        summary = f"本轮部分来源执行失败，已整理 {found_count} 个岗位线索。"
    elif plan_status == "waiting_user":
        summary = "已登录招聘平台需要你确认页面后继续。"
    else:
        summary = "浏览器任务正在继续执行。"
    conn.execute(
        "UPDATE daily_search_runs SET status=?, summary=?, finished_at=? WHERE id=?",
        (plan_status, summary, finished_at, run["id"]),
    )
    conn.execute(
        """UPDATE automation_policies SET last_status=?, last_error=?, updated_at=?
           WHERE target_id=? AND last_run_at IS NOT NULL""",
        (plan_status, None if plan_status == "completed" else plan_status if plan_status == "partial_failed" else None,
         utc_now(), run["target_id"]),
    )


def _validate_platform_url(platform: str, url: str, query: dict | None = None) -> None:
    parsed = urllib.parse.urlparse(url)
    hostname = (parsed.hostname or "").lower()
    domains = PLATFORM_DOMAINS[platform]
    if platform == "company_official":
        career_host = (urllib.parse.urlparse(str((query or {}).get("career_url") or "")).hostname or "").lower()
        from app.search_agent.industries import ENTRY_HOSTS, PORTAL_COMPANY
        if parsed.scheme == "https" and hostname in PORTAL_COMPANY and ENTRY_HOSTS.get(career_host) == PORTAL_COMPANY[hostname]:
            return
        domains = tuple(filter(None, [career_host, *((query or {}).get("allowed_domains") or [])]))
    if parsed.scheme not in {"http", "https"} or not domains or not any(
        hostname == domain or hostname.endswith(f".{domain}") for domain in domains
    ):
        raise ValueError(f"capture URL is not an allowed {platform} domain")


def _save_screenshot(capture_id: str, data_url: str | None) -> str | None:
    if not data_url:
        return None
    prefix = "data:image/png;base64,"
    if not data_url.startswith(prefix):
        raise ValueError("screenshot must be a PNG data URL")
    raw = base64.b64decode(data_url[len(prefix):], validate=True)
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("screenshot payload is not a PNG file")
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("screenshot exceeds 8 MiB limit")
    return write_screenshot(capture_id, raw)


def _insert_event(conn, task_id: str, event_type: str, message: str | None, metadata: dict, now: str) -> None:
    conn.execute(
        """INSERT INTO browser_task_events (id, task_id, event_type, message, metadata_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?)""",
        (f"bevent_{uuid.uuid4().hex[:16]}", task_id, event_type, message, json.dumps(metadata, ensure_ascii=False), now),
    )


def _capture_row(capture_id: str):
    conn = get_connection()
    try:
        return conn.execute("SELECT * FROM browser_captures WHERE id=?", (capture_id,)).fetchone()
    finally:
        conn.close()


def _capture_by_identity(task_id: str, source_url: str, content_hash: str):
    conn = get_connection()
    try:
        return conn.execute(
            "SELECT * FROM browser_captures WHERE task_id=? AND source_url=? AND content_hash=?",
            (task_id, source_url, content_hash),
        ).fetchone()
    finally:
        conn.close()


def _capture_from_row(row) -> BrowserCaptureResponse:
    return BrowserCaptureResponse(
        id=row["id"], source_url=row["source_url"], evidence_item_id=row["evidence_item_id"],
        job_post_id=row["job_post_id"], content_hash=row["content_hash"], captured_at=row["captured_at"],
    )


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
