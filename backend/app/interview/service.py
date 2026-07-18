from __future__ import annotations

import json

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
        conn.commit()
    finally:
        conn.close()
    return get_interview_report(report_id)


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

