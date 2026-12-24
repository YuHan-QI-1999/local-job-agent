from __future__ import annotations

import asyncio
import concurrent.futures
import json
import re
import uuid
import urllib.parse
from collections import Counter

from app.connectors.base import SearchQuery
from app.connectors.company_career import CompanyCareerConnector
from app.connectors.web_job_search import WebJobSearchConnector
from app.evidence.service import utc_now
from app.schemas.search_agent import (
    ActionInboxItem,
    CompanyDiscoveryRequest,
    CompanyDiscoveryResponse,
    CareerSiteRegistryItem,
    DailySearchRunCreateRequest,
    DailySearchRunResponse,
    DirectionSuggestion,
    DirectionSuggestionRequest,
    DirectionSuggestionResponse,
    JobSearchTargetResponse,
    JobSearchTargetUpsert,
    PlatformConnectorCapability,
    SearchPlanCreateRequest,
    SearchPlanResponse,
    SearchPlanStepResponse,
    SearchTermPreviewResponse,
    TargetCompanyResponse,
    TargetCompanyUpsert,
)
from app.search_agent.industries import PORTALS, selected_sectors
from app.search_agent.company_discovery import VERIFIED_CAREER_SITES, propose_companies
from app.search_agent.career_site_catalog import CAREER_SITE_ALIASES
from app.jobs.service import list_jobs
from app.jobs.application_links import fresh, listing_url, official_identity
from app.resumes.service import get_resume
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
    experiences = _dedupe(payload.experiences or ([payload.experience] if payload.experience else []))
    candidate_types = _dedupe(payload.candidate_types or ([payload.candidate_type] if payload.candidate_type else []))
    values = (
        target_id, payload.name, payload.preference_text, _dump(payload.company_preferences),
        _dump(payload.roles), _dump(payload.cities), payload.salary_min_k,
        payload.salary_max_k, experiences[0] if experiences else None, _dump(experiences), payload.education,
        candidate_types[0] if candidate_types else None, _dump(candidate_types), payload.job_type,
        _dump(payload.industries), _dump(payload.company_sizes), _dump(payload.work_modes),
        _dump(payload.include_keywords), _dump(payload.exclude_keywords), _dump(payload.role_aliases),
        _dump(payload.locked_keywords), _dump(payload.suggested_keywords), payload.search_mode,
        int(payload.enabled), created_at, now,
    )
    repo.execute(
        """
        INSERT INTO job_search_targets
        (id, name, preference_text, company_preferences_json, roles_json, cities_json, salary_min_k, salary_max_k, experience, experiences_json, education,
         candidate_type, candidate_types_json, job_type, industries_json, company_sizes_json, work_modes_json,
         include_keywords_json, exclude_keywords_json, role_aliases_json, locked_keywords_json,
         suggested_keywords_json, search_mode, enabled, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET name=excluded.name, preference_text=excluded.preference_text, roles_json=excluded.roles_json,
          company_preferences_json=excluded.company_preferences_json,
          cities_json=excluded.cities_json, salary_min_k=excluded.salary_min_k,
          salary_max_k=excluded.salary_max_k, experience=excluded.experience, experiences_json=excluded.experiences_json,
          education=excluded.education, candidate_type=excluded.candidate_type,
          candidate_types_json=excluded.candidate_types_json, job_type=excluded.job_type,
          industries_json=excluded.industries_json, company_sizes_json=excluded.company_sizes_json,
          work_modes_json=excluded.work_modes_json, include_keywords_json=excluded.include_keywords_json,
          exclude_keywords_json=excluded.exclude_keywords_json, role_aliases_json=excluded.role_aliases_json,
          locked_keywords_json=excluded.locked_keywords_json,
          suggested_keywords_json=excluded.suggested_keywords_json, search_mode=excluded.search_mode,
          enabled=excluded.enabled, updated_at=excluded.updated_at
        """,
        values,
    )
    # A saved direction is the source of truth for every later search.  Old
    # plans must not keep creating browser prompts or writing results produced
    # from an earlier snapshot of the direction.
    if existing:
        _supersede_target_search_work(target_id)
    return get_target(target_id)


def get_target(target_id: str) -> JobSearchTargetResponse:
    row = repo.fetch_one("SELECT * FROM job_search_targets WHERE id = ?", (target_id,))
    if row is None:
        raise KeyError(target_id)
    return _target_from_row(row)


def list_targets() -> list[JobSearchTargetResponse]:
    return [_target_from_row(row) for row in repo.fetch_all("SELECT * FROM job_search_targets ORDER BY created_at DESC")]


def preview_search_terms(target_id: str) -> SearchTermPreviewResponse:
    target = get_target(target_id)
    roles = _search_roles(target)
    keywords = _search_keywords(target)
    cities = target.cities or [""]
    platform_queries = [
        " ".join(part for part in [role, *keywords] if part).strip()
        for role in roles
    ]
    public_queries = [
        " ".join(part for part in [role, *keywords, city, "招聘"] if part).strip()
        for role in roles for city in cities
    ]
    return SearchTermPreviewResponse(
        target_id=target.id, search_mode=target.search_mode, core_roles=target.roles,
        accepted_aliases=target.role_aliases, keywords=keywords,
        exclude_keywords=target.exclude_keywords,
        platform_queries=_dedupe(platform_queries), public_queries=_dedupe(public_queries),
        queries=_dedupe(platform_queries),
    )


def upsert_company(payload: TargetCompanyUpsert, company_id: str | None = None) -> TargetCompanyResponse:
    now = utc_now()
    company_id = company_id or f"company_{uuid.uuid4().hex[:16]}"
    existing = repo.fetch_one("SELECT created_at FROM target_companies WHERE id = ?", (company_id,))
    created_at = existing["created_at"] if existing else now
    repo.execute(
        """
        INSERT INTO target_companies
        (id, target_id, name, aliases_json, official_url, career_url, target_keywords_json,
         fit_reason, fit_score, discovery_status, career_access, career_url_source, last_error,
         enabled, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET target_id=excluded.target_id, name=excluded.name, aliases_json=excluded.aliases_json,
          official_url=excluded.official_url, career_url=excluded.career_url,
          target_keywords_json=excluded.target_keywords_json, fit_reason=excluded.fit_reason,
          fit_score=excluded.fit_score, discovery_status=excluded.discovery_status,
          career_access=excluded.career_access, career_url_source=excluded.career_url_source,
          last_error=excluded.last_error,
          enabled=excluded.enabled, updated_at=excluded.updated_at
        """,
        (company_id, payload.target_id, payload.name, _dump(payload.aliases), payload.official_url, payload.career_url,
         _dump(payload.target_keywords), payload.fit_reason, payload.fit_score, payload.discovery_status,
         payload.career_access, payload.career_url_source, payload.last_error, int(payload.enabled), created_at, now),
    )
    return get_company(company_id)


def get_company(company_id: str) -> TargetCompanyResponse:
    row = repo.fetch_one("SELECT * FROM target_companies WHERE id = ?", (company_id,))
    if row is None:
        raise KeyError(company_id)
    return _company_from_row(row)


