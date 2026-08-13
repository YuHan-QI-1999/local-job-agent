from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, HTTPException

from app.schemas.search_agent import (
    ActionInboxItem,
    CompanyDiscoveryRequest,
    CompanyDiscoveryResponse,
    CareerSiteRegistryItem,
    DailySearchRunCreateRequest,
    DailySearchRunResponse,
    DirectionSuggestionRequest,
    DirectionSuggestionResponse,
    JobSearchTargetResponse,
    JobSearchTargetUpsert,
    PlatformConnectorCapability,
    SearchPlanCreateRequest,
    SearchPlanResponse,
    SearchTermPreviewResponse,
    SearchIntentRequest,
    SearchIntentResponse,
    TargetCompanyResponse,
    TargetCompanyUpsert,
)
from app.search_agent.service import (
    PLATFORM_CAPABILITIES,
    create_plan,
    create_daily_search_run,
    discover_companies,
    execute_daily_search_run,
    execute_plan,
    get_plan,
    list_companies,
    list_career_sites,
    list_action_inbox,
    list_daily_search_runs,
    list_plans,
    list_targets,
    preview_search_terms,
    suggest_directions,
    upsert_company,
    upsert_target,
)
from app.search_agent.intent import analyze_search_intent


router = APIRouter(prefix="/search-agent", tags=["search-agent"])


@router.get("/targets", response_model=list[JobSearchTargetResponse])
def targets() -> list[JobSearchTargetResponse]:
    return list_targets()


@router.post("/targets", response_model=JobSearchTargetResponse)
def create_target(payload: JobSearchTargetUpsert) -> JobSearchTargetResponse:
    return upsert_target(payload)


@router.put("/targets/{target_id}", response_model=JobSearchTargetResponse)
def update_target(target_id: str, payload: JobSearchTargetUpsert) -> JobSearchTargetResponse:
    return upsert_target(payload, target_id)


@router.get("/targets/{target_id}/search-preview", response_model=SearchTermPreviewResponse)
def search_preview(target_id: str) -> SearchTermPreviewResponse:
    try:
        return preview_search_terms(target_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Search direction not found") from exc


@router.post("/direction-suggestions", response_model=DirectionSuggestionResponse)
def direction_suggestions(payload: DirectionSuggestionRequest) -> DirectionSuggestionResponse:
    try:
        return suggest_directions(payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Resume or target not found: {exc.args[0]}") from exc


@router.post("/intent-preview", response_model=SearchIntentResponse)
def intent_preview(payload: SearchIntentRequest) -> SearchIntentResponse:
    return analyze_search_intent(payload)


@router.get("/daily-runs", response_model=list[DailySearchRunResponse])
def daily_runs() -> list[DailySearchRunResponse]:
    return list_daily_search_runs()


@router.post("/daily-runs", response_model=DailySearchRunResponse)
def start_daily_run(payload: DailySearchRunCreateRequest, background_tasks: BackgroundTasks) -> DailySearchRunResponse:
    try:
        run = create_daily_search_run(payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Search direction not found") from exc
    background_tasks.add_task(execute_daily_search_run, run.id)
    return run


@router.get("/action-inbox", response_model=list[ActionInboxItem])
def action_inbox() -> list[ActionInboxItem]:
    return list_action_inbox()


@router.get("/companies", response_model=list[TargetCompanyResponse])
def companies(target_id: str | None = None) -> list[TargetCompanyResponse]:
    return list_companies(target_id)


@router.get("/career-sites", response_model=list[CareerSiteRegistryItem])
def career_sites(status: str | None = None) -> list[CareerSiteRegistryItem]:
    try:
        return list_career_sites(status)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/company-discovery", response_model=CompanyDiscoveryResponse)
def company_discovery(payload: CompanyDiscoveryRequest, background_tasks: BackgroundTasks) -> CompanyDiscoveryResponse:
    try:
        result = discover_companies(payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Resume or target not found: {exc.args[0]}") from exc
    if payload.execute_immediately and result.plan_id:
        background_tasks.add_task(execute_plan, result.plan_id)
    return result


@router.post("/companies", response_model=TargetCompanyResponse)
def create_company(payload: TargetCompanyUpsert) -> TargetCompanyResponse:
    return upsert_company(payload)


@router.put("/companies/{company_id}", response_model=TargetCompanyResponse)
def update_company(company_id: str, payload: TargetCompanyUpsert) -> TargetCompanyResponse:
    return upsert_company(payload, company_id)


@router.get("/platform-capabilities", response_model=list[PlatformConnectorCapability])
def platform_capabilities() -> list[PlatformConnectorCapability]:
    return PLATFORM_CAPABILITIES


@router.get("/plans", response_model=list[SearchPlanResponse])
def plans() -> list[SearchPlanResponse]:
    return list_plans()


@router.post("/plans", response_model=SearchPlanResponse)
def build_plan(payload: SearchPlanCreateRequest) -> SearchPlanResponse:
    try:
        return create_plan(payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Target or company not found: {exc.args[0]}") from exc


@router.get("/plans/{plan_id}", response_model=SearchPlanResponse)
def plan_detail(plan_id: str) -> SearchPlanResponse:
    try:
        return get_plan(plan_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Search plan not found") from exc


@router.post("/plans/{plan_id}/execute", response_model=SearchPlanResponse)
def run_plan(plan_id: str, background_tasks: BackgroundTasks) -> SearchPlanResponse:
    try:
        plan = get_plan(plan_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Search plan not found") from exc
    background_tasks.add_task(execute_plan, plan_id)
    return plan
