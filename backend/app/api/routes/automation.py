from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, HTTPException

from app.automation.service import get_policy, list_policies, run_policy, upsert_policy
from app.schemas.automation import AutomationPolicyResponse, AutomationPolicyUpsert, AutomationRunResponse


router = APIRouter(prefix="/automation", tags=["automation"])


@router.get("/policies", response_model=list[AutomationPolicyResponse])
def policies() -> list[AutomationPolicyResponse]:
    return list_policies()


@router.put("/policies/{target_id}", response_model=AutomationPolicyResponse)
def save_policy(target_id: str, payload: AutomationPolicyUpsert) -> AutomationPolicyResponse:
    try:
        return upsert_policy(target_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Search direction not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/policies/{policy_id}/run", response_model=AutomationRunResponse)
def trigger_policy(policy_id: str, background_tasks: BackgroundTasks) -> AutomationRunResponse:
    try:
        policy = get_policy(policy_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Automation policy not found") from exc
    background_tasks.add_task(run_policy, policy_id)
    return AutomationRunResponse(policy=policy, status="queued")