def list_companies(target_id: str | None = None) -> list[TargetCompanyResponse]:
    _ensure_career_site_registry()
    _repair_known_career_urls(target_id)
    if target_id:
        rows = repo.fetch_all(
            "SELECT * FROM target_companies WHERE target_id=? AND enabled=1 ORDER BY fit_score DESC, name", (target_id,)
        )
    else:
        rows = repo.fetch_all("SELECT * FROM target_companies WHERE enabled=1 ORDER BY fit_score DESC, name")
    stored_job_counts = _stored_official_job_counts(rows)
    return [_company_from_row(row, stored_job_count=stored_job_counts.get(row["id"], 0)) for row in rows]


def list_career_sites(status: str | None = None) -> list[CareerSiteRegistryItem]:
    _ensure_career_site_registry()
    allowed_statuses = {"candidate", "verified", "failing", "rejected"}
    if status is not None and status not in allowed_statuses:
        raise ValueError(f"Unsupported career-site status: {status}")
    rows = repo.fetch_all(
        "SELECT * FROM career_site_registry WHERE country_code='CN'"
        + (" AND status=?" if status else "")
        + " ORDER BY CASE status WHEN 'verified' THEN 0 WHEN 'candidate' THEN 1 WHEN 'failing' THEN 2 ELSE 3 END, company_name",
        (status,) if status else (),
    )
    return [CareerSiteRegistryItem(
        company_name=row["company_name"], career_url=row["career_url"],
        search_url_template=row["search_url_template"], status=row["status"],
        supports_detail=bool(row["supports_detail"]), country_code=row["country_code"],
        source_name=row["source_name"], source_url=row["source_url"],
        success_count=row["success_count"], failure_count=row["failure_count"],
        last_checked_at=row["last_checked_at"], last_success_at=row["last_success_at"],
        last_error=row["last_error"], created_at=row["created_at"], updated_at=row["updated_at"],
    ) for row in rows]


def discover_companies(payload: CompanyDiscoveryRequest, *, build_plan: bool = True) -> CompanyDiscoveryResponse:
    target = get_target(payload.target_id)
    _ensure_career_site_registry()
    # Re-running discovery replaces the previous run for this direction.  This
    # also clears browser tasks left behind by partial/failed older plans.
    if build_plan:
        _supersede_target_search_work(target.id)
    candidates, ai_enhanced, analysis_reason = propose_companies(target, payload.resume_id, payload.max_companies)
    registry_entries = _domestic_registry_entries()
    candidates = _recommendable_company_candidates(
        candidates, registry_entries, payload.max_companies, allow_backfill=not selected_sectors(target),
    )
    repo.execute("UPDATE target_companies SET enabled=0, updated_at=? WHERE target_id=?", (utc_now(), target.id))
    companies: list[TargetCompanyResponse] = []
    for candidate in candidates:
        existing = repo.fetch_one(
            "SELECT id, official_url, career_url, discovery_status, career_access, career_url_source "
            "FROM target_companies WHERE target_id=? AND lower(name)=lower(?)",
            (target.id, candidate["name"]),
        )
        registry_entry = _registry_entry(candidate["name"], registry_entries)
        catalog_url = registry_entry["career_url"] if registry_entry else None
        is_collectable = bool(registry_entry and registry_entry["status"] == "verified")
        manual_career_url = (
            existing["career_url"] if existing and existing["career_url_source"] == "manual" else None
        )
        career_url = manual_career_url or (catalog_url if is_collectable else None)
        official_url = (
            existing["official_url"] if existing and existing["official_url"] else
            catalog_url if registry_entry else None
        )
        companies.append(upsert_company(TargetCompanyUpsert(
            target_id=target.id,
            name=candidate["name"], aliases=candidate["aliases"],
            official_url=official_url,
            career_url=career_url,
            target_keywords=_dedupe([*_search_roles(target), *_search_keywords(target)]),
            fit_reason=candidate["fit_reason"], fit_score=candidate["fit_score"],
            discovery_status="verified" if career_url else "suggested",
            career_access=(existing["career_access"] if manual_career_url else "public" if is_collectable else "unknown"),
            career_url_source=("manual" if manual_career_url else "catalog" if is_collectable else "unknown"),
            last_error=None,
            enabled=True,
        ), existing["id"] if existing else None))
    _repair_known_career_urls(target.id)
    companies = list_companies(target.id)
    plan = create_plan(SearchPlanCreateRequest(
        target_id=target.id,
        company_ids=[company.id for company in companies],
        include_public_search=False,
        search_base_url=payload.search_base_url,
        max_results_per_step=min(100, max(10, payload.jobs_per_company * 2)),
        max_pages_per_company=max(3, min(8 if selected_sectors(target) else 4, payload.jobs_per_company)),
        # Collection and presentation are separate: every in-scope official
        # job is stored; the recommendation endpoint decides what to display.
        max_jobs_per_company=payload.jobs_per_company,
        rate_limit_seconds=0.2,
    )) if companies and build_plan else None
    return CompanyDiscoveryResponse(
        target_id=target.id, companies=companies, plan_id=plan.id if plan else None,
        ai_enhanced=ai_enhanced, analysis_reason=analysis_reason,
    )


def create_plan(payload: SearchPlanCreateRequest) -> SearchPlanResponse:
    target = get_target(payload.target_id)
    companies = [company for company_id in payload.company_ids if (company := get_company(company_id)).enabled]
    now = utc_now()
    plan_id = f"plan_{uuid.uuid4().hex[:16]}"
    step_rows: list[tuple] = []
    estimated_pages = 0

    _ensure_career_site_registry()
    registry_statuses = {
        row["company_name"]: row["status"]
        for row in repo.fetch_all("SELECT company_name, status FROM career_site_registry")
    }
    registry_statuses.update({
        alias: registry_statuses[canonical]
        for alias, canonical in CAREER_SITE_ALIASES.items()
        if canonical in registry_statuses
    })
    for company in companies:
        keywords = _dedupe([*_search_roles(target), *_search_keywords(target), *company.target_keywords])
        catalog_entry_ready = (
            company.career_url_source not in {"catalog", "public_search"}
            or registry_statuses.get(company.name) == "verified"
        )
        if company.career_url and catalog_entry_ready:
            query = {
                "start_urls": [company.career_url], "roles": _search_roles(target), "keywords": keywords,
                "collection_mode": "filtered_catalog",
                "collection_keywords": _collection_keywords(target),
                "max_pages": payload.max_pages_per_company, "max_depth": payload.max_depth,
                "max_results": payload.max_jobs_per_company,
                "rate_limit_seconds": payload.rate_limit_seconds, "parse_as_job": True,
                "company_id": company.id, "company_name": company.name,
                "city": target.cities[0] if target.cities else None,
                "cities": target.cities,
                "candidate_types": target.candidate_types,
                "refresh_existing": payload.refresh_existing,
            }
            step_rows.append(_step_row(plan_id, "company_career", "career_url", f"采集 {company.name} 官网岗位", query, now))
            estimated_pages += payload.max_pages_per_company
            continue
        # Strict official-site mode only schedules entries that have passed the
        # real list -> JD -> detail-link verification flow. New sites are added
        # to the local registry after an explicit verification run.

    if payload.include_public_search:
        cities = target.cities or [""]
        for role in _search_roles(target):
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
                "role_aliases": target.role_aliases, "keywords": _search_keywords(target),
                "exclude_keywords": target.exclude_keywords, "search_mode": target.search_mode,
                "experience": target.experience, "experiences": target.experiences, "education": target.education,
                "candidate_type": target.candidate_type, "candidate_types": target.candidate_types, "job_type": target.job_type,
                "company_sizes": target.company_sizes, "industries": target.industries,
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


