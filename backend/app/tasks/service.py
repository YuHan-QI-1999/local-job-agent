from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import replace

from app.connectors.base import SearchQuery, SourceConnector, SourceRef
from app.connectors.article import ArticleUrlConnector
from app.connectors.company_career import CompanyCareerConnector
from app.connectors.interview_source import InterviewSourceConnector
from app.connectors.job_board import JobBoardConnector, JobBoardSearchConnector
from app.connectors.url import UrlConnector
from app.db.session import get_connection
from app.evidence.service import import_fetch_result, utc_now
from app.interview.service import create_interview_report_from_evidence
from app.jobs.service import parse_evidence_as_job
from app.schemas.tasks import (
    CompanyCareerTaskRequest,
    JobBoardSearchTaskRequest,
    SearchTaskItemResponse,
    SearchTaskResponse,
    TaskRecoveryItemResponse,
    TaskRecoveryResponse,
    UrlBatchTaskRequest,
)
from app.storage.hash import short_hash
from app.tasks.repository import SearchTaskRepository


task_repository = SearchTaskRepository()


def create_url_batch_task(payload: UrlBatchTaskRequest, auto_run: bool = True) -> SearchTaskResponse:
    return create_url_like_batch_task(payload, connector=UrlConnector(), auto_run=auto_run)


def create_job_board_batch_task(payload: UrlBatchTaskRequest, auto_run: bool = True) -> SearchTaskResponse:
    return create_url_like_batch_task(payload, connector=JobBoardConnector(), auto_run=auto_run)


def create_interview_source_batch_task(payload: UrlBatchTaskRequest, auto_run: bool = True) -> SearchTaskResponse:
    return create_url_like_batch_task(
        payload,
        connector=InterviewSourceConnector(),
        auto_run=auto_run,
        item_type="interview_exp",
        parse_as_job=False,
    )


def create_article_url_batch_task(payload: UrlBatchTaskRequest, auto_run: bool = True) -> SearchTaskResponse:
    return create_url_like_batch_task(
        payload,
        connector=ArticleUrlConnector(),
        auto_run=auto_run,
        item_type="user_note",
        parse_as_job=False,
    )


def create_url_like_batch_task(
    payload: UrlBatchTaskRequest,
    connector: SourceConnector,
    auto_run: bool = True,
    item_type: str | None = None,
    parse_as_job: bool | None = None,
) -> SearchTaskResponse:
    now = utc_now()
    task_id = f"task_{short_hash(payload.name + ''.join(payload.urls) + now)}"
    urls = dedupe_urls(payload.urls)
    should_parse_as_job = payload.parse_as_job if parse_as_job is None else parse_as_job
    resolved_item_type = item_type or ("job_post" if should_parse_as_job else "web_page")
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO search_tasks
            (id, name, query_json, connector_ids_json, status, found_count, imported_count,
             parsed_job_count, error_json, created_at)
            VALUES (?, ?, ?, ?, 'pending', ?, 0, 0, '[]', ?)
            """,
            (
                task_id,
                payload.name,
                json.dumps(
                    {"urls": urls, "parse_as_job": should_parse_as_job, "item_type": resolved_item_type},
                    ensure_ascii=False,
                ),
                json.dumps([connector.name], ensure_ascii=False),
                len(urls),
                now,
            ),
        )
        for url in urls:
            conn.execute(
                """
                INSERT INTO search_task_items
                (id, task_id, source_url, title, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'pending', ?, ?)
                """,
                (f"taskitem_{uuid.uuid4().hex[:16]}", task_id, url, url, now, now),
            )
        conn.commit()
    finally:
        conn.close()

    if auto_run:
        run_import_task(task_id, connector=connector, rate_limit_seconds=0, item_type=resolved_item_type)
    return get_task(task_id)


def create_company_career_task(payload: CompanyCareerTaskRequest, auto_run: bool = True) -> SearchTaskResponse:
    now = utc_now()
    connector = CompanyCareerConnector()
    start_urls = dedupe_urls(payload.start_urls)
    results = asyncio.run(
        connector.search(
            SearchQuery(
                keyword=" ".join(payload.keywords),
                filters={
                    "start_urls": start_urls,
                    "keywords": payload.keywords,
                    "max_pages": payload.max_pages,
                },
            )
        )
    )
    task_id = f"task_{short_hash(payload.name + ''.join(start_urls) + now)}"
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO search_tasks
            (id, name, query_json, connector_ids_json, status, found_count, imported_count,
             parsed_job_count, error_json, created_at)
            VALUES (?, ?, ?, ?, 'pending', ?, 0, 0, '[]', ?)
            """,
            (
                task_id,
                payload.name,
                json.dumps(
                    {
                        "start_urls": start_urls,
                        "keywords": payload.keywords,
                        "max_pages": payload.max_pages,
                        "rate_limit_seconds": payload.rate_limit_seconds,
                        "parse_as_job": payload.parse_as_job,
                    },
                    ensure_ascii=False,
                ),
                json.dumps([connector.name], ensure_ascii=False),
                len(results),
                now,
            ),
        )
        for result in results:
            conn.execute(
                """
                INSERT INTO search_task_items
                (id, task_id, source_url, title, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'pending', ?, ?)
                """,
                (f"taskitem_{uuid.uuid4().hex[:16]}", task_id, result.url, result.title, now, now),
            )
        conn.commit()
    finally:
        conn.close()

    if auto_run:
        run_import_task(task_id, connector=connector, rate_limit_seconds=payload.rate_limit_seconds)
    return get_task(task_id)


