from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timezone

from app.db.session import get_connection
from app.jobs.service import list_jobs
from app.schemas.jobs import (
    JobRecommendationListResponse,
    JobRecommendationResponse,
    RecommendationDuplicateSignal,
    RecommendationFreshness,
)
from app.search_agent.service import get_target
from app.resumes.service import get_resume


def list_recommendations(target_id: str, review_status: str = "inbox", limit: int = 100, resume_id: str | None = None) -> JobRecommendationListResponse:
    target = get_target(target_id)
    resume = get_resume(resume_id) if resume_id else None
    resume_skills = [str(value).strip() for value in (resume.profile.get("skills", []) if resume else []) if str(value).strip()]
    jobs = list_jobs(limit=500)
    feedback = _feedback_profile(target_id)
    candidates = []
    direction_matched_count = 0
    exclusion_counts: defaultdict[str, int] = defaultdict(int)
    for job in jobs:
        if (review_status and job.review_status != review_status) or _is_low_quality_job(job):
            continue
        if not _has_direction_match(job, target):
            continue
        direction_matched_count += 1
        conflict = _hard_eligibility_conflict(job, target, feedback)
        if conflict:
            exclusion_counts[conflict] += 1
            continue
        candidates.append(job)
    duplicates = _duplicate_groups(jobs)
    items = [
        _score_job(job, target, feedback, duplicates.get(job.id, []), resume_skills)
        for job in candidates
    ]
    # A recommendation is an affirmative shortlist, not a diagnostics dump.
    # Conflicting jobs remain available under the complete local collection.
    conflict_count = sum(bool(item.conflicts) for item in items)
    if conflict_count:
        exclusion_counts["remaining_conflict"] += conflict_count
    items = [item for item in items if not item.conflicts]
    items.sort(key=lambda item: (item.rank_score, item.job.first_seen_at or ""), reverse=True)
    ranked = [item.model_copy(update={"priority_rank": index, "priority_label": _priority_label(item.rank_score)}) for index, item in enumerate(items[:limit], 1)]
    return JobRecommendationListResponse(
        items=ranked, learned_feedback_count=feedback["count"],
        direction_matched_count=direction_matched_count,
        exclusion_counts=dict(exclusion_counts),
    )