def suggest_directions(payload: DirectionSuggestionRequest) -> DirectionSuggestionResponse:
    target = get_target(payload.target_id) if payload.target_id else None
    resume = get_resume(payload.resume_id) if payload.resume_id else None
    existing = set(_dedupe([
        *(target.roles if target else []), *(target.role_aliases if target else []),
        *(target.include_keywords if target else []), *(target.suggested_keywords if target else []),
    ]))
    items: list[DirectionSuggestion] = []

    if resume:
        profile_skills = [str(item).strip() for item in resume.profile.get("skills", []) if str(item).strip()]
        profile_directions = [str(item).strip() for item in resume.profile.get("direction_candidates", []) if str(item).strip()]
        resume_text = f"{resume.target_direction or ''} {resume.raw_text}".lower()
        for role in profile_directions[:8]:
            if role not in existing:
                items.append(DirectionSuggestion(
                    value=role, kind="role", source="resume", confidence=0.84,
                    reason="这是简历分析阶段生成的候选岗位方向，仍需由你确认。",
                ))
        role_rules = (
            ("后端开发", ("java", "spring", "python", "django", "flask", "go", "redis", "mysql")),
            ("前端开发", ("react", "vue", "typescript", "javascript", "前端")),
            ("数据分析", ("sql", "tableau", "power bi", "数据分析", "excel")),
            ("大模型应用开发", ("llm", "rag", "agent", "大模型", "langchain")),
            ("产品经理", ("产品经理", "需求分析", "prd", "用户研究")),
            ("算法工程师", ("pytorch", "tensorflow", "机器学习", "深度学习", "算法")),
        )
        for role, tokens in role_rules:
            matched = [token for token in tokens if token in resume_text]
            if matched and role not in existing:
                items.append(DirectionSuggestion(
                    value=role, kind="role", source="resume", confidence=min(0.9, 0.58 + len(matched) * 0.08),
                    reason=f"简历中出现了 {', '.join(matched[:3])} 等相关经历或技能。",
                ))
        for skill in profile_skills[:12]:
            if skill not in existing:
                items.append(DirectionSuggestion(
                    value=skill, kind="keyword", source="resume", confidence=0.72,
                    reason="该技能已从简历中识别，可用于扩大相关岗位的召回。",
                ))

        skill_set = {skill.lower() for skill in profile_skills}
        market_titles: Counter[str] = Counter()
        for job in list_jobs(limit=500):
            job_skills = {str(skill).lower() for skill in job.skills}
            if skill_set and skill_set.intersection(job_skills):
                market_titles[job.title.strip()] += 1
        for title, count in market_titles.most_common(5):
            if title and title not in existing and not any(item.value == title for item in items):
                items.append(DirectionSuggestion(
                    value=title, kind="role", source="market", confidence=min(0.86, 0.6 + count * 0.04),
                    reason=f"本地已收录岗位中有 {count} 个同名方向与简历技能重合。",
                ))

    if target:
        for value in target.suggested_keywords:
            if value not in existing:
                items.append(DirectionSuggestion(
                    value=value, kind="keyword", source="existing_target", confidence=0.7,
                    reason="这是该方向此前保留的扩展搜索词。",
                ))
    unique: dict[tuple[str, str], DirectionSuggestion] = {}
    for item in sorted(items, key=lambda candidate: candidate.confidence, reverse=True):
        unique.setdefault((item.kind, item.value.lower()), item)
    return DirectionSuggestionResponse(items=list(unique.values())[:16])


def create_daily_search_run(payload: DailySearchRunCreateRequest) -> DailySearchRunResponse:
    target = get_target(payload.target_id)
    company_ids = [row["id"] for row in repo.fetch_all(
        "SELECT id FROM target_companies WHERE target_id=? AND enabled=1 ORDER BY fit_score DESC",
        (target.id,),
    )]
    if not company_ids and selected_sectors(target) and not repo.fetch_one(
        "SELECT 1 FROM target_companies WHERE target_id=? LIMIT 1", (target.id,)
    ):
        # A fresh library must reach the industry collectors on the first daily run.
        discovered = discover_companies(CompanyDiscoveryRequest(target_id=target.id), build_plan=False)
        company_ids = [c.id for c in discovered.companies if c.career_url]
    connectors = (
        payload.platform_connectors or [item.connector_id for item in PLATFORM_CAPABILITIES]
    ) if payload.include_platform_search else []
    plan = create_plan(SearchPlanCreateRequest(
        target_id=target.id,
        company_ids=company_ids,
        include_public_search=payload.include_public_search,
        search_base_url=payload.search_base_url,
        # The local database is the cache. Fetch the filtered company catalog
        # once, then let URL/content-hash upserts make later duty runs cheap.
        max_jobs_per_company=100,
        refresh_existing=False,
        platform_modes=["condition_form"] if connectors else [],
        platform_connectors=connectors,
    ))
    now = utc_now()
    run_id = f"daily_{uuid.uuid4().hex[:16]}"
    sources = [label for enabled, label in (
        (payload.include_public_search, "公开来源"), (bool(connectors), f"{len(connectors)} 个招聘平台")
    ) if enabled]
    summary = f"正在为“{target.name}”搜索，{'与'.join(sources) or '本地计划'}已进入队列。"
    repo.execute(
        """INSERT INTO daily_search_runs
        (id, target_id, plan_id, status, summary, created_at, started_at)
        VALUES (?, ?, ?, 'running', ?, ?, ?)""",
        (run_id, target.id, plan.id, summary, now, now),
    )
    return get_daily_search_run(run_id)


def execute_daily_search_run(run_id: str) -> None:
    run = get_daily_search_run(run_id)
    plan = execute_plan(run.plan_id)
    status = "waiting_user" if plan.status == "waiting_user" else plan.status
    found_count = sum(step.result_count for step in plan.steps)
    summary = f"本轮已发现 {found_count} 个岗位线索。" if found_count else "自动搜索已执行；已登录平台任务可能需要你确认页面。"
    repo.execute(
        "UPDATE daily_search_runs SET status=?, summary=?, finished_at=? WHERE id=?",
        (status, summary, utc_now() if status in {"completed", "partial_failed", "failed"} else None, run_id),
    )


def get_daily_search_run(run_id: str) -> DailySearchRunResponse:
    row = repo.fetch_one("SELECT * FROM daily_search_runs WHERE id=?", (run_id,))
    if row is None:
        raise KeyError(run_id)
    return DailySearchRunResponse(**dict(row))


def list_daily_search_runs(limit: int = 30) -> list[DailySearchRunResponse]:
    # Recover historical runs whose linked plan reached a terminal state while
    # the process was restarted or older plan-status aggregation got stuck.
    repo.execute(
        """UPDATE daily_search_runs
           SET status=(SELECT p.status FROM search_plans p WHERE p.id=daily_search_runs.plan_id),
               finished_at=COALESCE(
                   finished_at,
                   (SELECT p.finished_at FROM search_plans p WHERE p.id=daily_search_runs.plan_id),
                   ?
               )
           WHERE status='running'
             AND plan_id IN (
                 SELECT id FROM search_plans
                 WHERE status IN ('completed','partial_failed','failed','cancelled','superseded')
             )""",
        (utc_now(),),
    )
    return [DailySearchRunResponse(**dict(row)) for row in repo.fetch_all(
        "SELECT * FROM daily_search_runs ORDER BY created_at DESC LIMIT ?", (limit,)
    )]