def create_job_board_search_task(payload: JobBoardSearchTaskRequest, auto_run: bool = True) -> SearchTaskResponse:
    now = utc_now()
    connector = JobBoardSearchConnector()
    start_urls = dedupe_urls(payload.start_urls)
    results = asyncio.run(
        connector.search(
            SearchQuery(
                keyword=" ".join(payload.keywords),
                filters={
                    "start_urls": start_urls,
                    "keywords": payload.keywords,
                    "max_results": payload.max_results,
                },
            )
        )
    )
    task_id = f"task_{short_hash(payload.name + ''.join(start_urls) + now)}"
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO search_tasks
            (id, name, query_json, connector_ids_json, status, found_count, imported_count,
             parsed_job_count, error_json, created_at)
            VALUES (?, ?, ?, ?, 'pending', ?, 0, 0, '[]', ?)
            """,
            (
                task_id,
                payload.name,
                json.dumps(
                    {
                        "start_urls": start_urls,
                        "keywords": payload.keywords,
                        "max_results": payload.max_results,
                        "rate_limit_seconds": payload.rate_limit_seconds,
                        "parse_as_job": payload.parse_as_job,
                    },
                    ensure_ascii=False,
                ),
                json.dumps([connector.name], ensure_ascii=False),
                len(results),
                now,
            ),
        )
        for result in results:
            conn.execute(
                """
                INSERT INTO search_task_items
                (id, task_id, source_url, title, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'pending', ?, ?)
                """,
                (f"taskitem_{uuid.uuid4().hex[:16]}", task_id, result.url, result.title, now, now),
            )
        conn.commit()
    finally:
        conn.close()

    if auto_run:
        run_import_task(task_id, connector=connector, rate_limit_seconds=payload.rate_limit_seconds)
    return get_task(task_id)


def dedupe_urls(urls: list[str]) -> list[str]:
    seen = set()
    result = []
    for url in urls:
        normalized = url.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def run_url_batch_task(task_id: str) -> None:
    run_import_task(task_id, connector=UrlConnector(), rate_limit_seconds=0)


def run_job_board_batch_task(task_id: str) -> None:
    run_import_task(task_id, connector=JobBoardConnector(), rate_limit_seconds=0)


def run_job_board_search_task(task_id: str) -> None:
    task = get_task(task_id)
    rate_limit_seconds = float(task.query.get("rate_limit_seconds", 1.0))
    run_import_task(task_id, connector=JobBoardSearchConnector(), rate_limit_seconds=rate_limit_seconds)


def run_interview_source_batch_task(task_id: str) -> None:
    run_import_task(task_id, connector=InterviewSourceConnector(), rate_limit_seconds=0, item_type="interview_exp")


def run_article_url_batch_task(task_id: str) -> None:
    run_import_task(task_id, connector=ArticleUrlConnector(), rate_limit_seconds=0, item_type="user_note")


def run_company_career_task(task_id: str) -> None:
    task = get_task(task_id)
    rate_limit_seconds = float(task.query.get("rate_limit_seconds", 1.0))
    run_import_task(task_id, connector=CompanyCareerConnector(), rate_limit_seconds=rate_limit_seconds)


def rerun_task(task_id: str) -> SearchTaskResponse:
    task = get_task(task_id)
    if not task.connector_ids:
        raise ValueError("Task has no connector id")
    connector_id = task.connector_ids[0]
    connector, item_type, rate_limit_seconds = connector_for_task(task)
    now = utc_now()
    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE search_task_items
            SET status = 'pending', evidence_item_id = NULL, job_post_id = NULL, error = NULL, updated_at = ?
            WHERE task_id = ? AND status != 'completed'
            """,
            (now, task_id),
        )
        conn.execute(
            """
            UPDATE search_tasks
            SET status = 'pending', error_json = '[]', started_at = NULL, finished_at = NULL
            WHERE id = ?
            """,
            (task_id,),
        )
        conn.commit()
    finally:
        conn.close()
    run_import_task(task_id, connector=connector, rate_limit_seconds=rate_limit_seconds, item_type=item_type, only_unfinished=True)
    return get_task(task_id)


