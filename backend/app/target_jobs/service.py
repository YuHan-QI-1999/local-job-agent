from __future__ import annotations

import json
import re
import uuid
from collections import Counter

from app.browser.service import create_browser_task
from app.db.session import get_connection
from app.evidence.service import utc_now
from app.evidence.service import import_text_evidence
from app.jobs.service import get_job
from app.matching.service import analyze_match, get_match_report
from app.preparation.service import create_preparation_report, get_preparation_report
from app.interview.service import compute_target_relevance, link_report_to_target, list_interview_reports
from app.resumes.service import get_resume, list_resumes
from app.schemas.browser import BrowserTaskCreateRequest
from app.schemas.evidence import TextImportRequest
from app.schemas.target_jobs import (
    InterviewDebriefCreateRequest, InterviewDebriefResponse, InterviewSearchRunResponse,
    PracticeItemCreateRequest, PracticeItemResponse, PracticeItemUpdateRequest,
    TargetJobResponse, TargetJobWorkspaceResponse,
)


VALID_TARGET_STATUSES = {
    "considering", "preparing", "ready", "applied", "interviewing",
    "offer", "rejected", "archived",
}


def create_target_job(job_post_id: str, resume_id: str | None, status: str, priority: int, notes: str | None) -> TargetJobResponse:
    get_job(job_post_id)
    if resume_id:
        get_resume(resume_id)
    _validate_status(status)
    now = utc_now()
    target_id = f"target_{uuid.uuid4().hex[:16]}"
    conn = get_connection()
    try:
        existing = conn.execute("SELECT id FROM target_jobs WHERE job_post_id=?", (job_post_id,)).fetchone()
        if existing:
            conn.execute("UPDATE job_posts SET review_status='shortlisted' WHERE id=?", (job_post_id,))
            conn.commit()
            return get_target_job(existing["id"])
        conn.execute(
            """INSERT INTO target_jobs
            (id, job_post_id, resume_id, status, priority, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (target_id, job_post_id, resume_id, status, priority, notes, now, now),
        )
        conn.execute("UPDATE job_posts SET review_status='shortlisted' WHERE id=?", (job_post_id,))
        conn.commit()
    finally:
        conn.close()
    attach_existing_interviews(target_id)
    return get_target_job(target_id)


def create_target_campaign(job_post_id: str, resume_id: str | None = None,
                           collect_interviews: bool = True) -> TargetJobWorkspaceResponse:
    job = get_job(job_post_id)
    selected_resume_id = resume_id or _select_best_resume(job.model_dump())
    target = create_target_job(job_post_id, selected_resume_id, "considering", 1, "由岗位推荐自动建立")
    attach_existing_interviews(target.id)
    if selected_resume_id:
        analyze_target_job(target.id)
        prepare_target_job(target.id, "strict")
    if collect_interviews:
        try:
            create_interview_search(target.id)
        except ValueError:
            # A partially parsed job can still become a campaign. The workspace
            # will explain that company/title details are required for collection.
            pass
    generate_practice_plan(target.id)
    return get_workspace(target.id)


def update_target_job(target_id: str, *, resume_id: str | None = None, status: str | None = None,
                      priority: int | None = None, notes: str | None = None,
                      supplied_fields: set[str] | None = None) -> TargetJobResponse:
    get_target_job(target_id)
    supplied_fields = supplied_fields or set()
    updates: list[str] = []
    values: list[object] = []
    if "resume_id" in supplied_fields:
        if resume_id:
            get_resume(resume_id)
        updates.append("resume_id=?")
        values.append(resume_id)
    if status is not None:
        _validate_status(status)
        updates.append("status=?")
        values.append(status)
    if priority is not None:
        updates.append("priority=?")
        values.append(priority)
    if "notes" in supplied_fields:
        updates.append("notes=?")
        values.append(notes)
    if updates:
        updates.append("updated_at=?")
        values.extend([utc_now(), target_id])
        conn = get_connection()
        try:
            conn.execute(f"UPDATE target_jobs SET {', '.join(updates)} WHERE id=?", tuple(values))
            conn.commit()
        finally:
            conn.close()
    return get_target_job(target_id)


def list_target_jobs(limit: int = 100) -> list[TargetJobResponse]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id FROM target_jobs ORDER BY priority DESC, updated_at DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        conn.close()
    return [get_target_job(row["id"]) for row in rows]


def get_target_job(target_id: str) -> TargetJobResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM target_jobs WHERE id=?", (target_id,)).fetchone()
        if row is None:
            raise KeyError(target_id)
        job = get_job(row["job_post_id"])
        resume = get_resume(row["resume_id"]) if row["resume_id"] else None
        match_row = conn.execute(
            "SELECT total_score FROM match_reports WHERE job_post_id=? AND (? IS NULL OR resume_id=?) ORDER BY created_at DESC LIMIT 1",
            (row["job_post_id"], row["resume_id"], row["resume_id"]),
        ).fetchone()
        interview_count = conn.execute(
            "SELECT COUNT(*) FROM target_job_evidence WHERE target_job_id=?", (target_id,)
        ).fetchone()[0]
        prep_count = conn.execute(
            "SELECT COUNT(*) FROM preparation_reports WHERE job_post_id=?", (row["job_post_id"],)
        ).fetchone()[0]
        application = conn.execute(
            "SELECT status FROM applications WHERE job_post_id=? ORDER BY updated_at DESC LIMIT 1", (row["job_post_id"],)
        ).fetchone()
    finally:
        conn.close()
    return TargetJobResponse(
        id=row["id"], job_post_id=row["job_post_id"], resume_id=row["resume_id"], status=row["status"],
        priority=row["priority"], notes=row["notes"], created_at=row["created_at"], updated_at=row["updated_at"],
        job=job.model_dump(), resume=resume.model_dump() if resume else None,
        match_score=match_row["total_score"] if match_row else None,
        interview_count=interview_count, preparation_count=prep_count,
        application_status=application["status"] if application else None,
    )


def analyze_target_job(target_id: str):
    target = get_target_job(target_id)
    if not target.resume_id:
        raise ValueError("请先为目标岗位选择一份简历")
    result = analyze_match(target.resume_id, target.job_post_id)
    _touch_target(target_id, "preparing")
    return result


def prepare_target_job(target_id: str, interview_scope: str = "strict"):
    target = get_target_job(target_id)
    if not target.resume_id:
        raise ValueError("请先为目标岗位选择一份简历")
    result = create_preparation_report(target.resume_id, target.job_post_id, interview_scope)
    _touch_target(target_id, "preparing")
    return result


def create_interview_search(target_id: str) -> InterviewSearchRunResponse:
    target = get_target_job(target_id)
    conn = get_connection()
    try:
        active = conn.execute(
            """SELECT id FROM interview_search_runs WHERE target_job_id=?
               AND status IN ('ready', 'running') ORDER BY created_at DESC LIMIT 1""",
            (target_id,),
        ).fetchone()
    finally:
        conn.close()
    if active:
        return get_interview_search_run(active["id"])
    job = target.job
    company = (job.get("company_name_raw") or "").strip()
    role = (job.get("title") or "").strip()
    if not company or not role:
        raise ValueError("岗位缺少公司或职位名称，无法生成面经搜索词")
    queries = build_interview_queries(company, role)
    now = utc_now()
    run_id = f"irun_{uuid.uuid4().hex[:16]}"
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO interview_search_runs (id, target_job_id, status, created_at) VALUES (?, ?, 'ready', ?)",
            (run_id, target_id, now),
        )
        query_rows: list[tuple[str, str]] = []
        for query in queries:
            query_id = f"iquery_{uuid.uuid4().hex[:16]}"
            conn.execute(
                """INSERT INTO interview_search_queries
                (id, run_id, source, query, page_limit, status, created_at)
                VALUES (?, ?, 'nowcoder', ?, 3, 'pending', ?)""",
                (query_id, run_id, query, now),
            )
            query_rows.append((query_id, query))
        conn.commit()
    finally:
        conn.close()

    task_ids: list[str] = []
    for query_id, query in query_rows:
        task = create_browser_task(BrowserTaskCreateRequest(
            platform="nowcoder", mode="condition_form",
            query={
                "keyword": query, "artifact_kind": "interview_experience",
                "target_job_id": target_id, "interview_search_run_id": run_id,
                "interview_search_query_id": query_id,
            },
            max_pages=3, max_jobs=30,
        ))
        task_ids.append(task.id)
        conn = get_connection()
        try:
            conn.execute(
                "UPDATE interview_search_queries SET browser_task_id=?, status='ready' WHERE id=?",
                (task.id, query_id),
            )
            conn.commit()
        finally:
            conn.close()
    _touch_target(target_id, "preparing")
    return get_interview_search_run(run_id)


def attach_existing_interviews(target_id: str) -> int:
    target = get_target_job(target_id)
    job = target.job
    attached = 0
    for report in list_interview_reports(limit=500):
        tier, score, _ = compute_target_relevance(
            job.get("company_name_raw"), job.get("title") or "", job.get("skills") or [], report
        )
        if tier in {"exact", "close_role", "company", "role"} and score >= 0.42:
            link_report_to_target(report.id, target_id)
            attached += 1
    return attached


def get_interview_search_run(run_id: str) -> InterviewSearchRunResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM interview_search_runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        queries = conn.execute(
            "SELECT * FROM interview_search_queries WHERE run_id=? ORDER BY created_at", (run_id,)
        ).fetchall()
    finally:
        conn.close()
    return InterviewSearchRunResponse(
        id=row["id"], target_job_id=row["target_job_id"], status=row["status"],
        found_count=row["found_count"], imported_count=row["imported_count"], error_count=row["error_count"],
        queries=[dict(item) for item in queries],
        browser_task_ids=[item["browser_task_id"] for item in queries if item["browser_task_id"]],
        created_at=row["created_at"],
    )


def list_practice_items(target_id: str) -> list[PracticeItemResponse]:
    get_target_job(target_id)
    conn = get_connection()
    try:
        rows = conn.execute(
            """SELECT * FROM target_practice_items WHERE target_job_id=?
               ORDER BY CASE status WHEN 'practicing' THEN 0 WHEN 'todo' THEN 1 ELSE 2 END,
                        created_at""",
            (target_id,),
        ).fetchall()
    finally:
        conn.close()
    return [_row_to_practice(item) for item in rows]


def create_practice_item(target_id: str, payload: PracticeItemCreateRequest) -> PracticeItemResponse:
    get_target_job(target_id)
    return _insert_practice_item(target_id, "user", payload.prompt, payload.answer_outline, None)


def update_practice_item(target_id: str, item_id: str, payload: PracticeItemUpdateRequest) -> PracticeItemResponse:
    get_target_job(target_id)
    updates: list[str] = []
    values: list[object] = []
    for field in ("user_answer", "status"):
        value = getattr(payload, field)
        if field in payload.model_fields_set:
            updates.append(f"{field}=?")
            values.append(value)
    if updates:
        updates.append("updated_at=?")
        values.extend([utc_now(), item_id, target_id])
        conn = get_connection()
        try:
            cursor = conn.execute(
                f"UPDATE target_practice_items SET {', '.join(updates)} WHERE id=? AND target_job_id=?",
                tuple(values),
            )
            if not cursor.rowcount:
                raise KeyError(item_id)
            conn.commit()
        finally:
            conn.close()
    return get_practice_item(target_id, item_id)


def get_practice_item(target_id: str, item_id: str) -> PracticeItemResponse:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM target_practice_items WHERE id=? AND target_job_id=?", (item_id, target_id)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise KeyError(item_id)
    return _row_to_practice(row)


def generate_practice_plan(target_id: str) -> list[PracticeItemResponse]:
    target = get_target_job(target_id)
    conn = get_connection()
    try:
        question_rows = conn.execute(
            """SELECT iq.raw_question, iq.id FROM interview_questions iq
               JOIN target_job_evidence tje ON tje.interview_report_id=iq.interview_report_id
               WHERE tje.target_job_id=? ORDER BY tje.relevance_score DESC, iq.created_at LIMIT 8""",
            (target_id,),
        ).fetchall()
        match_row = conn.execute(
            "SELECT id FROM match_reports WHERE job_post_id=? ORDER BY created_at DESC LIMIT 1",
            (target.job_post_id,),
        ).fetchone()
        prep_row = conn.execute(
            "SELECT id FROM preparation_reports WHERE job_post_id=? ORDER BY generated_at DESC LIMIT 1",
            (target.job_post_id,),
        ).fetchone()
    finally:
        conn.close()
    candidates: list[tuple[str, str, str | None]] = [
        ("interview_question", row["raw_question"], row["id"]) for row in question_rows
    ]
    if match_row:
        report = get_match_report(match_row["id"])
        for risk in [*report.hard_gaps, *report.interview_risks][:5]:
            candidates.append(("match_risk", f"面试官追问时，如何如实解释：{risk}", report.id))
    if prep_row:
        report = get_preparation_report(prep_row["id"])
        for topic in report.focus_topics[:5]:
            candidates.append(("focus_topic", f"请结合自己的项目讲清楚：{topic}", report.id))
    seen: set[str] = set()
    for source_type, prompt, source_ref in candidates:
        normalized = " ".join(prompt.split()).lower()
        if normalized in seen:
            continue
        seen.add(normalized)
        _insert_practice_item(
            target_id, source_type, prompt, _answer_outline(source_type, target), source_ref,
        )
        if len(seen) >= 12:
            break
    return list_practice_items(target_id)


def list_debriefs(target_id: str) -> list[InterviewDebriefResponse]:
    get_target_job(target_id)
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM interview_debriefs WHERE target_job_id=? ORDER BY created_at DESC", (target_id,)
        ).fetchall()
    finally:
        conn.close()
    return [_row_to_debrief(row) for row in rows]


def create_debrief(target_id: str, payload: InterviewDebriefCreateRequest) -> InterviewDebriefResponse:
    target = get_target_job(target_id)
    now = utc_now()
    lines = [
        f"岗位：{target.job.get('company_name_raw') or ''} {target.job.get('title') or ''}",
        f"面试阶段：{payload.stage}", f"结果：{payload.outcome}",
        f"实际问题：{'；'.join(payload.questions) or '未记录'}",
        f"表现较好：{'；'.join(payload.went_well) or '未记录'}",
        f"需要补齐：{'；'.join(payload.gaps) or '未记录'}",
        f"补充笔记：{payload.notes or '无'}", f"下一步：{payload.next_action or '待定'}",
    ]
    evidence = import_text_evidence(TextImportRequest(
        title=f"面试复盘：{target.job.get('company_name_raw') or ''} {payload.stage}",
        text="\n".join(lines), source_type="manual_text", item_type="interview_debrief",
        metadata={"target_job_id": target_id, "private": True},
    ))
    debrief_id = f"debrief_{uuid.uuid4().hex[:16]}"
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO interview_debriefs
            (id, target_job_id, evidence_item_id, stage, happened_at, outcome, difficulty,
             questions_json, went_well_json, gaps_json, notes, next_action, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (debrief_id, target_id, evidence.id, payload.stage, payload.happened_at, payload.outcome,
             payload.difficulty, json.dumps(payload.questions, ensure_ascii=False),
             json.dumps(payload.went_well, ensure_ascii=False), json.dumps(payload.gaps, ensure_ascii=False),
             payload.notes, payload.next_action, now, now),
        )
        conn.commit()
    finally:
        conn.close()
    for question in payload.questions:
        if question.strip():
            _insert_practice_item(target_id, "debrief", question.strip(), _answer_outline("debrief", target), debrief_id)
    _touch_target(target_id, "interviewing")
    return next(item for item in list_debriefs(target_id) if item.id == debrief_id)


def _insert_practice_item(target_id: str, source_type: str, prompt: str, answer_outline: str,
                          source_ref: str | None) -> PracticeItemResponse:
    now = utc_now()
    item_id = f"practice_{uuid.uuid4().hex[:16]}"
    conn = get_connection()
    try:
        conn.execute(
            """INSERT OR IGNORE INTO target_practice_items
            (id, target_job_id, source_type, prompt, answer_outline, source_ref, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (item_id, target_id, source_type, prompt.strip(), answer_outline, source_ref, now, now),
        )
        row = conn.execute(
            "SELECT * FROM target_practice_items WHERE target_job_id=? AND source_type=? AND prompt=?",
            (target_id, source_type, prompt.strip()),
        ).fetchone()
        conn.commit()
    finally:
        conn.close()
    return _row_to_practice(row)


def _answer_outline(source_type: str, target: TargetJobResponse) -> str:
    facts = []
    if target.resume:
        facts = [fact["value"] for fact in target.resume.get("facts", []) if fact.get("status") == "confirmed"][:3]
    material = f" 可用的已确认素材：{'、'.join(facts)}。" if facts else " 只使用简历中可核对的事实，不确定处明确说明。"
    if source_type == "match_risk":
        return "承认真实边界 → 说明已有的相邻经验 → 给出具体补齐计划。" + material
    if source_type == "focus_topic":
        return "先讲核心原理 → 再讲真实应用 → 补充取舍与常见风险。" + material
    return "先给结论 → 用一段真实项目经历展开 → 最后说明取舍或复盘。" + material


def _row_to_practice(row) -> PracticeItemResponse:
    return PracticeItemResponse(**dict(row))


def _row_to_debrief(row) -> InterviewDebriefResponse:
    return InterviewDebriefResponse(
        id=row["id"], target_job_id=row["target_job_id"], evidence_item_id=row["evidence_item_id"],
        stage=row["stage"], happened_at=row["happened_at"], outcome=row["outcome"],
        difficulty=row["difficulty"], questions=json.loads(row["questions_json"] or "[]"),
        went_well=json.loads(row["went_well_json"] or "[]"), gaps=json.loads(row["gaps_json"] or "[]"),
        notes=row["notes"], next_action=row["next_action"], created_at=row["created_at"], updated_at=row["updated_at"],
    )


def get_workspace(target_id: str) -> TargetJobWorkspaceResponse:
    target = get_target_job(target_id)
    conn = get_connection()
    try:
        match_row = conn.execute(
            "SELECT id FROM match_reports WHERE job_post_id=? ORDER BY created_at DESC LIMIT 1", (target.job_post_id,)
        ).fetchone()
        prep_row = conn.execute(
            "SELECT id FROM preparation_reports WHERE job_post_id=? ORDER BY generated_at DESC LIMIT 1", (target.job_post_id,)
        ).fetchone()
        application = conn.execute(
            "SELECT * FROM applications WHERE job_post_id=? ORDER BY updated_at DESC LIMIT 1", (target.job_post_id,)
        ).fetchone()
        evidence_rows = conn.execute(
            """SELECT tje.*, ei.title, ra.source_url, ei.published_at, ir.company, ir.role,
                      ir.stages_json, ir.topics_json, ir.confidence_score
               FROM target_job_evidence tje
               JOIN evidence_items ei ON ei.id=tje.evidence_item_id
               JOIN raw_artifacts ra ON ra.id=ei.artifact_id
               LEFT JOIN interview_reports ir ON ir.id=tje.interview_report_id
               WHERE tje.target_job_id=? ORDER BY tje.relevance_score DESC, tje.created_at DESC""",
            (target_id,),
        ).fetchall()
        question_rows = conn.execute(
            """SELECT iq.normalized_question, iq.raw_question, iq.topic, iq.stage,
                      COUNT(DISTINCT iq.interview_report_id) AS sample_count
               FROM interview_questions iq
               JOIN target_job_evidence tje ON tje.interview_report_id=iq.interview_report_id
               WHERE tje.target_job_id=?
               GROUP BY iq.normalized_question ORDER BY sample_count DESC, iq.normalized_question LIMIT 30""",
            (target_id,),
        ).fetchall()
        run_row = conn.execute(
            "SELECT id FROM interview_search_runs WHERE target_job_id=? ORDER BY created_at DESC LIMIT 1", (target_id,)
        ).fetchone()
        practice_rows = conn.execute(
            "SELECT status, COUNT(*) AS count FROM target_practice_items WHERE target_job_id=? GROUP BY status",
            (target_id,),
        ).fetchall()
        latest_debrief = conn.execute(
            "SELECT created_at FROM interview_debriefs WHERE target_job_id=? ORDER BY created_at DESC LIMIT 1",
            (target_id,),
        ).fetchone()
    finally:
        conn.close()

    latest_match = get_match_report(match_row["id"]).model_dump() if match_row else None
    latest_prep = get_preparation_report(prep_row["id"]).model_dump() if prep_row else None
    stages: Counter[str] = Counter()
    topics: Counter[str] = Counter()
    sources: Counter[str] = Counter()
    items = []
    for item in evidence_rows:
        stages.update(json.loads(item["stages_json"] or "[]"))
        topics.update(json.loads(item["topics_json"] or "[]"))
        source = _source_name(item["source_url"])
        sources[source] += 1
        items.append({
            "evidence_item_id": item["evidence_item_id"], "report_id": item["interview_report_id"],
            "title": item["title"], "source_url": item["source_url"], "published_at": item["published_at"],
            "company": item["company"], "role": item["role"], "relevance_tier": item["relevance_tier"],
            "relevance_score": item["relevance_score"], "match_reasons": json.loads(item["match_reasons_json"]),
            "confidence_score": item["confidence_score"],
        })
    intelligence = {
        "evidence_count": len(items), "sources": dict(sources), "stages": stages.most_common(),
        "topics": topics.most_common(12), "questions": [dict(item) for item in question_rows],
        "items": items, "latest_search_run": get_interview_search_run(run_row["id"]).model_dump() if run_row else None,
        "coverage": _build_interview_coverage(items, stages, topics, question_rows),
    }
    practice_counts = {row["status"]: row["count"] for row in practice_rows}
    practice_total = sum(practice_counts.values())
    practice_summary = {
        "total": practice_total, "todo": practice_counts.get("todo", 0),
        "practicing": practice_counts.get("practicing", 0), "ready": practice_counts.get("ready", 0),
        "latest_debrief_at": latest_debrief["created_at"] if latest_debrief else None,
    }
    if not target.resume_id:
        next_action = {"kind": "select_resume", "title": "选择用于这个岗位的简历", "view": "match"}
    elif latest_match is None:
        next_action = {"kind": "analyze", "title": "生成岗位匹配分析", "view": "match"}
    elif not items and intelligence.get("latest_search_run") and intelligence["latest_search_run"].get("status") not in {"completed", "partial_failed", "failed"}:
        next_action = {"kind": "continue_interview_search", "title": "完成已创建的面经搜集任务", "view": "interview"}
    elif not items and not intelligence.get("latest_search_run"):
        next_action = {"kind": "collect_interviews", "title": "搜集这个岗位的面经", "view": "interview"}
    elif latest_prep is None:
        next_action = {"kind": "prepare", "title": "生成岗位准备计划", "view": "preparation"}
    elif not practice_total:
        next_action = {"kind": "practice", "title": "生成这个岗位的第一组练习题", "view": "practice"}
    elif practice_counts.get("ready", 0) < practice_total:
        next_action = {"kind": "practice", "title": "继续练习尚未掌握的问题", "view": "practice"}
    else:
        next_action = {"kind": "continue", "title": "复核材料并准备投递", "view": "progress"}
    readiness = _build_readiness(target, latest_match, intelligence, latest_prep, application, practice_summary)
    brief = _build_campaign_brief(target, latest_match, intelligence, latest_prep)
    return TargetJobWorkspaceResponse(
        target_job=target, latest_match=latest_match, interview_intelligence=intelligence,
        latest_preparation=latest_prep, application=dict(application) if application else None,
        next_action=next_action, readiness=readiness, brief=brief, practice_summary=practice_summary,
    )


def build_interview_queries(company: str, role: str) -> list[str]:
    role_without_company = re.sub(rf"^{re.escape(company)}[\s·｜|—-]*", "", role).strip()
    simplified_role = re.sub(r"[（(].*?[)）]", "", role_without_company).strip()
    role_alias = re.sub(r"(高级|资深|初级|工程师|专家|顾问)$", "", simplified_role).strip()
    candidates = [
        f"{company} {simplified_role} 面经",
        f"{company} {simplified_role} 笔试",
        f"{company} {role_alias} 一面 二面",
        f"{company} {role_alias} 面试经验",
    ]
    return list(dict.fromkeys(" ".join(item.split()) for item in candidates if item.strip()))


def _build_interview_coverage(items: list[dict], stages: Counter[str], topics: Counter[str], question_rows) -> dict:
    tier_counts = Counter(item["relevance_tier"] for item in items)
    gaps: list[str] = []
    if not tier_counts.get("exact"):
        gaps.append("缺少同公司同岗位样本")
    if not stages:
        gaps.append("缺少明确的一面、二面或 HR 面流程")
    if not question_rows:
        gaps.append("尚未抽取到可以直接练习的问题")
    if items and all(not item.get("published_at") for item in items):
        gaps.append("现有资料没有发布时间，时效性需要人工确认")
    if not items:
        gaps.append("尚未找到可用于判断的面经证据")
    score = min(100, tier_counts.get("exact", 0) * 30 + tier_counts.get("close_role", 0) * 15 + len(stages) * 8 + min(len(question_rows), 10) * 3)
    level = "较充分" if score >= 70 else "可参考" if score >= 35 else "信息不足"
    return {
        "score": score, "level": level, "tier_counts": dict(tier_counts), "gaps": gaps,
        "stage_count": len(stages), "topic_count": len(topics), "question_count": len(question_rows),
    }


def _build_readiness(target, match: dict | None, intelligence: dict, preparation: dict | None, application,
                     practice_summary: dict) -> dict:
    checks = [
        {"id": "source", "label": "岗位原文可核对", "done": bool(target.job.get("source_url"))},
        {"id": "resume", "label": "已选择真实简历", "done": bool(target.resume_id)},
        {"id": "match", "label": "已完成初步匹配", "done": bool(match)},
        {"id": "interview", "label": "已有同公司或同岗位面经", "done": bool(intelligence.get("evidence_count"))},
        {"id": "preparation", "label": "已生成岗位准备清单", "done": bool(preparation)},
        {"id": "practice", "label": "已建立岗位练习题", "done": bool(practice_summary.get("total"))},
    ]
    completed = sum(1 for item in checks if item["done"])
    gaps = [item["label"] for item in checks if not item["done"]]
    if completed == len(checks):
        level = "可以进入投递前复核"
    elif completed >= 3:
        level = "准备进行中"
    else:
        level = "关键信息不足"
    if match and match.get("hard_gaps"):
        gaps.insert(0, "需要人工判断硬性条件缺口")
    return {
        "level": level, "completed_steps": completed, "total_steps": len(checks),
        "checks": checks, "gaps": gaps[:5], "application_started": bool(application),
    }


def _build_campaign_brief(target, match: dict | None, intelligence: dict, preparation: dict | None) -> dict:
    score = float(match.get("total_score", 0)) if match else 0
    fit_level = "初步匹配较高" if score >= 75 else "初步匹配一般" if score >= 45 else "需要谨慎判断"
    return {
        "headline": f"{target.job.get('company_name_raw') or '目标公司'} · {target.job.get('title') or '目标岗位'}",
        "fit_level": fit_level if match else "等待匹配分析",
        "strengths": (match.get("matched_evidence") or [])[:3] if match else [],
        "risks": [
            *(match.get("hard_gaps") or [])[:2], *(match.get("interview_risks") or [])[:2]
        ] if match else [],
        "focus_topics": (preparation.get("focus_topics") or [])[:5] if preparation else [],
        "sample_questions": [item.get("raw_question") for item in intelligence.get("questions", [])[:5]],
        "source_count": intelligence.get("evidence_count", 0),
    }


def _validate_status(status: str) -> None:
    if status not in VALID_TARGET_STATUSES:
        raise ValueError(f"invalid target job status: {status}")


def _touch_target(target_id: str, status: str | None = None) -> None:
    conn = get_connection()
    try:
        if status:
            conn.execute("UPDATE target_jobs SET status=?, updated_at=? WHERE id=?", (status, utc_now(), target_id))
        else:
            conn.execute("UPDATE target_jobs SET updated_at=? WHERE id=?", (utc_now(), target_id))
        conn.commit()
    finally:
        conn.close()


def _source_name(url: str | None) -> str:
    if not url:
        return "本地导入"
    if "nowcoder.com" in url:
        return "牛客"
    if "zhihu.com" in url:
        return "知乎"
    if "xiaohongshu.com" in url:
        return "小红书"
    if "maimai.cn" in url:
        return "脉脉"
    return "其他网页"


def _select_best_resume(job: dict) -> str | None:
    resumes = list_resumes(limit=100)
    if not resumes:
        return None
    job_skills = {str(skill).strip().lower() for skill in job.get("skills", []) if str(skill).strip()}
    title = str(job.get("title") or "").lower()

    def score(resume) -> tuple[int, str]:
        profile_skills = {str(skill).strip().lower() for skill in resume.profile.get("skills", []) if str(skill).strip()}
        direction = (resume.target_direction or "").lower()
        return (len(job_skills.intersection(profile_skills)) * 3 + (2 if direction and direction in title else 0), resume.updated_at)

    return max(resumes, key=score).id