def list_action_inbox() -> list[ActionInboxItem]:
    items: list[ActionInboxItem] = []
    ready_platforms: set[str] = set()
    for row in repo.fetch_all(
        """SELECT id, platform FROM browser_tasks
        WHERE status='ready' ORDER BY updated_at DESC LIMIT 8"""
    ):
        if row["platform"] in ready_platforms:
            continue
        ready_platforms.add(row["platform"])
        items.append(ActionInboxItem(
            id=f"browser-ready:{row['id']}", kind="browser_ready",
            title=f"在浏览器扩展中执行 {row['platform']} 任务",
            detail="任务已经排好队。打开对应平台并在本地扩展中点击“执行下一个任务”。",
            action_label="查看执行指引", action_view="search", related_id=row["id"], priority=95,
        ))
    for row in repo.fetch_all(
        """SELECT id, platform, user_action_reason FROM browser_tasks
        WHERE status='waiting_user' ORDER BY updated_at DESC"""
    ):
        items.append(ActionInboxItem(
            id=f"browser:{row['id']}", kind="browser_action", title=f"继续 {row['platform']} 页面任务",
            detail=row["user_action_reason"] or "请检查登录、验证码或当前搜索条件。",
            action_label="现在处理", action_view="search", related_id=row["id"], priority=100,
        ))
    for row in repo.fetch_all(
        """SELECT tj.id, jp.title,
                  COUNT(tpi.id) AS total,
                  SUM(CASE WHEN tpi.status='ready' THEN 1 ELSE 0 END) AS ready_count
           FROM target_jobs tj JOIN job_posts jp ON jp.id=tj.job_post_id
           JOIN target_practice_items tpi ON tpi.target_job_id=tj.id
           WHERE tj.status NOT IN ('rejected', 'archived')
           GROUP BY tj.id, jp.title HAVING ready_count < total
           ORDER BY tj.updated_at DESC LIMIT 5"""
    ):
        remaining = row["total"] - (row["ready_count"] or 0)
        items.append(ActionInboxItem(
            id=f"practice:{row['id']}", kind="practice_action", title=f"继续准备“{row['title']}”",
            detail=f"还有 {remaining} 道岗位问题尚未标记为已掌握。",
            action_label="继续练习", action_view="targets", related_id=row["id"], priority=55,
        ))
    for row in repo.fetch_all(
        """SELECT ae.id, ae.application_id, ae.title, ae.due_at, jp.title AS job_title
           FROM application_events ae
           JOIN applications a ON a.id=ae.application_id
           JOIN job_posts jp ON jp.id=a.job_post_id
           WHERE ae.status='todo' AND ae.event_type NOT IN ('open_source', 'submit')
           ORDER BY CASE WHEN ae.due_at IS NULL OR ae.due_at='' THEN 1 ELSE 0 END,
                    ae.due_at, ae.created_at LIMIT 8"""
    ):
        due = f"截止 {row['due_at']}" if row["due_at"] else "尚未设置时间"
        items.append(ActionInboxItem(
            id=f"application:{row['id']}", kind="application_action",
            title=f"{row['job_title']}：{row['title']}", detail=due,
            action_label="打开进度", action_view="apply", related_id=row["application_id"], priority=65,
        ))
    for row in repo.fetch_all(
        """SELECT ap.id, ap.target_id, jst.name, ap.last_status, ap.last_error
           FROM automation_policies ap JOIN job_search_targets jst ON jst.id=ap.target_id
           WHERE ap.last_status IN ('failed', 'partial_failed') ORDER BY ap.updated_at DESC LIMIT 5"""
    ):
        items.append(ActionInboxItem(
            id=f"automation:{row['id']}", kind="automation_error",
            title=f"“{row['name']}”自动搜索未完整完成", detail=row["last_error"] or "请检查搜索服务或来源设置。",
            action_label="检查值班设置", action_view="directions", related_id=row["target_id"], priority=85,
        ))
    for row in repo.fetch_all(
        """SELECT tj.id, tj.resume_id, jp.title,
                  (SELECT COUNT(*) FROM match_reports mr WHERE mr.job_post_id=tj.job_post_id) AS match_count,
                  (SELECT COUNT(*) FROM preparation_reports pr WHERE pr.job_post_id=tj.job_post_id) AS prep_count
           FROM target_jobs tj JOIN job_posts jp ON jp.id=tj.job_post_id
           WHERE tj.status NOT IN ('rejected', 'archived') ORDER BY tj.updated_at DESC LIMIT 8"""
    ):
        if not row["resume_id"]:
            title, detail = f"为“{row['title']}”选择简历", "没有简历就无法生成真实的匹配和准备建议。"
        elif not row["match_count"]:
            title, detail = f"继续分析“{row['title']}”", "这个重点岗位还没有完成简历匹配分析。"
        elif not row["prep_count"]:
            title, detail = f"准备“{row['title']}”", "匹配已经完成，可以生成第一版岗位准备内容。"
        else:
            continue
        items.append(ActionInboxItem(
            id=f"target:{row['id']}", kind="target_action", title=title, detail=detail,
            action_label="打开岗位", action_view="targets", related_id=row["id"], priority=70,
        ))
    if not list_targets():
        items.append(ActionInboxItem(
            id="setup:direction", kind="setup", title="先确认你的求职方向",
            detail="系统可以从简历和已收录岗位给出建议，但核心岗位词始终由你决定。",
            action_label="设置方向", action_view="directions", priority=90,
        ))
    elif not list_daily_search_runs(limit=1):
        items.append(ActionInboxItem(
            id="search:first", kind="search", title="开始第一次今日找岗",
            detail="系统会自动生成搜索词并安排可用来源。",
            action_label="开始找岗", action_view="home", priority=80,
        ))
    return sorted(items, key=lambda item: item.priority, reverse=True)


def execute_plan(plan_id: str) -> SearchPlanResponse:
    plan = get_plan(plan_id)
    if plan.status in {"cancelled", "superseded"}:
        return plan
    now = utc_now()
    repo.execute("UPDATE search_plans SET status='running', started_at=? WHERE id=?", (now, plan_id))
    executable_steps: list[SearchPlanStepResponse] = []
    for step in plan.steps:
        current = repo.fetch_one("SELECT status FROM search_plans WHERE id=?", (plan_id,))
        if current is None or current["status"] != "running":
            break
        if step.requires_user_action:
            ensure_task_for_plan_step(step)
            repo.execute("UPDATE search_plan_steps SET status='waiting_user', updated_at=? WHERE id=?", (utc_now(), step.id))
            continue
        executable_steps.append(step)
    # Company career pages are independent. A small pool avoids the previous
    # 20-company serial runtime without opening an aggressive number of browser
    # sessions against public sites.
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(executable_steps) or 1)) as executor:
        futures = {executor.submit(_execute_step, plan_id, step): step for step in executable_steps}
        for future in concurrent.futures.as_completed(futures):
            step = futures[future]
            try:
                future.result()
            except Exception as exc:
                if step.query.get("company_id"):
                    _record_company_collection_failure(step.query["company_id"], str(exc))
                if step.query.get("company_name"):
                    _record_registry_result(str(step.query["company_name"]), success=False, error=str(exc))
                repo.execute(
                    "UPDATE search_plan_steps SET status='failed', error=?, updated_at=? WHERE id=?",
                    (str(exc), utc_now(), step.id),
                )
    refreshed = get_plan(plan_id)
    if refreshed.status in {"cancelled", "superseded"}:
        return refreshed
    status = _aggregate_plan_status(step.status for step in refreshed.steps)
    repo.execute("UPDATE search_plans SET status=?, finished_at=? WHERE id=?", (status, utc_now(), plan_id))
    return get_plan(plan_id)


