from __future__ import annotations

import json
import uuid

from app.db.session import get_connection
from app.evidence.service import get_evidence_item, utc_now
from app.interview.parser import parse_interview_text
from app.schemas.interview import InterviewReportResponse
from app.storage.hash import short_hash


def create_interview_report_from_evidence(evidence_id: str) -> InterviewReportResponse:
    evidence = get_evidence_item(evidence_id)
    parsed = parse_interview_text(evidence.body_text, title=evidence.title)
    now = utc_now()
    report_id = f"interview_{short_hash(evidence_id + now)}"
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO interview_reports
            (id, evidence_item_id, company, role, stages_json, topics_json, questions_json,
             confidence_score, generated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report_id,
                evidence_id,
                parsed.company,
                parsed.role,
                json.dumps(parsed.stages, ensure_ascii=False),
                json.dumps(parsed.topics, ensure_ascii=False),
                json.dumps(parsed.questions, ensure_ascii=False),
                parsed.confidence_score,
                now,
            ),
        )
        for question in parsed.question_records:
            conn.execute(
                """INSERT OR IGNORE INTO interview_questions
                (id, interview_report_id, evidence_item_id, stage, raw_question,
                 normalized_question, topic, question_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    f"iquestion_{uuid.uuid4().hex[:16]}", report_id, evidence_id,
                    question.get("stage"), question["raw_question"], question["normalized_question"],
                    question.get("topic"), question.get("question_type") or "knowledge", now,
                ),
            )
        conn.commit()
    finally:
        conn.close()
    return get_interview_report(report_id)


def link_report_to_target(report_id: str, target_job_id: str) -> None:
    report = get_interview_report(report_id)
    conn = get_connection()
    try:
        target = conn.execute(
            """SELECT tj.id, jp.company_name_raw, jp.title, jp.skills_json
               FROM target_jobs tj JOIN job_posts jp ON jp.id=tj.job_post_id WHERE tj.id=?""",
            (target_job_id,),
        ).fetchone()
        if target is None:
            raise KeyError(target_job_id)
        tier, score, reasons = compute_target_relevance(
            target["company_name_raw"], target["title"], json.loads(target["skills_json"]), report
        )
        conn.execute(
            """INSERT INTO target_job_evidence
            (target_job_id, evidence_item_id, interview_report_id, relevance_tier,
             relevance_score, match_reasons_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(target_job_id, evidence_item_id) DO UPDATE SET
              interview_report_id=excluded.interview_report_id,
              relevance_tier=excluded.relevance_tier,
              relevance_score=excluded.relevance_score,
              match_reasons_json=excluded.match_reasons_json""",
            (target_job_id, report.evidence_item_id, report.id, tier, score,
             json.dumps(reasons, ensure_ascii=False), utc_now()),
        )
        conn.commit()
    finally:
        conn.close()


def compute_target_relevance(company: str | None, title: str, skills: list[str], report: InterviewReportResponse):
    company_key = _normalize(company)
    report_company = _normalize(report.company)
    title_key = _normalize(title)
    role_key = _normalize(report.role)
    company_match = bool(company_key and report_company and (company_key in report_company or report_company in company_key))
    role_match = bool(role_key and (role_key in title_key or title_key in role_key))
    topic_overlap = len({_normalize(item) for item in skills} & {_normalize(item) for item in report.topics})
    reasons: list[str] = []
    if company_match:
        reasons.append("公司一致")
    if role_match:
        reasons.append("岗位名称相符")
    if topic_overlap:
        reasons.append(f"{topic_overlap} 个技能或考点重合")
    if company_match and role_match:
        return "exact", min(1.0, 0.82 + topic_overlap * 0.03), reasons
    if company_match and (role_key or topic_overlap):
        return "close_role", min(0.84, 0.62 + topic_overlap * 0.04), reasons
    if company_match:
        return "company", 0.5, reasons
    if role_match or topic_overlap >= 2:
        return "role", min(0.7, 0.42 + topic_overlap * 0.05), reasons
    return "general", 0.25, reasons or ["通用岗位参考"]


def _normalize(value: str | None) -> str:
    return "".join((value or "").lower().split())


def list_interview_reports(limit: int = 100) -> list[InterviewReportResponse]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM interview_reports ORDER BY generated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [row_to_report(row) for row in rows]
    finally:
        conn.close()


def get_interview_report(report_id: str) -> InterviewReportResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM interview_reports WHERE id = ?", (report_id,)).fetchone()
        if row is None:
            raise KeyError(report_id)
        return row_to_report(row)
    finally:
        conn.close()


def row_to_report(row) -> InterviewReportResponse:
    return InterviewReportResponse(
        id=row["id"],
        evidence_item_id=row["evidence_item_id"],
        company=row["company"],
        role=row["role"],
        stages=json.loads(row["stages_json"]),
        topics=json.loads(row["topics_json"]),
        questions=json.loads(row["questions_json"]),
        confidence_score=row["confidence_score"],
        generated_at=row["generated_at"],
    )
