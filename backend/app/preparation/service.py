from __future__ import annotations

import json
from collections import Counter

from app.db.session import get_connection
from app.evidence.service import get_evidence_item, utc_now
from app.interview.service import list_interview_reports
from app.jobs.service import get_job
from app.llm.client import ModelConnection, ModelConnectionError, chat_completion
from app.llm.providers import get_provider_preset
from app.llm.secrets import get_api_key
from app.matching.service import analyze_match
from app.resumes.service import get_resume
from app.schemas.preparation import PreparationCitation, PreparationReportResponse
from app.settings.model_settings import ensure_default_model_settings
from app.storage.hash import short_hash


def create_preparation_report(resume_id: str, job_post_id: str, interview_scope: str = "strict") -> PreparationReportResponse:
    if interview_scope not in {"strict", "broad_role", "all"}:
        raise ValueError("interview_scope must be strict, broad_role, or all")
    job = get_job(job_post_id)
    match_report = analyze_match(resume_id, job_post_id)
    interview_reports = list_interview_reports(limit=100)
    company_scope = job.company_name_raw if interview_scope == "strict" else None
    title_scope = job.title if interview_scope in {"strict", "broad_role"} else None
    related_reports = rank_related_interview_reports(job.skills, interview_reports, company_scope, title_scope)

    topic_counter: Counter[str] = Counter()
    questions: list[str] = []
    citations: list[PreparationCitation] = []
    confidence_parts = [match_report.total_score / 100]

    for report in related_reports:
        topic_counter.update(report.topics)
        questions.extend(report.questions[:5])
        evidence = get_evidence_item(report.evidence_item_id)
        citations.append(
            PreparationCitation(
                evidence_item_id=evidence.id,
                report_id=report.id,
                title=evidence.title,
                source_url=evidence.source_url,
                credibility=evidence.credibility_effective,
            )
        )
        confidence_parts.append(report.confidence_score * evidence.credibility_effective)

    focus_topics = derive_focus_topics(job.skills, topic_counter)
    risk_items = derive_risks(match_report.skill_gaps, match_report.evidence_gaps, focus_topics, questions)
    action_items = derive_actions(focus_topics, match_report.recommendations, questions)
    focus_topics, risk_items, action_items, ai_scope = maybe_enhance_preparation(
        resume_id, job, match_report, focus_topics, risk_items, action_items, questions
    )
    confidence = round(sum(confidence_parts) / len(confidence_parts), 3) if confidence_parts else 0.5

    now = utc_now()
    report_id = f"prep_{short_hash(resume_id + job_post_id + now)}"
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO preparation_reports
            (id, resume_id, job_post_id, match_report_id, focus_topics_json, risk_items_json,
             action_items_json, citations_json, scope_json, confidence_score, generated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report_id,
                resume_id,
                job_post_id,
                match_report.id,
                json.dumps(focus_topics, ensure_ascii=False),
                json.dumps(risk_items, ensure_ascii=False),
                json.dumps(action_items, ensure_ascii=False),
                json.dumps([citation.model_dump() for citation in citations], ensure_ascii=False),
                json.dumps(
                    {
                        "interview_scope": interview_scope,
                        "company_scope": company_scope,
                        "role_scope": title_scope,
                        **ai_scope,
                    },
                    ensure_ascii=False,
                ),
                confidence,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_preparation_report(report_id)


def rank_related_interview_reports(job_skills: list[str], reports, company_name: str | None = None, job_title: str | None = None) -> list:
    skill_set = {skill.lower() for skill in job_skills}
    normalized_company = normalize_scope(company_name)
    normalized_title = normalize_scope(job_title)
    scored = []
    for report in reports:
        if not report_matches_scope(report.company, normalized_company):
            continue
        if not report_matches_role(report.role, normalized_title, skill_set):
            continue
        topic_set = {topic.lower() for topic in report.topics}
        overlap = len(skill_set & topic_set)
        broad_signal = len(topic_set & {"缓存", "数据库", "算法", "项目深挖", "系统设计", "并发"})
        company_boost = 3 if report.company and normalized_company else 0
        role_boost = 1.5 if report.role and normalized_title else 0
        score = overlap * 2 + broad_signal + company_boost + role_boost + report.confidence_score
        if score > 0:
            scored.append((score, report))
    return [report for _, report in sorted(scored, key=lambda item: item[0], reverse=True)[:8]]


def normalize_scope(value: str | None) -> str:
    if not value:
        return ""
    return "".join(value.lower().split())


def report_matches_scope(report_company: str | None, normalized_company: str) -> bool:
    if not report_company or not normalized_company:
        return True
    normalized_report_company = normalize_scope(report_company)
    return normalized_report_company in normalized_company or normalized_company in normalized_report_company


def report_matches_role(report_role: str | None, normalized_title: str, skill_set: set[str]) -> bool:
    if not report_role or not normalized_title:
        return True
    normalized_role = normalize_scope(report_role)
    return normalized_role in normalized_title or normalized_role in skill_set


def derive_focus_topics(job_skills: list[str], topic_counter: Counter[str]) -> list[str]:
    topics = [topic for topic, _ in topic_counter.most_common(8)]
    for skill in job_skills:
        if skill not in topics:
            topics.append(skill)
    return topics[:10]


def derive_risks(skill_gaps: list[str], evidence_gaps: list[str], focus_topics: list[str], questions: list[str]) -> list[str]:
    risks = []
    risks.extend(skill_gaps[:4])
    risks.extend(evidence_gaps[:4])
    if focus_topics and not questions:
        risks.append("当前已有考点信息，但缺少原始问题样本；准备时需要补充更多面经证据。")
    if questions:
        risks.append("已有面经问题样本，建议逐题准备可追溯到简历项目的回答。")
    return risks[:10]


def derive_actions(focus_topics: list[str], match_recommendations: list[str], questions: list[str]) -> list[str]:
    actions = []
    for topic in focus_topics[:6]:
        actions.append(f"准备「{topic}」：整理基础概念、项目使用场景、常见追问和失败案例。")
    if questions:
        actions.append("基于导入的原始问题做一轮模拟回答，优先覆盖出现频率高且与岗位技能相关的问题。")
    actions.extend(match_recommendations[:3])
    return actions[:12]


def maybe_enhance_preparation(resume_id, job, match_report, focus_topics, risk_items, action_items, questions):
    settings = ensure_default_model_settings()
    preset = get_provider_preset(settings["provider"])
    is_local = preset.region == "local"
    if not is_local and not (settings["allow_remote_resume"] and settings["allow_remote_evidence"]):
        return focus_topics, risk_items, action_items, {"ai_enhanced": False, "ai_reason": "data_permission_not_granted"}
    api_key = get_api_key(settings["provider"])
    if preset.requires_api_key and not api_key:
        return focus_topics, risk_items, action_items, {"ai_enhanced": False, "ai_reason": "api_key_not_configured"}

    resume = get_resume(resume_id)
    payload = {
        "job": {
            "title": job.title,
            "company": job.company_name_raw,
            "skills": job.skills,
            "duties": job.duties,
            "requirements": job.requirements,
        },
        "resume_text": resume.raw_text[:12000],
        "confirmed_resume_facts": [
            {"type": fact.fact_type, "value": fact.value}
            for fact in resume.facts if fact.status == "confirmed"
        ],
        "hard_gaps": match_report.hard_gaps,
        "skill_gaps": match_report.skill_gaps,
        "evidence_gaps": match_report.evidence_gaps,
        "known_interview_questions": questions[:12],
        "baseline_focus_topics": focus_topics,
    }
    prompt = (
        "你是求职准备助手。只依据下面 JSON 中的事实生成建议，不得补充候选人未确认的经历、技能或成绩。"
        "输出一个 JSON 对象，键为 focus_topics、risk_items、action_items；每个值都是简短中文字符串数组。"
        "focus_topics 最多 8 项，risk_items 最多 8 项，action_items 最多 10 项。\n"
        + json.dumps(payload, ensure_ascii=False)
    )
    try:
        reply = chat_completion(
            ModelConnection(
                provider=settings["provider"], base_url=settings["base_url"],
                model=settings["model"], api_key=api_key,
            ),
            [
                {"role": "system", "content": "输出严格 JSON。不要使用 Markdown 代码块。"},
                {"role": "user", "content": prompt},
            ],
            max_tokens=1200,
        )
        enhanced = parse_preparation_json(reply)
    except (ModelConnectionError, ValueError, json.JSONDecodeError):
        return focus_topics, risk_items, action_items, {"ai_enhanced": False, "ai_reason": "model_request_failed"}
    return (
        enhanced.get("focus_topics") or focus_topics,
        enhanced.get("risk_items") or risk_items,
        enhanced.get("action_items") or action_items,
        {"ai_enhanced": True, "ai_provider": settings["provider"], "ai_model": settings["model"]},
    )


def parse_preparation_json(value: str) -> dict[str, list[str]]:
    cleaned = value.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    payload = json.loads(cleaned)
    if not isinstance(payload, dict):
        raise ValueError("model response must be an object")
    result: dict[str, list[str]] = {}
    limits = {"focus_topics": 8, "risk_items": 8, "action_items": 10}
    for key, limit in limits.items():
        values = payload.get(key)
        if isinstance(values, list):
            result[key] = [str(item).strip() for item in values if str(item).strip()][:limit]
    return result


def list_preparation_reports(limit: int = 50) -> list[PreparationReportResponse]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM preparation_reports ORDER BY generated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [row_to_report(row) for row in rows]
    finally:
        conn.close()


def get_preparation_report(report_id: str) -> PreparationReportResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM preparation_reports WHERE id = ?", (report_id,)).fetchone()
        if row is None:
            raise KeyError(report_id)
        return row_to_report(row)
    finally:
        conn.close()


def row_to_report(row) -> PreparationReportResponse:
    return PreparationReportResponse(
        id=row["id"],
        resume_id=row["resume_id"],
        job_post_id=row["job_post_id"],
        match_report_id=row["match_report_id"],
        focus_topics=json.loads(row["focus_topics_json"]),
        risk_items=json.loads(row["risk_items_json"]),
        action_items=json.loads(row["action_items_json"]),
        citations=[PreparationCitation(**item) for item in json.loads(row["citations_json"])],
        scope=json.loads(row["scope_json"] or "{}"),
        confidence_score=row["confidence_score"],
        generated_at=row["generated_at"],
    )