def _aggregate_plan_status(step_statuses) -> str:
    statuses = set(step_statuses)
    if not statuses or statuses <= {"completed"}:
        return "completed"
    # Import tasks use partial_failed when some discovered URLs fail while
    # others are stored successfully. Previously only the literal `failed`
    # value was recognized, leaving a finished plan permanently `running`.
    if statuses & {"failed", "partial_failed"}:
        return "partial_failed"
    if statuses <= {"completed", "waiting_user"}:
        return "waiting_user"
    if statuses & {"running", "pending"}:
        return "running"
    if statuses <= {"completed", "cancelled"}:
        return "partial_failed"
    return "running"


def _execute_step(plan_id: str, step: SearchPlanStepResponse) -> None:
    query = step.query
    repo.execute("UPDATE search_plan_steps SET status='running', updated_at=? WHERE id=?", (utc_now(), step.id))
    if query.get("company_id") and query.get("purpose") == "discover_career":
        repo.execute(
            "UPDATE target_companies SET discovery_status='searching', last_error=NULL, updated_at=? WHERE id=?",
            (utc_now(), query["company_id"]),
        )
    if step.connector_id == "company_career":
        connector = CompanyCareerConnector()
        if query.get("company_name") in PORTALS:
            # Reconcile changes even when the updated listing no longer matches our city.
            connector.known_listings = {
                row["source_url"]: short_hash(row["description"].strip()) for row in repo.fetch_all(
                    "SELECT source_url, description FROM job_posts WHERE company_name_raw=? AND source_url IS NOT NULL",
                    (query["company_name"],),
                )
            }
        search_query = SearchQuery(keyword=" ".join(query.get("keywords", [])), filters=query)
    elif step.connector_id == "web_job_search":
        connector = WebJobSearchConnector()
        search_query = SearchQuery(keyword=str(query.get("keyword") or ""), city=query.get("city"), filters=query)
    else:
        raise ValueError(f"unsupported executable connector: {step.connector_id}")
    results = asyncio.run(connector.search(search_query))
    if (step.connector_id == "company_career" and not results and query.get("company_name")
            and query["company_name"] not in PORTALS):
        registry_row = repo.fetch_one(
            "SELECT status FROM career_site_registry WHERE company_name=?",
            (str(query["company_name"]),),
        )
        if registry_row and registry_row["status"] == "verified":
            # A public SPA may occasionally finish navigation before its list
            # request settles, especially during a multi-company run. Retry the
            # empty discovery once before creating a failed import task. The
            # browser semaphore in the connector keeps this retry controlled.
            results = asyncio.run(connector.search(search_query))
    if step.connector_id == "company_career" and not results and query.get("collection_mode") == "filtered_catalog":
        # A healthy official source can legitimately have no jobs after city,
        # job-family and candidate-type filters. Network/parser failures raise
        # above; an empty filtered catalog is not a broken collector.
        if query.get("company_id"):
            repo.execute(
                "UPDATE target_companies SET discovery_status='verified', last_error=NULL, updated_at=? WHERE id=?",
                (utc_now(), query["company_id"]),
            )
        if query.get("company_name"):
            _record_registry_result(str(query["company_name"]), success=True)
        repo.execute(
            "UPDATE search_plan_steps SET status='completed', result_count=0, error=NULL, updated_at=? WHERE id=?",
            (utc_now(), step.id),
        )
        return
    current = repo.fetch_one("SELECT status FROM search_plans WHERE id=?", (plan_id,))
    if current is None or current["status"] != "running":
        repo.execute(
            "UPDATE search_plan_steps SET status='cancelled', error=?, updated_at=? WHERE id=?",
            ("求职方向或公司偏好已更新，本轮旧检索已停止。", utc_now(), step.id),
        )
        return
    if step.connector_id == "web_job_search" and query.get("purpose") == "discover_career":
        career_results = sorted(
            [result for result in results if result.url and _looks_like_official_career(result.url, result.title)],
            key=lambda result: _career_url_score(result.url, result.title, str(query.get("company") or "")),
            reverse=True,
        )
        career_urls = [result.url for result in career_results]
        if career_urls:
            career_url = career_urls[0]
            career_access = _career_access_hint(career_url, career_results[0].title)
            if query.get("company_id"):
                repo.execute(
                    """UPDATE target_companies SET career_url=?, discovery_status='verified',
                       career_access=?, career_url_source='public_search', last_error=NULL, updated_at=? WHERE id=?""",
                    (career_url, career_access, utc_now(), query["company_id"]),
                )
            connector = CompanyCareerConnector()
            career_filters = {
                "start_urls": [career_url], "keywords": [query.get("role") or ""],
                "max_pages": query.get("max_results", 20),
                "max_results": query.get("max_jobs_per_company", 5), "max_depth": 2,
                "rate_limit_seconds": query.get("rate_limit_seconds", 1.0),
            }
            results = asyncio.run(connector.search(SearchQuery(keyword=str(query.get("role") or ""), filters=career_filters)))
        elif query.get("company_id"):
            repo.execute(
                "UPDATE target_companies SET discovery_status='unverified', last_error=?, updated_at=? WHERE id=?",
                ("公开搜索完成，但没有找到可信的公司官方招聘入口", utc_now(), query["company_id"]),
            )
    elif step.connector_id == "web_job_search" and query.get("purpose") == "discover_company_jobs":
        career_host = (urllib.parse.urlparse(str(query.get("career_url") or "")).hostname or "").lower()
        if career_host:
            results = [
                result for result in results
                if (urllib.parse.urlparse(result.url or "").hostname or "").lower() == career_host
            ]
        results = [result for result in results if _looks_like_job_search_result(result, query)]
    elif step.connector_id == "web_job_search" and query.get("purpose") == "discover_jobs":
        results = [result for result in results if _looks_like_job_search_result(result, query)]
    items = [(result.url, result.title) for result in results if result.url]
    if step.connector_id == "company_career":
        # The same vacancy can occur in multiple terms or with tracking parameters.
        distinct = {}
        for url, title in items:
            url = listing_url(url)
            key = official_identity(url, query.get("company_name")) or url
            distinct.setdefault(key, (url, title))
        items = list(distinct.values())
    discovered_count = len(items)
    if step.connector_id == "company_career" and not query.get("refresh_existing", True) and items:
        urls = [url for url, _title in items]
        placeholders = ",".join("?" for _ in urls)
        existing_rows = repo.fetch_all(
            f"""SELECT source_url, city, job_type, experience, description, detail_fetched_at
                FROM job_posts WHERE source_url IN ({placeholders})""",
            tuple(urls),
        )
        listing = dict(items)
        existing_urls = {
            str(row["source_url"]) for row in existing_rows
            if _existing_job_is_reusable(row, query, listing[row["source_url"]])
        }
        if existing_urls:
            seen_at = utc_now()
            seen_placeholders = ",".join("?" for _ in existing_urls)
            repo.execute(
                f"UPDATE job_posts SET last_seen_at=? WHERE source_url IN ({seen_placeholders})",
                (seen_at, *sorted(existing_urls)),
            )
        items = [(url, title) for url, title in items if url not in existing_urls]
        if not items:
            if query.get("company_id"):
                repo.execute(
                    "UPDATE target_companies SET discovery_status='verified', last_error=NULL, updated_at=? WHERE id=?",
                    (utc_now(), query["company_id"]),
                )
            if query.get("company_name"):
                _record_registry_result(str(query["company_name"]), success=True)
            repo.execute(
                "UPDATE search_plan_steps SET status='completed', result_count=?, error=NULL, updated_at=? WHERE id=?",
                (discovered_count, utc_now(), step.id),
            )
            return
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
    if query.get("company_id") and step.connector_id in {"company_career", "web_job_search"}:
        if task.status == "completed":
            repo.execute(
                "UPDATE target_companies SET discovery_status='verified', last_error=NULL, updated_at=? WHERE id=?",
                (utc_now(), query["company_id"]),
            )
            if query.get("company_name"):
                _record_registry_result(str(query["company_name"]), success=True)
        else:
            _record_company_collection_failure(
                query["company_id"], "\n".join(task.errors) or f"岗位采集任务状态：{task.status}",
            )
            if query.get("company_name"):
                _record_registry_result(
                    str(query["company_name"]), success=False,
                    error="\n".join(task.errors) or f"岗位采集任务状态：{task.status}",
                )
    repo.execute(
        "UPDATE search_plan_steps SET status=?, task_id=?, result_count=?, error=?, updated_at=? WHERE id=?",
        ("completed" if task.status == "completed" else task.status, task_id, discovered_count,
         "\n".join(task.errors) if task.errors else None, utc_now(), step.id),
    )