def find_recoverable_tasks(limit: int = 20) -> list[TaskRecoveryItemResponse]:
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                t.id,
                t.name,
                t.status,
                t.connector_ids_json,
                COUNT(i.id) AS unfinished_count
            FROM search_tasks t
            JOIN search_task_items i ON i.task_id = t.id
            WHERE t.status IN ('pending', 'running', 'failed', 'partial_failed')
              AND (t.lease_owner IS NULL OR t.lease_expires_at IS NULL OR t.lease_expires_at < ?)
              AND i.status != 'completed'
            GROUP BY t.id
            ORDER BY t.created_at ASC
            LIMIT ?
            """,
            (utc_now(), limit),
        ).fetchall()
        return [
            TaskRecoveryItemResponse(
                task_id=row["id"],
                name=row["name"],
                status=row["status"],
                connector_ids=json.loads(row["connector_ids_json"]),
                unfinished_count=row["unfinished_count"],
            )
            for row in rows
        ]
    finally:
        conn.close()


def recover_task_ids(task_ids: list[str]) -> None:
    for task_id in task_ids:
        rerun_task(task_id)


def recover_unfinished_tasks(limit: int = 20, run_now: bool = True) -> TaskRecoveryResponse:
    items = find_recoverable_tasks(limit=limit)
    if run_now:
        recover_task_ids([item.task_id for item in items])
    return TaskRecoveryResponse(scheduled_count=len(items), items=items)


def connector_for_task(task: SearchTaskResponse) -> tuple[SourceConnector, str | None, float]:
    connector_id = task.connector_ids[0]
    if connector_id == "url":
        return UrlConnector(), None, 0
    if connector_id == "job_board_url":
        return JobBoardConnector(), None, 0
    if connector_id == "job_board_search":
        return JobBoardSearchConnector(), None, float(task.query.get("rate_limit_seconds", 1.0))
    if connector_id == "interview_source_url":
        return InterviewSourceConnector(), "interview_exp", 0
    if connector_id == "article_url":
        return ArticleUrlConnector(), "user_note", 0
    if connector_id == "company_career":
        return CompanyCareerConnector(), None, float(task.query.get("rate_limit_seconds", 1.0))
    raise ValueError(f"Unsupported task connector for rerun: {connector_id}")


def run_import_task(
    task_id: str,
    connector: SourceConnector,
    rate_limit_seconds: float = 0,
    item_type: str | None = None,
    only_unfinished: bool = False,
) -> None:
    lease_owner = f"runner_{uuid.uuid4().hex[:16]}"
    if not task_repository.claim(task_id, lease_owner):
        return
    started_at = utc_now()
    conn = get_connection()
    try:
        conn.execute("UPDATE search_tasks SET status = 'running', started_at = ? WHERE id = ?", (started_at, task_id))
        conn.commit()
    finally:
        conn.close()

    task = get_task(task_id)
    parse_as_job = bool(task.query.get("parse_as_job", True))
    resolved_item_type = item_type or str(task.query.get("item_type") or ("job_post" if parse_as_job else "web_page"))
    errors: list[str] = []
    imported_count = 0
    parsed_job_count = 0

    target_items = [item for item in task.items if item.status != "completed"] if only_unfinished else task.items

    for item in target_items:
        if not task_repository.heartbeat(task_id, lease_owner):
            errors.append("task lease was lost; stopped before processing remaining items")
            break
        try:
            result = asyncio.run(
                connector.fetch(
                    SourceRef(
                        title=item.title or item.source_url or "Imported URL",
                        url=item.source_url,
                        metadata={"item_type": resolved_item_type},
                    )
                )
            )
            company_name = str(task.query.get("company_name") or "").strip()
            if company_name and company_name not in result.text:
                result = replace(
                    result,
                    text=f"公司：{company_name}\n{result.text}",
                    metadata={**result.metadata, "target_company_name": company_name},
                )
            evidence = import_fetch_result(result)
            job_id = None
            if parse_as_job:
                job = parse_evidence_as_job(evidence.id)
                job_id = job.id
                parsed_job_count += 1
            elif resolved_item_type == "interview_exp":
                create_interview_report_from_evidence(evidence.id)
            imported_count += 1
            update_task_item(item.id, "completed", evidence.id, job_id, None)
            if rate_limit_seconds > 0:
                time.sleep(rate_limit_seconds)
        except Exception as exc:  # keep batch moving; item-level evidence matters.
            message = str(exc)
            errors.append(f"{item.source_url}: {message}")
            update_task_item(item.id, "failed", None, None, message)

    finished_at = utc_now()
    latest_task = get_task(task_id)
    all_items = latest_task.items
    completed_total = sum(1 for item in all_items if item.status == "completed")
    parsed_total = sum(1 for item in all_items if item.job_post_id)
    # An empty discovery is not a successful import. Keeping this explicit is
    # important because company-source health is derived from the task status.
    if not all_items:
        status = "failed"
        errors.append("no verifiable job detail pages were discovered")
    else:
        status = "completed" if completed_total == len(all_items) and not errors else "partial_failed"
    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE search_tasks
            SET status = ?, imported_count = ?, parsed_job_count = ?, error_json = ?, finished_at = ?
            WHERE id = ?
            """,
            (status, completed_total, parsed_total, json.dumps(errors, ensure_ascii=False), finished_at, task_id),
        )
        conn.commit()
    finally:
        conn.close()
        task_repository.release(task_id, lease_owner)


