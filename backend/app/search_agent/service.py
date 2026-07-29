from __future__ import annotations

import asyncio
import json
import uuid
import urllib.parse

from app.connectors.base import SearchQuery
from app.connectors.company_career import CompanyCareerConnector
from app.connectors.web_job_search import WebJobSearchConnector
from app.evidence.service import utc_now
from app.schemas.search_agent import (
    JobSearchTargetResponse,
    JobSearchTargetUpsert,
    PlatformConnectorCapability,
    SearchPlanCreateRequest,
    SearchPlanResponse,
    SearchPlanStepResponse,
    TargetCompanyResponse,
    TargetCompanyUpsert,
)
from app.search_agent.repository import SearchAgentRepository
from app.storage.hash import short_hash
from app.tasks.service import get_task, run_import_task
from app.browser.service import ensure_task_for_plan_step


repo = SearchAgentRepository()

PLATFORM_CAPABILITIES = [
    PlatformConnectorCapability(
        connector_id=connector_id,
        display_name=display_name,
        modes=["condition_form", "search_url", "current_page"],
        requires_local_browser=True,
        guardrails=[
            "never bypass CAPTCHA, login, paywall, or risk controls",
            "pause for user action before accessing an authenticated page",
            "collect at low frequency with explicit page limits",
            "never submit an application or send a message",
        ],
    )
    for connector_id, display_name in (
        ("boss_browser", "BOSS 直聘"),
        ("liepin_browser", "猎聘"),
        ("zhaopin_browser", "智联招聘"),
    )
]


def upsert_target(payload: JobSearchTargetUpsert, target_id: str | None = None) -> JobSearchTargetResponse:
    now = utc_now()
    target_id = target_id or f"target_{uuid.uuid4().hex[:16]}"
    existing = repo.fetch_one("SELECT created_at FROM job_search_targets WHERE id = ?", (target_id,))
    created_at = existing["created_at"] if existing else now
    values = (
        target_id, payload.name, _dump(payload.roles), _dump(payload.cities), payload.salary_min_k,
        payload.salary_max_k, payload.experience, payload.education, payload.candidate_type, payload.job_type,
        _dump(payload.industries), _dump(payload.company_sizes), _dump(payload.work_modes),
        _dump(payload.include_keywords), _dump(payload.exclude_keywords), int(payload.enabled), created_at, now,
    )
    repo.execute(
        """
        INSERT INTO job_search_targets
        (id, name, roles_json, cities_json, salary_min_k, salary_max_k, experience, education,
         candidate_type, job_type, industries_json, company_sizes_json, work_modes_json,
         include_keywords_json, exclude_keywords_json, enabled, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET name=excluded.name, roles_json=excluded.roles_json,
          cities_json=excluded.cities_json, salary_min_k=excluded.salary_min_k,
          salary_max_k=excluded.salary_max_k, experience=excluded.experience,
          education=excluded.education, candidate_type=excluded.candidate_type, job_type=excluded.job_type,
          industries_json=excluded.industries_json, company_sizes_json=excluded.company_sizes_json,
          work_modes_json=excluded.work_modes_json, include_keywords_json=excluded.include_keywords_json,
          exclude_keywords_json=excluded.exclude_keywords_json, enabled=excluded.enabled, updated_at=excluded.updated_at
        """,
        values,
    )
    return get_target(target_id)


def get_target(target_id: str) -> JobSearchTargetResponse:
    row = repo.fetch_one("SELECT * FROM job_search_targets WHERE id = ?", (target_id,))
    if row is None:
        raise KeyError(target_id)
    return _target_from_row(row)


def list_targets() -> list[JobSearchTargetResponse]:
    return [_target_from_row(row) for row in repo.fetch_all("SELECT * FROM job_search_targets ORDER BY created_at DESC")]