def get_plan(plan_id: str) -> SearchPlanResponse:
    row = repo.fetch_one("SELECT * FROM search_plans WHERE id = ?", (plan_id,))
    if row is None:
        raise KeyError(plan_id)
    steps = [_step_from_row(item) for item in repo.fetch_all("SELECT * FROM search_plan_steps WHERE plan_id=? ORDER BY step_order, created_at, id", (plan_id,))]
    # Repair plans completed by older code that wrote finished_at but failed to
    # recognize a partial_failed import step, leaving the UI busy forever.
    if row["status"] == "running" and row["finished_at"] and not any(
        step.status in {"pending", "running"} for step in steps
    ):
        repaired_status = _aggregate_plan_status(step.status for step in steps)
        if repaired_status != "running":
            repo.execute("UPDATE search_plans SET status=? WHERE id=?", (repaired_status, plan_id))
            row = repo.fetch_one("SELECT * FROM search_plans WHERE id = ?", (plan_id,))
    return SearchPlanResponse(
        id=row["id"], target_id=row["target_id"], name=row["name"], status=row["status"],
        estimated_pages=row["estimated_pages"], created_at=row["created_at"], started_at=row["started_at"],
        finished_at=row["finished_at"], steps=steps,
    )


def list_plans() -> list[SearchPlanResponse]:
    rows = repo.fetch_all("SELECT id FROM search_plans ORDER BY created_at DESC")
    return [get_plan(row["id"]) for row in rows]


def _supersede_target_search_work(target_id: str) -> None:
    """Stop queued work whose query snapshot belongs to an older direction."""
    now = utc_now()
    reason = "求职方向或公司偏好已更新，本轮旧检索已停止。"
    repo.execute(
        """UPDATE browser_tasks SET status='cancelled', requires_user_action=0,
                  user_action_reason=NULL, error=?, finished_at=?, updated_at=?
           WHERE status IN ('ready','claimed','running','waiting_user')
             AND search_plan_step_id IN (
               SELECT s.id FROM search_plan_steps s
               JOIN search_plans p ON p.id=s.plan_id WHERE p.target_id=?
             )""",
        (reason, now, now, target_id),
    )
    repo.execute(
        """UPDATE search_plan_steps SET status='cancelled', error=?, updated_at=?
           WHERE status IN ('pending','running','waiting_user')
             AND plan_id IN (SELECT id FROM search_plans WHERE target_id=?)""",
        (reason, now, target_id),
    )
    repo.execute(
        """UPDATE search_plans SET status='superseded', finished_at=?
           WHERE target_id=? AND status IN ('draft','running','waiting_user','partial_failed')""",
        (now, target_id),
    )
    repo.execute(
        """UPDATE daily_search_runs SET status='superseded', finished_at=?
           WHERE status='running'
             AND plan_id IN (SELECT id FROM search_plans WHERE target_id=? AND status='superseded')""",
        (now, target_id),
    )


def _repair_known_career_urls(target_id: str | None = None) -> None:
    """Hydrate known company-owned entries and discard stale/third-party URLs."""
    verified_registry_urls = _verified_registry_urls()
    rows = repo.fetch_all(
        "SELECT id, name, career_url, career_url_source FROM target_companies WHERE enabled=1" + (" AND target_id=?" if target_id else ""),
        (target_id,) if target_id else (),
    )
    repairs = []
    clears = []
    now = utc_now()
    for row in rows:
        career_url = verified_registry_urls.get(row["name"])
        current_url = str(row["career_url"] or "")
        current_host = (urllib.parse.urlparse(current_url).hostname or "").lower()
        if career_url and row["career_url_source"] != "manual" and current_url != career_url:
            repairs.append((career_url, now, row["id"]))
        elif not career_url and (
            row["career_url_source"] in {"catalog", "public_search"}
            or current_host.endswith(("mokahr.com", "mokahr.cn"))
            or (row["name"] == "知乎" and current_host and not current_host.endswith("zhihu.com"))
        ):
            clears.append((now, row["id"]))
    if repairs:
        repo.execute_many(
            """UPDATE target_companies
               SET career_url=?, discovery_status='verified', career_access='public',
                   career_url_source='catalog', last_error=NULL, updated_at=?
               WHERE id=?""",
            repairs,
        )
    if clears:
        repo.execute_many(
            """UPDATE target_companies
               SET career_url=NULL, discovery_status='suggested', career_access='unknown',
                   career_url_source='unknown', last_error=NULL, updated_at=?
               WHERE id=?""",
            clears,
        )


def _ensure_career_site_registry() -> None:
    now = utc_now()
    rows = [
        (name, career_url, search_template, now, now)
        for name, (career_url, search_template) in VERIFIED_CAREER_SITES.items()
    ]
    repo.execute_many(
        """INSERT INTO career_site_registry
           (company_name, career_url, search_url_template, status, supports_detail,
            success_count, failure_count, created_at, updated_at)
           VALUES (?, ?, ?, 'verified', 1, 0, 0, ?, ?)
           ON CONFLICT(company_name) DO UPDATE SET
             career_url=excluded.career_url,
             search_url_template=excluded.search_url_template,
             status=CASE WHEN career_site_registry.status='failing' THEN 'failing' ELSE 'verified' END,
             supports_detail=1, updated_at=excluded.updated_at""",
        rows,
    )


