from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.db.session import get_connection
from app.evidence.service import utc_now
from app.schemas.automation import AutomationPolicyResponse, AutomationPolicyUpsert, AutomationRunResponse
from app.schemas.search_agent import DailySearchRunCreateRequest
from app.search_agent.service import create_daily_search_run, execute_daily_search_run, get_daily_search_run, get_target


_stop_event = threading.Event()
_scheduler_thread: threading.Thread | None = None


def list_policies() -> list[AutomationPolicyResponse]:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM automation_policies ORDER BY updated_at DESC").fetchall()
    finally:
        conn.close()
    return [_row_to_policy(row) for row in rows]


def get_policy(policy_id: str) -> AutomationPolicyResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM automation_policies WHERE id=?", (policy_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise KeyError(policy_id)
    return _row_to_policy(row)


def get_policy_for_target(target_id: str) -> AutomationPolicyResponse | None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM automation_policies WHERE target_id=?", (target_id,)).fetchone()
    finally:
        conn.close()
    return _row_to_policy(row) if row else None


def upsert_policy(target_id: str, payload: AutomationPolicyUpsert) -> AutomationPolicyResponse:
    get_target(target_id)
    try:
        ZoneInfo(payload.timezone)
    except ZoneInfoNotFoundError as exc:
        raise ValueError("unknown timezone") from exc
    now = utc_now()
    existing = get_policy_for_target(target_id)
    policy_id = existing.id if existing else f"auto_{uuid.uuid4().hex[:16]}"
    next_run = _next_run_at(payload.run_time_local, payload.timezone) if payload.enabled else None
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO automation_policies
            (id, target_id, enabled, run_time_local, timezone, include_public_search,
             include_platform_search, platform_connectors_json, search_base_url,
             next_run_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(target_id) DO UPDATE SET
              enabled=excluded.enabled, run_time_local=excluded.run_time_local,
              timezone=excluded.timezone, include_public_search=excluded.include_public_search,
              include_platform_search=excluded.include_platform_search,
              platform_connectors_json=excluded.platform_connectors_json,
              search_base_url=excluded.search_base_url, next_run_at=excluded.next_run_at,
              updated_at=excluded.updated_at""",
            (policy_id, target_id, int(payload.enabled), payload.run_time_local, payload.timezone,
             int(payload.include_public_search), int(payload.include_platform_search),
             json.dumps(payload.platform_connectors, ensure_ascii=False), payload.search_base_url,
             next_run, existing.created_at if existing else now, now),
        )
        conn.commit()
    finally:
        conn.close()
    return get_policy(policy_id)


def run_policy(policy_id: str) -> AutomationRunResponse:
    policy = get_policy(policy_id)
    run = None
    error = None
    status = "completed"
    try:
        run = create_daily_search_run(DailySearchRunCreateRequest(
            target_id=policy.target_id,
            platform_connectors=policy.platform_connectors,
            include_public_search=policy.include_public_search,
            include_platform_search=policy.include_platform_search,
            search_base_url=policy.search_base_url,
        ))
        execute_daily_search_run(run.id)
        status = get_daily_search_run(run.id).status
    except Exception as exc:  # keep the local scheduler alive and expose the failure
        error = str(exc)
        status = "failed"
    now = utc_now()
    next_run = _next_run_at(policy.run_time_local, policy.timezone) if policy.enabled else None
    conn = get_connection()
    try:
        conn.execute(
            """UPDATE automation_policies SET last_run_at=?, next_run_at=?, last_status=?,
               last_error=?, updated_at=? WHERE id=?""",
            (now, next_run, status, error, now, policy_id),
        )
        conn.commit()
    finally:
        conn.close()
    return AutomationRunResponse(
        policy=get_policy(policy_id), daily_run_id=run.id if run else None, status=status,
    )


def run_due_automation_once(now: datetime | None = None) -> list[AutomationRunResponse]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    results: list[AutomationRunResponse] = []
    for policy in list_policies():
        if not policy.enabled or not policy.next_run_at:
            continue
        if datetime.fromisoformat(policy.next_run_at).astimezone(timezone.utc) <= current:
            results.append(run_policy(policy.id))
    return results


def start_scheduler() -> None:
    global _scheduler_thread
    if _scheduler_thread and _scheduler_thread.is_alive():
        return
    _stop_event.clear()
    _scheduler_thread = threading.Thread(target=_scheduler_loop, name="local-job-scheduler", daemon=True)
    _scheduler_thread.start()


def stop_scheduler() -> None:
    _stop_event.set()
    if _scheduler_thread and _scheduler_thread.is_alive():
        _scheduler_thread.join(timeout=2)


def _scheduler_loop() -> None:
    if _stop_event.wait(15):
        return
    while not _stop_event.is_set():
        run_due_automation_once()
        _stop_event.wait(45)


def _next_run_at(run_time_local: str, timezone_name: str, now: datetime | None = None) -> str:
    zone = ZoneInfo(timezone_name)
    local_now = (now or datetime.now(timezone.utc)).astimezone(zone)
    hour, minute = map(int, run_time_local.split(":"))
    candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= local_now:
        candidate += timedelta(days=1)
    return candidate.astimezone(timezone.utc).isoformat()


def _row_to_policy(row) -> AutomationPolicyResponse:
    return AutomationPolicyResponse(
        id=row["id"], target_id=row["target_id"], enabled=bool(row["enabled"]),
        run_time_local=row["run_time_local"], timezone=row["timezone"],
        include_public_search=bool(row["include_public_search"]),
        include_platform_search=bool(row["include_platform_search"]),
        platform_connectors=json.loads(row["platform_connectors_json"] or "[]"),
        search_base_url=row["search_base_url"], last_run_at=row["last_run_at"],
        next_run_at=row["next_run_at"], last_status=row["last_status"],
        last_error=row["last_error"], created_at=row["created_at"], updated_at=row["updated_at"],
    )
