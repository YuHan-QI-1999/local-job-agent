from __future__ import annotations

import json
from app.db.session import get_connection
from app.evidence.service import import_text_evidence, utc_now
from app.jobs.service import get_job
from app.resumes.service import get_resume
from app.schemas.evidence import TextImportRequest
from app.schemas.matching import MatchReportResponse
from app.storage.hash import short_hash


def analyze_match(resume_id: str, job_post_id: str) -> MatchReportResponse:
    resume = get_resume(resume_id)
    job = get_job(job_post_id)
    resume_text = resume.raw_text
    confirmed_skills = {fact.value for fact in resume.facts if fact.fact_type == "skill" and fact.status == "confirmed"}
    denied_skills = {fact.value for fact in resume.facts if fact.fact_type == "skill" and fact.status == "denied"}
    resume_skills = (set(resume.profile.get("skills", [])) | confirmed_skills) - denied_skills
    job_skills = set(job.skills)
    matched_skills = sorted(resume_skills & job_skills)
    missing_skills = sorted(job_skills - resume_skills)

    hard_gaps: list[str] = []
    if job.education and job.education not in resume_text:
        hard_gaps.append(f"岗位提到学历要求「{job.education}」，简历中没有明确对应证据。")
    if job.experience and "应届" not in job.experience and job.experience not in resume_text:
        hard_gaps.append(f"岗位提到经验要求「{job.experience}」，简历中没有明确对应证据。")

    skill_gaps = []
    for skill in missing_skills:
        if skill in denied_skills:
            skill_gaps.append(f"User denied having skill '{skill}', but the job requires it. Do not add this skill to the resume without new user confirmation.")
        else:
            skill_gaps.append(f"岗位要求或文本中出现「{skill}」，简历未明确体现。")
    evidence_gaps = []
    for skill in matched_skills:
        if resume_text.lower().count(skill.lower()) <= 1:
            evidence_gaps.append(f"简历提到「{skill}」，但缺少项目场景、结果或量化证据。")

    interview_risks = []
    for keyword in ["Redis", "Kafka", "MySQL", "Linux", "Docker", "Kubernetes", "RAG", "LLM"]:
        if keyword in job.skills and keyword not in resume_skills:
            interview_risks.append(f"岗位涉及「{keyword}」，面试中可能追问基础原理和项目使用场景。")

    skill_score = 1.0 if not job_skills else len(matched_skills) / len(job_skills)
    hard_score = max(0.0, 1.0 - len(hard_gaps) * 0.25)
    evidence_score = max(0.0, 1.0 - len(evidence_gaps) * 0.08)
    total_score = round((skill_score * 0.55 + hard_score * 0.25 + evidence_score * 0.20) * 100, 1)

    recommendations = []
    if missing_skills:
        recommendations.append("优先确认缺失技能是否真实具备；如果具备，补充到对应项目经历中，而不是只放在技能列表。")
    if denied_skills & job_skills:
        recommendations.append("Denied facts are hard guardrails: do not fabricate or reintroduce denied skills in resume optimization.")
    if evidence_gaps:
        recommendations.append("把已具备技能补充为「场景 + 行动 + 结果」形式，避免只有关键词。")
    if hard_gaps:
        recommendations.append("硬性条件缺口需要用户确认，系统不应自动改写或编造。")
    if not recommendations:
        recommendations.append("当前简历和岗位文本的关键词覆盖较好，下一步建议补充面经证据进行面试风险分析。")

    now = utc_now()
    report_id = f"match_{short_hash(resume_id + job_post_id + now)}"
    category_scores = {
        "skills": round(skill_score, 3),
        "hard_requirements": round(hard_score, 3),
        "evidence_strength": round(evidence_score, 3),
    }
    matched_evidence = [f"简历和岗位均出现「{skill}」。" for skill in matched_skills]

    report_text = render_match_report_text(
        report_id=report_id,
        resume_id=resume_id,
        job_post_id=job_post_id,
        total_score=total_score,
        category_scores=category_scores,
        hard_gaps=hard_gaps,
        skill_gaps=skill_gaps,
        evidence_gaps=evidence_gaps,
        interview_risks=interview_risks,
        matched_evidence=matched_evidence,
        recommendations=recommendations,
    )
    report_evidence = import_text_evidence(
        TextImportRequest(
            title=f"Match report: {resume.name} -> {job.title}",
            text=report_text,
            source_type="ai_inference",
            item_type="match_report",
        )
    )

    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO match_reports
            (id, resume_id, job_post_id, evidence_item_id, total_score, category_scores_json, hard_gaps_json,
             skill_gaps_json, evidence_gaps_json, interview_risks_json, matched_evidence_json,
             recommendations_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report_id,
                resume_id,
                job_post_id,
                report_evidence.id,
                total_score,
                json.dumps(category_scores, ensure_ascii=False),
                json.dumps(hard_gaps, ensure_ascii=False),
                json.dumps(skill_gaps, ensure_ascii=False),
                json.dumps(evidence_gaps, ensure_ascii=False),
                json.dumps(interview_risks, ensure_ascii=False),
                json.dumps(matched_evidence, ensure_ascii=False),
                json.dumps(recommendations, ensure_ascii=False),
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return get_match_report(report_id)


def get_match_report(report_id: str) -> MatchReportResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM match_reports WHERE id = ?", (report_id,)).fetchone()
        if row is None:
            raise KeyError(report_id)
        return MatchReportResponse(
            id=row["id"],
            resume_id=row["resume_id"],
            job_post_id=row["job_post_id"],
            evidence_item_id=row["evidence_item_id"] if "evidence_item_id" in row.keys() else None,
            total_score=row["total_score"],
            category_scores=json.loads(row["category_scores_json"]),
            hard_gaps=json.loads(row["hard_gaps_json"]),
            skill_gaps=json.loads(row["skill_gaps_json"]),
            evidence_gaps=json.loads(row["evidence_gaps_json"]),
            interview_risks=json.loads(row["interview_risks_json"]),
            matched_evidence=json.loads(row["matched_evidence_json"]),
            recommendations=json.loads(row["recommendations_json"]),
            created_at=row["created_at"],
        )
    finally:
        conn.close()


def render_match_report_text(
    *,
    report_id: str,
    resume_id: str,
    job_post_id: str,
    total_score: float,
    category_scores: dict,
    hard_gaps: list[str],
    skill_gaps: list[str],
    evidence_gaps: list[str],
    interview_risks: list[str],
    matched_evidence: list[str],
    recommendations: list[str],
) -> str:
    sections = [
        "Match report",
        f"report_id: {report_id}",
        f"resume_id: {resume_id}",
        f"job_post_id: {job_post_id}",
        f"total_score: {total_score}",
        f"category_scores: {json.dumps(category_scores, ensure_ascii=False, sort_keys=True)}",
        render_list("hard_gaps", hard_gaps),
        render_list("skill_gaps", skill_gaps),
        render_list("evidence_gaps", evidence_gaps),
        render_list("interview_risks", interview_risks),
        render_list("matched_evidence", matched_evidence),
        render_list("recommendations", recommendations),
    ]
    return "\n".join(section for section in sections if section)


def render_list(label: str, values: list[str]) -> str:
    if not values:
        return f"{label}: none"
    return label + ":\n" + "\n".join(f"- {value}" for value in values)