def _verified_registry_urls() -> dict[str, str]:
    urls = {
        row["company_name"]: row["career_url"]
        for row in repo.fetch_all(
            "SELECT company_name, career_url FROM career_site_registry WHERE status='verified' AND country_code='CN'"
        )
    }
    urls.update({alias: urls[canonical] for alias, canonical in CAREER_SITE_ALIASES.items() if canonical in urls})
    return urls


def _domestic_registry_entries() -> dict[str, dict]:
    return {
        row["company_name"]: dict(row)
        for row in repo.fetch_all(
            "SELECT company_name, career_url, status FROM career_site_registry WHERE country_code='CN'"
        )
    }


def _registry_entry(name: str, entries: dict[str, dict]) -> dict | None:
    return entries.get(name) or entries.get(CAREER_SITE_ALIASES.get(name, ""))


def _recommendable_company_candidates(
    candidates: list[dict],
    registry_entries: dict[str, dict],
    max_companies: int, *, allow_backfill: bool = True,
) -> list[dict]:
    """Return verified collectors first, then known company-owned websites.

    Candidate sites stay visible as website recommendations, but never receive
    a collection URL or a plan step until a real list -> detail run succeeds.
    """
    verified: list[dict] = []
    website_only: list[dict] = []
    seen: set[str] = set()
    for candidate in candidates:
        name = str(candidate.get("name") or "").strip()
        if not name or name in seen:
            continue
        entry = _registry_entry(name, registry_entries)
        if not entry:
            continue
        (verified if entry["status"] == "verified" else website_only).append(candidate)
        seen.add(name)

    if not allow_backfill:
        return [*verified, *website_only][:max_companies]

    # A broad preference should always expose all proven collectors before
    # adding fallback companies that were not part of the tailored proposal.
    for index, (name, entry) in enumerate(registry_entries.items()):
        if len(verified) + len(website_only) >= max_companies:
            break
        if entry["status"] != "verified" or name in seen:
            continue
        verified.append({
            "name": name,
            "aliases": [],
            "fit_reason": "招聘官网已通过真实岗位采集验证，可稳定检查与你方向相关的机会。",
            "fit_score": max(45, 58 - index * 0.2),
        })
        seen.add(name)
    return [*verified, *website_only][:max_companies]


def _record_registry_result(company_name: str, *, success: bool, error: str | None = None) -> None:
    now = utc_now()
    if success:
        repo.execute(
            """UPDATE career_site_registry SET success_count=success_count+1,
               failure_count=0, last_checked_at=?, last_success_at=?, last_error=NULL,
               status='verified', updated_at=? WHERE company_name=?""",
            (now, now, now, company_name),
        )
    else:
        repo.execute(
            """UPDATE career_site_registry SET failure_count=failure_count+1,
               status=CASE WHEN failure_count + 1 >= 3 THEN 'failing' ELSE status END,
               last_checked_at=?, last_error=?, updated_at=? WHERE company_name=?""",
            (now, (error or "岗位采集失败")[:450], now, company_name),
        )


def _record_company_collection_failure(company_id: str, error: str) -> None:
    company = repo.fetch_one("SELECT career_url FROM target_companies WHERE id=?", (company_id,))
    has_known_entry = bool(company and company["career_url"])
    repo.execute(
        "UPDATE target_companies SET discovery_status=?, last_error=?, updated_at=? WHERE id=?",
        (
            "verified" if has_known_entry else "failed",
            ("岗位采集失败：" if has_known_entry else "招聘入口检索失败：") + error[:450],
            utc_now(),
            company_id,
        ),
    )


def _looks_like_job_search_result(result, query: dict) -> bool:
    text = " ".join([
        str(result.title or ""), str(result.snippet or ""), str(result.url or ""),
    ]).lower()
    job_signals = (
        "招聘", "职位", "岗位", "工程师", "开发", "job", "jobs", "career",
        "position", "vacancy", "engineer", "developer", "hiring",
    )
    if not any(signal in text for signal in job_signals):
        return False
    role_terms = _role_match_terms(str(query.get("role") or ""))
    company = str(query.get("company") or "").strip().lower()
    if company and company not in text:
        # An official-site constrained result need not repeat the company name.
        career_host = (urllib.parse.urlparse(str(query.get("career_url") or "")).hostname or "").lower()
        result_host = (urllib.parse.urlparse(str(result.url or "")).hostname or "").lower()
        if not career_host or result_host != career_host:
            return False
    return not role_terms or any(term in text for term in role_terms)


def _existing_job_is_reusable(row, query: dict, incoming: str = "") -> bool:
    """Compare complete inline JDs. Periodically re-fetch summary-only sources."""
    if incoming:
        if "岗位职责" in incoming or "职位描述" in incoming or "任职要求" in incoming:
            if incoming.strip() != (row["description"] or "").strip():
                return False
        elif not fresh(row["detail_fetched_at"], minutes=24 * 60):
            return False
    if query.get("cities") and not row["city"]:
        return False
    experience = str(row["experience"] or "")
    if re.search(r"\b20\d{2}\s*年", experience):
        return False
    wanted_types = " ".join(str(value) for value in query.get("candidate_types", []))
    if any(token in wanted_types for token in ("校招", "应届", "实习")) and not row["job_type"]:
        evidence = f"{row['description'] or ''} {row['source_url'] or ''}".lower()
        if not any(token in evidence for token in ("实习", "校招", "应届", "校园招聘", "/campus/", "graduate", "intern")):
            return False
    return True


def _role_match_terms(role: str) -> list[str]:
    normalized = role.strip().lower()
    if not normalized:
        return []
    terms = [normalized]
    for suffix in ("工程师", "开发工程师", "开发", "实习生", "专家", "经理"):
        shortened = normalized.removesuffix(suffix).strip()
        if len(shortened) >= 2:
            terms.append(shortened)
    terms.extend(token for token in normalized.replace("/", " ").replace("-", " ").split() if len(token) >= 3)
    return _dedupe(terms)