def upsert_company(payload: TargetCompanyUpsert, company_id: str | None = None) -> TargetCompanyResponse:
    now = utc_now()
    company_id = company_id or f"company_{uuid.uuid4().hex[:16]}"
    existing = repo.fetch_one("SELECT created_at FROM target_companies WHERE id = ?", (company_id,))
    created_at = existing["created_at"] if existing else now
    repo.execute(
        """
        INSERT INTO target_companies
        (id, name, aliases_json, official_url, career_url, target_keywords_json, enabled, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET name=excluded.name, aliases_json=excluded.aliases_json,
          official_url=excluded.official_url, career_url=excluded.career_url,
          target_keywords_json=excluded.target_keywords_json, enabled=excluded.enabled, updated_at=excluded.updated_at
        """,
        (company_id, payload.name, _dump(payload.aliases), payload.official_url, payload.career_url,
         _dump(payload.target_keywords), int(payload.enabled), created_at, now),
    )
    return get_company(company_id)


def get_company(company_id: str) -> TargetCompanyResponse:
    row = repo.fetch_one("SELECT * FROM target_companies WHERE id = ?", (company_id,))
    if row is None:
        raise KeyError(company_id)
    return _company_from_row(row)


def list_companies() -> list[TargetCompanyResponse]:
    return [_company_from_row(row) for row in repo.fetch_all("SELECT * FROM target_companies ORDER BY name")]