def _score_job(job, target, feedback: dict, related_ids: list[str], resume_skills: list[str] | None = None) -> JobRecommendationResponse:
    haystack = _normalize(f"{job.title} {job.description} {' '.join(job.skills)}")
    title = _normalize(job.title)
    score = 0.0
    reasons: list[str] = []
    conflicts: list[str] = []
    effects: list[str] = []

    core_matches = [value for value in target.roles if _role_matches(value, haystack)]
    alias_matches = [value for value in target.role_aliases if _role_matches(value, haystack)]
    locked_matches = [value for value in target.locked_keywords if _normalize(value) in haystack]
    suggested_matches = [value for value in target.suggested_keywords if _normalize(value) in haystack]
    preferred_matches = [value for value in target.include_keywords if _normalize(value) in haystack]
    excluded_matches = [value for value in target.exclude_keywords if _normalize(value) in haystack]
    resume_matches = [value for value in (resume_skills or []) if _normalize(value) and _normalize(value) in haystack]

    if core_matches:
        score += 5
        reasons.append(f"命中核心岗位词“{core_matches[0]}”")
    elif alias_matches:
        score += 3
        reasons.append(f"命中你接受的岗位别名“{alias_matches[0]}”")
    else:
        score -= 2
        conflicts.append("岗位名称和描述没有明显命中核心方向")
    if locked_matches:
        score += min(4, len(locked_matches) * 1.5)
        reasons.append(f"包含必须关键词：{'、'.join(locked_matches[:3])}")
    if target.search_mode == "explore" and suggested_matches:
        score += min(2, len(suggested_matches))
        reasons.append(f"命中探索关键词：{'、'.join(suggested_matches[:3])}")
    if preferred_matches:
        score += min(3, len(preferred_matches) * 0.75)
        reasons.append(f"命中优先条件：{'、'.join(preferred_matches[:3])}")
    if resume_matches:
        score += min(4, len(resume_matches) * 0.8)
        reasons.append(f"简历技能匹配：{'、'.join(resume_matches[:4])}")
    if excluded_matches:
        score -= 8
        conflicts.append(f"命中排除词：{'、'.join(excluded_matches[:3])}")

    if target.cities and job.city:
        if any(city in job.city or job.city in city for city in target.cities):
            score += 2
            reasons.append(f"工作地点符合“{job.city}”")
        else:
            score -= 5
            conflicts.append(f"地点“{job.city}”不在目标城市中")

    salary_range = _salary_range_k(job.salary_text)
    if salary_range and (target.salary_min_k is not None or target.salary_max_k is not None):
        wanted_min = target.salary_min_k if target.salary_min_k is not None else 0
        wanted_max = target.salary_max_k if target.salary_max_k is not None else float("inf")
        if salary_range[1] < wanted_min or salary_range[0] > wanted_max:
            score -= 4
            conflicts.append(f"薪资“{job.salary_text}”与目标范围不重合")
        else:
            score += 1
            reasons.append(f"薪资“{job.salary_text}”落在目标范围内")

    if target.education and job.education:
        candidate_level = _education_level(target.education)
        required_level = _education_level(job.education)
        if candidate_level is not None and required_level is not None:
            if candidate_level < required_level:
                score -= 5
                conflicts.append(f"岗位学历要求{job.education}，高于你设置的{target.education}")
            else:
                score += 1
                reasons.append(f"学历要求“{job.education}”符合设置")

    wanted_experience_ranges = [item for value in target.experiences for item in [_experience_range(value)] if item]
    if not wanted_experience_ranges and target.experience:
        legacy_range = _experience_range(target.experience)
        wanted_experience_ranges = [legacy_range] if legacy_range else []
    required_experience = _experience_range(job.experience)
    if wanted_experience_ranges and required_experience:
        matches_experience = any(
            wanted[1] >= required_experience[0] and wanted[0] <= required_experience[1]
            for wanted in wanted_experience_ranges
        )
        if not matches_experience:
            score -= 4
            conflicts.append(f"经验要求“{job.experience}”与设置的“{'、'.join(target.experiences)}”不重合")
        else:
            score += 1
            reasons.append(f"经验要求“{job.experience}”符合其中一个经验选项")

    company_key = _normalize(job.company_name_raw or "")
    if company_key and company_key in feedback["blocked_companies"]:
        score -= 7
        effects.append("你曾因“公司不考虑”忽略过该公司的岗位")
        conflicts.append("该公司与你之前的反馈冲突")
    if title and title in feedback["rejected_titles"]:
        score -= 4
        effects.append("你曾把同名岗位标记为“方向不符”")

    freshness = _freshness(job.posted_at or job.first_seen_at)
    if freshness.status == "new":
        score += 1.5
    elif freshness.status == "stale":
        score -= 2
        conflicts.append("岗位已收录较长时间，投递前需要确认是否仍有效")

    if effects or excluded_matches or (conflicts and score < 1):
        level = "conflict"
    elif score >= 7:
        level = "strong"
    elif score >= 3:
        level = "possible"
    else:
        level = "weak"
    duplicate = RecommendationDuplicateSignal(
        possible=bool(related_ids), related_job_ids=related_ids,
        reason="发现同公司、同城市的相似岗位记录" if related_ids else None,
    )
    return JobRecommendationResponse(
        job=job, direction_id=target.id, direction_name=target.name,
        relevance_level=level, reasons=reasons[:6], conflicts=conflicts[:6],
        feedback_effects=effects[:3], freshness=freshness, duplicate=duplicate,
        rank_score=score,
    )


def _has_direction_match(job, target) -> bool:
    haystack = _normalize(f"{job.title} {job.description} {' '.join(job.skills)}")
    roles = [*target.roles, *target.role_aliases]
    for role in roles:
        if _role_matches(role, haystack):
            return True
        tokens = [_normalize(token) for token in re.split(r"[\s/、·,，+-]+", role) if _normalize(token)]
        if len(tokens) >= 2 and sum(token in haystack for token in tokens) >= 2:
            return True
    skill_terms = [*target.locked_keywords, *target.include_keywords]
    return bool(skill_terms) and sum(_normalize(term) in haystack for term in skill_terms if _normalize(term)) >= min(2, len(skill_terms))