def _public_query(target, payload, *, role=None, city=None, company=None, purpose: str) -> dict:
    resolved_role = role or target.roles[0]
    keyword_parts = [company.name if company else "", resolved_role, *_search_keywords(target), city or "", "招聘 岗位"]
    if purpose == "discover_career":
        official_host = urllib.parse.urlparse(company.official_url or "").hostname if company else None
        keyword_parts.extend(["career careers jobs join us", f"site:{official_host}" if official_host else ""])
    return {
        "keyword": " ".join(part for part in keyword_parts if part), "role": resolved_role, "city": city,
        "company": company.name if company else None, "candidate_type": target.candidate_type,
        "candidate_types": target.candidate_types,
        "job_type": target.job_type,
        "salary": _salary_text(target.salary_min_k, target.salary_max_k),
        "experience": target.experience, "experiences": target.experiences, "education": target.education,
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
    experiences = json.loads(row["experiences_json"]) if row["experiences_json"] else []
    candidate_types = json.loads(row["candidate_types_json"]) if row["candidate_types_json"] else []
    if not experiences and row["experience"]:
        experiences = [row["experience"]]
    if not candidate_types and row["candidate_type"]:
        candidate_types = [row["candidate_type"]]
    return JobSearchTargetResponse(
        id=row["id"], name=row["name"], preference_text=row["preference_text"],
        company_preferences=json.loads(row["company_preferences_json"]),
        roles=json.loads(row["roles_json"]), cities=json.loads(row["cities_json"]),
        salary_min_k=row["salary_min_k"], salary_max_k=row["salary_max_k"], experience=experiences[0] if experiences else None,
        experiences=experiences, education=row["education"], candidate_type=candidate_types[0] if candidate_types else None,
        candidate_types=candidate_types, job_type=row["job_type"],
        industries=json.loads(row["industries_json"]), company_sizes=json.loads(row["company_sizes_json"]),
        work_modes=json.loads(row["work_modes_json"]), include_keywords=json.loads(row["include_keywords_json"]),
        exclude_keywords=json.loads(row["exclude_keywords_json"]),
        role_aliases=json.loads(row["role_aliases_json"]),
        locked_keywords=json.loads(row["locked_keywords_json"]),
        suggested_keywords=json.loads(row["suggested_keywords_json"]), search_mode=row["search_mode"],
        enabled=bool(row["enabled"]),
        created_at=row["created_at"], updated_at=row["updated_at"],
    )


def _company_from_row(row, *, stored_job_count: int = 0) -> TargetCompanyResponse:
    return TargetCompanyResponse(
        id=row["id"], target_id=row["target_id"], name=row["name"], aliases=json.loads(row["aliases_json"]), official_url=row["official_url"],
        career_url=row["career_url"], target_keywords=json.loads(row["target_keywords_json"]),
        fit_reason=row["fit_reason"], fit_score=row["fit_score"], discovery_status=row["discovery_status"],
        career_access=row["career_access"], career_url_source=row["career_url_source"],
        last_error=row["last_error"],
        enabled=bool(row["enabled"]), stored_job_count=stored_job_count, created_at=row["created_at"], updated_at=row["updated_at"],
    )


# Some companies intentionally use a separate campus/intern domain.  These are
# still first-party career sites and must be grouped with the same company.
_CAREER_HOST_ALIASES: dict[str, set[str]] = {
    "careers.tencent.com": {"join.qq.com"},
    "join.qq.com": {"careers.tencent.com"},
    "zhaopin.kuaishou.cn": {"campus.kuaishou.cn"},
    "campus.kuaishou.cn": {"zhaopin.kuaishou.cn"},
    "hr.xiaomi.com": {"xiaomi.jobs.f.mioffice.cn"},
    "xiaomi.jobs.f.mioffice.cn": {"hr.xiaomi.com"},
    "career.vivo.com": {"hr-campus.vivo.com"},
    "hr-campus.vivo.com": {"career.vivo.com"},
    "join.yuewen.com": {"yuewen.zhiye.com"},
    "yuewen.zhiye.com": {"join.yuewen.com"},
}


def _normalized_company_name(value: str | None) -> str:
    return re.sub(r"(有限责任公司|股份有限公司|有限公司|集团)$", "", re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", (value or "").lower()))


def _company_matches_job(company_row, job_company_name: str | None) -> bool:
    job_name = _normalized_company_name(job_company_name)
    if not job_name:
        return False
    names = [company_row["name"], *json.loads(company_row["aliases_json"])]
    return any(
        candidate and (job_name in candidate or candidate in job_name)
        for name in names
        if (candidate := _normalized_company_name(name))
    )


def _is_official_career_url(source_url: str | None, career_url: str | None) -> bool:
    if not source_url or not career_url:
        return False
    try:
        source_host = urllib.parse.urlparse(source_url).hostname or ""
        career_host = urllib.parse.urlparse(career_url).hostname or ""
    except ValueError:
        return False
    source_host, career_host = source_host.lower(), career_host.lower()
    accepted_hosts = {career_host, *_CAREER_HOST_ALIASES.get(career_host, set())}
    return any(source_host == host or source_host.endswith(f".{host}") for host in accepted_hosts)


def _stored_official_job_counts(company_rows) -> dict[str, int]:
    """Count every locally stored first-party job, not only the first API page."""
    counts = {row["id"]: 0 for row in company_rows}
    jobs = list_jobs(limit=100_000)
    for job in jobs:
        for company in company_rows:
            if _company_matches_job(company, job.company_name_raw) and _is_official_career_url(job.source_url, company["career_url"]):
                counts[company["id"]] += 1
                break
    return counts


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value.strip() for value in values if value and value.strip()))


def _search_roles(target: JobSearchTargetResponse) -> list[str]:
    if target.search_mode == "strict":
        return _dedupe(target.roles)
    if target.search_mode == "explore":
        return _dedupe([*target.roles, *target.role_aliases, *target.suggested_keywords])
    return _dedupe([*target.roles, *target.role_aliases])


def _search_keywords(target: JobSearchTargetResponse) -> list[str]:
    base = [*target.locked_keywords, *target.include_keywords]
    if target.search_mode == "explore":
        base.extend(target.suggested_keywords)
    return _dedupe(base)


def _collection_keywords(target: JobSearchTargetResponse) -> list[str]:
    """Use a broad job-family query for acquisition; relevance comes later."""
    direction = " ".join([*target.roles, *target.role_aliases, *_search_keywords(target)]).lower()
    technical_markers = (
        "开发", "研发", "后端", "前端", "全栈", "算法", "测试", "数据", "java", "python",
        "go", "react", "agent", "大模型", "软件", "工程师",
    )
    if any(marker in direction for marker in technical_markers):
        return ["开发", "研发", "工程师", "技术"]
    return _search_roles(target)


def _looks_like_official_career(url: str, title: str) -> bool:
    haystack = f"{url} {title}".lower()
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if any(token in host for token in (
        "zhipin.com", "liepin.com", "zhaopin.com", "51job.com", "jobui.com", "lagou.com",
        "linkedin.com", "indeed.com", "glassdoor.com",
    )):
        return False
    return any(token in haystack for token in ("career", "careers", "jobs", "join", "招聘", "职位", "岗位"))


def _career_url_score(url: str, title: str, company: str) -> float:
    haystack = f"{url} {title}".lower()
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    score = 0.0
    if any(token in haystack for token in ("career", "careers", "jobs", "join", "招聘")):
        score += 5
    if company and company.lower().replace(" ", "") in haystack.replace(" ", ""):
        score += 4
    if any(token in host for token in ("zhipin.com", "liepin.com", "zhaopin.com", "51job.com", "jobui.com")):
        score -= 8
    if any(token in title.lower() for token in ("官网", "official", "招聘")):
        score += 2
    return score


def _career_access_hint(url: str, title: str) -> str:
    haystack = f"{url} {title}".lower()
    if any(token in haystack for token in ("登录", "登陆", "login", "sign in")):
        return "login_required"
    return "public"


def _salary_text(minimum: int | None, maximum: int | None) -> str | None:
    if minimum is not None and maximum is not None:
        return f"{minimum}-{maximum}k"
    if minimum is not None:
        return f">={minimum}k"
    if maximum is not None:
        return f"<={maximum}k"
    return None
