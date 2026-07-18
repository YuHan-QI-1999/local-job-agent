from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, HTTPException

from app.schemas.tasks import (
    CompanyCareerTaskRequest,
    JobBoardSearchTaskRequest,
    SearchTaskListResponse,
    SearchTaskResponse,
    TaskRecoveryResponse,
    UrlBatchTaskRequest,
)
from app.tasks.service import (
    create_article_url_batch_task,
    create_company_career_task,
    create_interview_source_batch_task,
    create_job_board_search_task,
    create_job_board_batch_task,
    create_url_batch_task,
    find_recoverable_tasks,
    get_task,
    list_tasks,
    recover_task_ids,
    rerun_task,
    run_article_url_batch_task,
    run_company_career_task,
    run_interview_source_batch_task,
    run_job_board_search_task,
    run_job_board_batch_task,
    run_url_batch_task,
)

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post("/url-batch", response_model=SearchTaskResponse)
def create_url_batch(payload: UrlBatchTaskRequest, background_tasks: BackgroundTasks) -> SearchTaskResponse:
    task = create_url_batch_task(payload, auto_run=False)
    background_tasks.add_task(run_url_batch_task, task.id)
    return task


@router.post("/job-board-batch", response_model=SearchTaskResponse)
def create_job_board_batch(payload: UrlBatchTaskRequest, background_tasks: BackgroundTasks) -> SearchTaskResponse:
    task = create_job_board_batch_task(payload, auto_run=False)
    background_tasks.add_task(run_job_board_batch_task, task.id)
    return task


@router.post("/job-board-search", response_model=SearchTaskResponse)
def create_job_board_search(payload: JobBoardSearchTaskRequest, background_tasks: BackgroundTasks) -> SearchTaskResponse:
    task = create_job_board_search_task(payload, auto_run=False)
    background_tasks.add_task(run_job_board_search_task, task.id)
    return task


@router.post("/interview-source-batch", response_model=SearchTaskResponse)
def create_interview_source_batch(payload: UrlBatchTaskRequest, background_tasks: BackgroundTasks) -> SearchTaskResponse:
    task = create_interview_source_batch_task(payload, auto_run=False)
    background_tasks.add_task(run_interview_source_batch_task, task.id)
    return task


@router.post("/article-batch", response_model=SearchTaskResponse)
def create_article_batch(payload: UrlBatchTaskRequest, background_tasks: BackgroundTasks) -> SearchTaskResponse:
    task = create_article_url_batch_task(payload, auto_run=False)
    background_tasks.add_task(run_article_url_batch_task, task.id)
    return task


@router.post("/company-career", response_model=SearchTaskResponse)
def create_company_career(payload: CompanyCareerTaskRequest, background_tasks: BackgroundTasks) -> SearchTaskResponse:
    task = create_company_career_task(payload, auto_run=False)
    background_tasks.add_task(run_company_career_task, task.id)
    return task


@router.get("", response_model=SearchTaskListResponse)
def list_search_tasks() -> SearchTaskListResponse:
    return SearchTaskListResponse(items=list_tasks())


@router.post("/recover-unfinished", response_model=TaskRecoveryResponse)
def recover_unfinished_search_tasks(background_tasks: BackgroundTasks, limit: int = 20) -> TaskRecoveryResponse:
    items = find_recoverable_tasks(limit=limit)
    background_tasks.add_task(recover_task_ids, [item.task_id for item in items])
    return TaskRecoveryResponse(scheduled_count=len(items), items=items)


@router.get("/{task_id}", response_model=SearchTaskResponse)
def get_search_task(task_id: str) -> SearchTaskResponse:
    try:
        return get_task(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Search task not found") from exc


@router.post("/{task_id}/rerun", response_model=SearchTaskResponse)
def rerun_search_task(task_id: str, background_tasks: BackgroundTasks) -> SearchTaskResponse:
    try:
        task = get_task(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Search task not found") from exc
    background_tasks.add_task(rerun_task, task.id)
    return task