def _hard_eligibility_conflict(job, target, feedback: dict) -> str | None:
    """Reject known hard conflicts before relevance scoring.

    Unknown optional fields can still be ranked for normal social recruitment,
    but student-only directions require explicit campus/internship evidence.
    Collected jobs are not deleted; they simply stay out of recommendations.
    """
    haystack = _normalize(f"{job.title} {job.description} {' '.join(job.skills)}")
    if any(_normalize(value) in haystack for value in target.exclude_keywords if _normalize(value)):
        return "excluded_keyword"

    company_key = _normalize(job.company_name_raw or "")
    if company_key and company_key in feedback["blocked_companies"]:
        return "blocked_company"
    if _normalize(job.title) in feedback["rejected_titles"]:
        return "rejected_title"

    if target.cities:
        if not job.city:
            return "city_unknown"
        if not any(_city_matches(job.city, city) for city in target.cities):
            return "city_mismatch"

    wanted_candidate_types = _normalized_candidate_types([
        *target.candidate_types,
        *([target.candidate_type] if target.candidate_type else []),
        *([target.job_type] if target.job_type else []),
    ])
    actual_candidate_type = _infer_candidate_type(job)
    if wanted_candidate_types:
        student_only = wanted_candidate_types <= {"campus", "internship"}
        if student_only and actual_candidate_type not in wanted_candidate_types:
            return "candidate_type_unverified" if actual_candidate_type == "unknown" else "candidate_type_mismatch"
        if actual_candidate_type != "unknown" and actual_candidate_type not in wanted_candidate_types:
            return "candidate_type_mismatch"

    salary_range = _salary_range_k(job.salary_text)
    if salary_range and (target.salary_min_k is not None or target.salary_max_k is not None):
        wanted_min = target.salary_min_k if target.salary_min_k is not None else 0
        wanted_max = target.salary_max_k if target.salary_max_k is not None else float("inf")
        if salary_range[1] < wanted_min or salary_range[0] > wanted_max:
            return "salary_mismatch"

    if target.education and job.education:
        candidate_level = _education_level(target.education)
        required_level = _education_level(job.education)
        if candidate_level is not None and required_level is not None and candidate_level < required_level:
            return "education_mismatch"

    wanted_experience_ranges = [item for value in target.experiences for item in [_experience_range(value)] if item]
    if not wanted_experience_ranges and target.experience:
        legacy_range = _experience_range(target.experience)
        wanted_experience_ranges = [legacy_range] if legacy_range else []
    required_experience = _experience_range(job.experience)
    if wanted_experience_ranges and required_experience and not any(
        wanted[1] >= required_experience[0] and wanted[0] <= required_experience[1]
        for wanted in wanted_experience_ranges
    ):
        return "experience_mismatch"
    return None


def _city_matches(job_city: str, wanted_city: str) -> bool:
    actual = _normalize(job_city)
    wanted = _normalize(wanted_city)
    return bool(actual and wanted and (wanted in actual or actual in wanted))


def _normalized_candidate_types(values) -> set[str]:
    result: set[str] = set()
    for value in values or []:
        normalized = _normalize(str(value))
        if any(token in normalized for token in ("实习", "intern")):
            result.add("internship")
        elif any(token in normalized for token in ("校招", "应届", "校园", "graduate", "campus")):
            result.add("campus")
        elif any(token in normalized for token in ("社招", "社会招聘", "experienced", "全职")):
            result.add("social")
    return result


def _infer_candidate_type(job) -> str:
    text = _normalize(f"{job.title} {job.description} {job.source_url or ''}")
    if any(token in text for token in ("实习", "internship", "intern")):
        return "internship"
    if any(token in text for token in ("校园招聘", "校招", "应届生", "应届毕业生", "graduate", "campus")):
        return "campus"
    if any(token in text for token in ("社会招聘", "社招", "experienced", "offcampus")):
        return "social"
    required_experience = _experience_range(job.experience)
    if required_experience and required_experience[0] >= 1:
        return "social"
    return "unknown"


def _is_low_quality_job(job) -> bool:
    title = _normalize(job.title)
    generic = ("下载app", "不错过boss", "boss每一条消息", "职位详情", "请登录", "登录boss", "首页")
    if not title or any(value in title for value in generic):
        return True
    return len((job.description or "").strip()) < 40


def _priority_label(score: float) -> str:
    if score >= 8:
        return "优先看"
    if score >= 5:
        return "值得看"
    return "补充判断"