def update_task_item(item_id: str, status: str, evidence_id: str | None, job_id: str | None, error: str | None) -> None:
    task_repository.update_item(item_id, status, evidence_id, job_id, error, utc_now())


def list_tasks(limit: int = 50) -> list[SearchTaskResponse]:
    return [row_to_task(row, include_items=False) for row in task_repository.list_task_rows(limit)]


def get_task(task_id: str) -> SearchTaskResponse:
    row = task_repository.get_task_row(task_id)
    if row is None:
        raise KeyError(task_id)
    return row_to_task(row, include_items=True)


def row_to_task(row, include_items: bool) -> SearchTaskResponse:
    items = list_task_items(row["id"]) if include_items else []
    return SearchTaskResponse(
        id=row["id"],
        name=row["name"],
        query=json.loads(row["query_json"]),
        connector_ids=json.loads(row["connector_ids_json"]),
        status=row["status"],
        found_count=row["found_count"],
        imported_count=row["imported_count"],
        parsed_job_count=row["parsed_job_count"],
        errors=json.loads(row["error_json"]),
        created_at=row["created_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        items=items,
    )


def list_task_items(task_id: str) -> list[SearchTaskItemResponse]:
    rows = task_repository.list_item_rows(task_id)
    return [
        SearchTaskItemResponse(
            id=row["id"],
            task_id=row["task_id"],
            source_url=row["source_url"],
            title=row["title"],
            status=row["status"],
            evidence_item_id=row["evidence_item_id"],
            job_post_id=row["job_post_id"],
            error=row["error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
        for row in rows
    ]