def create_plan(payload: SearchPlanCreateRequest) -> SearchPlanResponse:
    target = get_target(payload.target_id)
    companies = [company for company_id in payload.company_ids if (company := get_company(company_id)).enabled]
    now = utc_now()
    plan_id = f"plan_{uuid.uuid4().hex[:16]}"
    step_rows: list[tuple] = []
    estimated_pages = 0

    for company in companies:
        keywords = _dedupe([*target.roles, *target.include_keywords, *company.target_keywords])
        if company.career_url:
            query = {
                "start_urls": [company.career_url], "keywords": keywords,
                "max_pages": payload.max_pages_per_company, "max_depth": payload.max_depth,
                "rate_limit_seconds": payload.rate_limit_seconds, "parse_as_job": True,
            }
            step_rows.append(_step_row(plan_id, "company_career", "career_url", f"采集 {company.name} 官网岗位", query, now))
            estimated_pages += payload.max_pages_per_company
        elif company.official_url or company.name:
            query = _public_query(target, payload, company=company, purpose="discover_career")
            step_rows.append(_step_row(plan_id, "web_job_search", "discover_career", f"发现 {company.name} 官方招聘入口", query, now))
            estimated_pages += payload.max_results_per_step

    if payload.include_public_search:
        cities = target.cities or [""]
        for role in target.roles:
            for city in cities:
                query = _public_query(target, payload, role=role, city=city, purpose="discover_jobs")
                label = f"公开搜索：{role}" + (f" / {city}" if city else "")
                step_rows.append(_step_row(plan_id, "web_job_search", "public_search", label, query, now))
                estimated_pages += payload.max_results_per_step

    for mode in payload.platform_modes:
        for capability in PLATFORM_CAPABILITIES:
            if payload.platform_connectors and capability.connector_id not in payload.platform_connectors:
                continue
            query = {
                "target_id": target.id, "mode": mode, "roles": target.roles, "cities": target.cities,
                "source_url": payload.platform_search_urls.get(capability.connector_id),
            }
            reason = "需要用户在本地授权浏览器中登录并确认搜索条件；验证码或风控必须由用户处理。"
            step_rows.append(_step_row(plan_id, capability.connector_id, mode, f"{capability.display_name}（待用户授权）", query, now, True, reason))

    repo.execute(
        "INSERT INTO search_plans (id, target_id, name, status, estimated_pages, created_at) VALUES (?, ?, ?, 'draft', ?, ?)",
        (plan_id, target.id, f"{target.name} 搜索计划", estimated_pages, now),
    )
    if step_rows:
        repo.execute_many(
            """INSERT INTO search_plan_steps
            (id, plan_id, step_order, connector_id, mode, label, query_json, status, task_id,
             requires_user_action, user_action_reason, result_count, error, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [row[:2] + (index,) + row[2:] for index, row in enumerate(step_rows)],
        )
    return get_plan(plan_id)


def execute_plan(plan_id: str) -> SearchPlanResponse:
    plan = get_plan(plan_id)
    now = utc_now()
    repo.execute("UPDATE search_plans SET status='running', started_at=? WHERE id=?", (now, plan_id))
    for step in plan.steps:
        if step.requires_user_action:
            ensure_task_for_plan_step(step)
            repo.execute("UPDATE search_plan_steps SET status='waiting_user', updated_at=? WHERE id=?", (utc_now(), step.id))
            continue
        try:
            _execute_step(plan_id, step)
        except Exception as exc:
            repo.execute(
                "UPDATE search_plan_steps SET status='failed', error=?, updated_at=? WHERE id=?",
                (str(exc), utc_now(), step.id),
            )
    refreshed = get_plan(plan_id)
    statuses = {step.status for step in refreshed.steps}
    if statuses <= {"completed"}:
        status = "completed"
    elif "failed" in statuses:
        status = "partial_failed"
    elif statuses <= {"completed", "waiting_user"}:
        status = "waiting_user"
    else:
        status = "running"
    repo.execute("UPDATE search_plans SET status=?, finished_at=? WHERE id=?", (status, utc_now(), plan_id))
    return get_plan(plan_id)


def _execute_step(plan_id: str, step: SearchPlanStepResponse) -> None:
    query = step.query
    repo.execute("UPDATE search_plan_steps SET status='running', updated_at=? WHERE id=?", (utc_now(), step.id))
    if step.connector_id == "company_career":
        connector = CompanyCareerConnector()
        search_query = SearchQuery(keyword=" ".join(query.get("keywords", [])), filters=query)
    elif step.connector_id == "web_job_search":
        connector = WebJobSearchConnector()
        search_query = SearchQuery(keyword=str(query.get("keyword") or ""), city=query.get("city"), filters=query)
    else:
        raise ValueError(f"unsupported executable connector: {step.connector_id}")
    results = asyncio.run(connector.search(search_query))
    if step.connector_id == "web_job_search" and query.get("purpose") == "discover_career":
        career_urls = [result.url for result in results if result.url and _looks_like_official_career(result.url, result.title)]
        if career_urls:
            connector = CompanyCareerConnector()
            career_filters = {
                "start_urls": career_urls[:5], "keywords": [query.get("role") or ""],
                "max_pages": query.get("max_results", 20), "max_depth": 2,
                "rate_limit_seconds": query.get("rate_limit_seconds", 1.0),
            }
            results = asyncio.run(connector.search(SearchQuery(keyword=str(query.get("role") or ""), filters=career_filters)))
    items = [(result.url, result.title) for result in results if result.url]
    task_id = f"task_{short_hash(plan_id + step.id + utc_now())}"
    repo.create_task_with_items(
        task_id=task_id,
        name=step.label,
        query={**query, "parse_as_job": True, "search_plan_id": plan_id, "search_plan_step_id": step.id},
        connector_ids=[connector.name],
        items=items,
        now=utc_now(),
    )
    run_import_task(task_id, connector=connector, rate_limit_seconds=float(query.get("rate_limit_seconds", 1.0)))
    task = get_task(task_id)
    repo.execute(
        "UPDATE search_plan_steps SET status=?, task_id=?, result_count=?, error=?, updated_at=? WHERE id=?",
        ("completed" if task.status == "completed" else task.status, task_id, task.found_count,
         "\n".join(task.errors) if task.errors else None, utc_now(), step.id),
    )


def get_plan(plan_id: str) -> SearchPlanResponse:
    row = repo.fetch_one("SELECT * FROM search_plans WHERE id = ?", (plan_id,))
    if row is None:
        raise KeyError(plan_id)
    steps = [_step_from_row(item) for item in repo.fetch_all("SELECT * FROM search_plan_steps WHERE plan_id=? ORDER BY step_order, created_at, id", (plan_id,))]
    return SearchPlanResponse(
        id=row["id"], target_id=row["target_id"], name=row["name"], status=row["status"],
        estimated_pages=row["estimated_pages"], created_at=row["created_at"], started_at=row["started_at"],
        finished_at=row["finished_at"], steps=steps,
    )


def list_plans() -> list[SearchPlanResponse]:
    rows = repo.fetch_all("SELECT id FROM search_plans ORDER BY created_at DESC")
    return [get_plan(row["id"]) for row in rows]


def _public_query(target, payload, *, role=None, city=None, company=None, purpose: str) -> dict:
    resolved_role = role or target.roles[0]
    keyword_parts = [company.name if company else "", resolved_role, city or "", "招聘 岗位"]
    if purpose == "discover_career":
        official_host = urllib.parse.urlparse(company.official_url or "").hostname if company else None
        keyword_parts.extend(["career careers jobs join us", f"site:{official_host}" if official_host else ""])
    return {
        "keyword": " ".join(part for part in keyword_parts if part), "role": resolved_role, "city": city,
        "company": company.name if company else None, "candidate_type": target.candidate_type,
        "job_type": target.job_type,
        "salary": _salary_text(target.salary_min_k, target.salary_max_k),
        "experience": target.experience, "education": target.education,
        "industries": target.industries, "company_sizes": target.company_sizes,
        "work_modes": target.work_modes, "sites": payload.public_sites,
        "exclude_keywords": target.exclude_keywords, "search_base_url": payload.search_base_url,
        "max_results": payload.max_results_per_step, "rate_limit_seconds": payload.rate_limit_seconds,
        "purpose": purpose,
    }


def _step_row(plan_id, connector_id, mode, label, query, now, requires_user_action=False, reason=None):
    return (
        f"step_{uuid.uuid4().hex[:16]}", plan_id, connector_id, mode, label, _dump(query), "pending", None,
        int(requires_user_action), reason, 0, None, now, now,
    )


def _step_from_row(row) -> SearchPlanStepResponse:
    return SearchPlanStepResponse(
        id=row["id"], connector_id=row["connector_id"], mode=row["mode"], label=row["label"],
        query=json.loads(row["query_json"]), status=row["status"], task_id=row["task_id"],
        requires_user_action=bool(row["requires_user_action"]), user_action_reason=row["user_action_reason"],
        result_count=row["result_count"], error=row["error"], created_at=row["created_at"], updated_at=row["updated_at"],
    )


def _target_from_row(row) -> JobSearchTargetResponse:
    return JobSearchTargetResponse(
        id=row["id"], name=row["name"], roles=json.loads(row["roles_json"]), cities=json.loads(row["cities_json"]),
        salary_min_k=row["salary_min_k"], salary_max_k=row["salary_max_k"], experience=row["experience"],
        education=row["education"], candidate_type=row["candidate_type"], job_type=row["job_type"],
        industries=json.loads(row["industries_json"]), company_sizes=json.loads(row["company_sizes_json"]),
        work_modes=json.loads(row["work_modes_json"]), include_keywords=json.loads(row["include_keywords_json"]),
        exclude_keywords=json.loads(row["exclude_keywords_json"]), enabled=bool(row["enabled"]),
        created_at=row["created_at"], updated_at=row["updated_at"],
    )


def _company_from_row(row) -> TargetCompanyResponse:
    return TargetCompanyResponse(
        id=row["id"], name=row["name"], aliases=json.loads(row["aliases_json"]), official_url=row["official_url"],
        career_url=row["career_url"], target_keywords=json.loads(row["target_keywords_json"]),
        enabled=bool(row["enabled"]), created_at=row["created_at"], updated_at=row["updated_at"],
    )


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value.strip() for value in values if value and value.strip()))


def _looks_like_official_career(url: str, title: str) -> bool:
    haystack = f"{url} {title}".lower()
    return any(token in haystack for token in ("career", "careers", "jobs", "join", "招聘", "职位", "岗位"))


def _salary_text(minimum: int | None, maximum: int | None) -> str | None:
    if minimum is not None and maximum is not None:
        return f"{minimum}-{maximum}k"
    if minimum is not None:
        return f">={minimum}k"
    if maximum is not None:
        return f"<={maximum}k"
    return None