def _feedback_profile(target_id: str) -> dict:
    conn = get_connection()
    try:
        rows = conn.execute(
            """SELECT jf.reason, jp.title, jp.company_name_raw
               FROM job_feedback jf JOIN job_posts jp ON jp.id=jf.job_post_id
               WHERE jf.feedback_type='ignored' AND (jf.target_id=? OR jf.target_id IS NULL)
               ORDER BY jf.created_at DESC""",
            (target_id,),
        ).fetchall()
    finally:
        conn.close()
    blocked_companies = {
        _normalize(row["company_name_raw"] or "") for row in rows
        if row["reason"] == "公司不考虑" and row["company_name_raw"]
    }
    rejected_titles = {
        _normalize(row["title"] or "") for row in rows
        if row["reason"] == "方向不符" and row["title"]
    }
    return {"count": len(rows), "blocked_companies": blocked_companies, "rejected_titles": rejected_titles}


def _duplicate_groups(jobs: list) -> dict[str, list[str]]:
    groups: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for job in jobs:
        company = _normalize(job.company_name_raw or "")
        title = _normalize_title(job.title)
        city = _normalize(job.city or "")
        if company and title:
            groups[(company, title, city)].append(job.id)
    related: dict[str, list[str]] = {}
    for ids in groups.values():
        if len(ids) > 1:
            for job_id in ids:
                related[job_id] = [item for item in ids if item != job_id]
    return related


def _freshness(value: str | None) -> RecommendationFreshness:
    if not value:
        return RecommendationFreshness(status="unknown", label="发布时间未知")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        days = max(0, (datetime.now(timezone.utc) - parsed).days)
    except ValueError:
        return RecommendationFreshness(status="unknown", label="发布时间待确认")
    if days <= 3:
        return RecommendationFreshness(status="new", label="最近 3 天发现", days_old=days)
    if days <= 14:
        return RecommendationFreshness(status="recent", label="最近两周发现", days_old=days)
    if days <= 45:
        return RecommendationFreshness(status="aging", label=f"已收录 {days} 天", days_old=days)
    return RecommendationFreshness(status="stale", label=f"已收录 {days} 天，需确认有效性", days_old=days)


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", value.lower())


def _role_matches(role: str, normalized_haystack: str) -> bool:
    """Match common role wording variants without broad semantic guessing."""
    normalized_role = _normalize(role)
    if normalized_role and normalized_role in normalized_haystack:
        return True
    canonical_role = normalized_role.replace("服务端", "后端").replace("研发", "开发")
    canonical_haystack = normalized_haystack.replace("服务端", "后端").replace("研发", "开发")
    return bool(canonical_role and canonical_role in canonical_haystack)


def _normalize_title(value: str) -> str:
    normalized = re.sub(r"(高级|资深|初级|专家|工程师|顾问|校招|社招)", "", value, flags=re.IGNORECASE)
    return _normalize(normalized)


def _salary_range_k(value: str | None) -> tuple[float, float] | None:
    if not value:
        return None
    normalized = value.lower().replace(" ", "")
    match = re.search(r"(\d+(?:\.\d+)?)\s*[-~至]\s*(\d+(?:\.\d+)?)\s*k", normalized)
    if match:
        return float(match.group(1)), float(match.group(2))
    match = re.search(r"(\d{4,6})\s*[-~至]\s*(\d{4,6})", normalized)
    if match:
        return float(match.group(1)) / 1000, float(match.group(2)) / 1000
    return None


def _education_level(value: str) -> int | None:
    normalized = _normalize(value)
    if "不限" in normalized:
        return 0
    for label, level in (("博士", 4), ("硕士", 3), ("本科", 2), ("大专", 1), ("专科", 1)):
        if label in normalized:
            return level
    return None


def _experience_range(value: str | None) -> tuple[int, int] | None:
    if not value:
        return None
    normalized = value.replace(" ", "")
    if "不限" in normalized:
        return 0, 99
    if "在校" in normalized:
        return 0, 0
    if "应届" in normalized or "无经验" in normalized or "1年以内" in normalized:
        return 0, 1
    match = re.search(r"(\d+)\s*[-~至]\s*(\d+)\s*年", normalized)
    if match:
        return int(match.group(1)), int(match.group(2))
    match = re.search(r"(\d+)\s*年(?:以上|及以上|\+)", normalized)
    if match:
        return int(match.group(1)), 99
    match = re.search(r"(\d+)\s*年", normalized)
    if match:
        years = int(match.group(1))
        return years, years
    return None
