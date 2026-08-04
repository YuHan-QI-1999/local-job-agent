from __future__ import annotations

import json
import re

from app.llm.client import ModelConnection, ModelConnectionError, chat_completion
from app.llm.providers import get_provider_preset
from app.llm.secrets import get_api_key
from app.schemas.search_agent import SearchIntentRequest, SearchIntentResponse
from app.settings.model_settings import ensure_default_model_settings


CITY_NAMES = (
    "北京", "上海", "广州", "深圳", "杭州", "南京", "苏州", "成都", "重庆", "武汉",
    "西安", "天津", "长沙", "合肥", "郑州", "青岛", "厦门", "大连", "宁波", "无锡",
)
EXPERIENCE_OPTIONS = ("在校生", "应届生", "经验不限", "1年以内", "1-3年", "3-5年", "5-10年", "10年以上")
COMPANY_SIZE_OPTIONS = ("0-20人", "20-99人", "100-499人", "500-999人", "1000-9999人", "10000人以上")


def analyze_search_intent(payload: SearchIntentRequest) -> SearchIntentResponse:
    baseline = _local_intent(payload.text)
    settings = ensure_default_model_settings()
    preset = get_provider_preset(settings["provider"])
    api_key = get_api_key(settings["provider"])
    reason: str | None = None
    ai_enhanced = False
    enhanced: dict = {}

    if preset.region != "local" and not settings["allow_remote_evidence"]:
        reason = "remote_preference_permission_not_granted"
    elif preset.requires_api_key and not api_key:
        reason = "api_key_not_configured"
    else:
        try:
            enhanced = _request_ai_intent(payload.text, settings, api_key)
            ai_enhanced = True
        except (ModelConnectionError, ValueError, json.JSONDecodeError):
            reason = "model_request_failed"

    def merged_list(field: str, limit: int = 12) -> list[str]:
        return _dedupe([*baseline.get(field, []), *enhanced.get(field, [])])[:limit]

    experiences = [value for value in merged_list("experiences", 8) if value in EXPERIENCE_OPTIONS]
    if not experiences:
        legacy_experience = _allowed_value(enhanced.get("experience") or baseline.get("experience"), EXPERIENCE_OPTIONS)
        experiences = [legacy_experience] if legacy_experience else []
    candidate_types = [value for value in merged_list("candidate_types", 3) if value in ("社招", "校招", "实习")]
    if not candidate_types:
        legacy_candidate_type = _allowed_value(enhanced.get("candidate_type") or baseline.get("candidate_type"), ("社招", "校招", "实习"))
        candidate_types = [legacy_candidate_type] if legacy_candidate_type else []
    job_type = _allowed_value(enhanced.get("job_type") or baseline.get("job_type"), ("全职", "兼职", "实习"))
    company_sizes = [value for value in merged_list("company_sizes", 6) if value in COMPANY_SIZE_OPTIONS]
    summary = str(enhanced.get("summary") or baseline["summary"]).strip()[:400]
    return SearchIntentResponse(
        summary=summary, roles=merged_list("roles", 8), cities=merged_list("cities", 8),
        company_sizes=company_sizes, experience=experiences[0] if experiences else None, experiences=experiences,
        candidate_type=candidate_types[0] if candidate_types else None, candidate_types=candidate_types,
        job_type=job_type, industries=merged_list("industries", 8),
        include_keywords=merged_list("include_keywords", 16),
        exclude_keywords=merged_list("exclude_keywords", 16), ai_enhanced=ai_enhanced,
        analysis_reason=reason,
    )


def _request_ai_intent(text: str, settings: dict, api_key: str | None) -> dict:
    prompt = (
        "把用户的自然语言求职要求整理为可编辑筛选条件。不得添加用户没有表达或无法合理推出的限制。"
        "输出严格 JSON：summary、roles、cities、company_sizes、experiences、candidate_types、job_type、"
        "industries、include_keywords、exclude_keywords。数组字段使用字符串数组。"
        f"experiences 只能是由 {list(EXPERIENCE_OPTIONS)} 组成的字符串数组；"
        "candidate_types 只能是由社招、校招、实习组成的字符串数组；job_type 只能是全职、兼职、实习或 null；"
        f"company_sizes 只能取自 {list(COMPANY_SIZE_OPTIONS)}。\n用户原话：{text}"
    )
    reply = chat_completion(
        ModelConnection(provider=settings["provider"], base_url=settings["base_url"], model=settings["model"], api_key=api_key),
        [{"role": "system", "content": "只输出严格 JSON，不要 Markdown。"}, {"role": "user", "content": prompt}],
        max_tokens=900,
    ).strip()
    if reply.startswith("```"):
        reply = reply.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    result = json.loads(reply)
    if not isinstance(result, dict):
        raise ValueError("search intent must be an object")
    return result


def _local_intent(text: str) -> dict:
    lowered = text.lower()
    cities = [city for city in CITY_NAMES if city in text]
    roles = [role for role in ("后端开发", "前端开发", "大模型应用开发", "算法工程师", "数据分析", "产品经理", "测试开发", "运维") if role in text]
    if "后端" in text and "后端开发" not in roles:
        roles.append("后端开发")
    if "前端" in text and "前端开发" not in roles:
        roles.append("前端开发")
    experiences = [value for value in EXPERIENCE_OPTIONS if value in text]
    if not experiences:
        match = re.search(r"(\d+)\s*[-至到]\s*(\d+)\s*年", text)
        if match:
            experiences = [_experience_bucket(int(match.group(1)), int(match.group(2)))]
        elif "不限经验" in text or "经验不限" in text:
            experiences = ["经验不限"]
    candidate_types: list[str] = []
    if any(word in text for word in ("校招", "应届", "毕业生")):
        candidate_types.append("校招")
    if "实习" in text:
        candidate_types.append("实习")
    if "社招" in text:
        candidate_types.append("社招")
    job_type = "兼职" if "兼职" in text else "实习" if "实习" in text else "全职" if "全职" in text else None
    company_sizes: list[str] = []
    if any(word in text for word in ("大厂", "大公司", "万人以上")):
        company_sizes = ["10000人以上"]
    elif any(word in text for word in ("中型公司", "中等规模")):
        company_sizes = ["100-499人", "500-999人"]
    elif any(word in text for word in ("创业公司", "小公司", "小团队")):
        company_sizes = ["0-20人", "20-99人"]
    else:
        company_sizes = [value for value in COMPANY_SIZE_OPTIONS if value in text]
    industries = [name for name in ("互联网", "人工智能", "金融科技", "电商", "游戏", "教育", "医疗", "制造业") if name in text]
    include_keywords = [token for token in ("Python", "Java", "Go", "React", "Vue", "RAG", "Agent", "LLM", "Redis", "MySQL", "Spring Boot") if token.lower() in lowered]
    exclude_keywords = []
    for match in re.finditer(r"(?:不要|排除|不考虑|拒绝)([^，。；\n]{1,24})", text):
        exclude_keywords.extend(re.split(r"[、和及/]", match.group(1)))
    parts = [f"地点：{'、'.join(cities)}" if cities else "地点未限定"]
    if experiences:
        parts.append(f"经验：{'、'.join(experiences)}")
    if candidate_types or job_type:
        parts.append(f"求职类型：{'、'.join(candidate_types) or job_type}")
    if company_sizes:
        parts.append(f"公司规模：{'、'.join(company_sizes)}")
    return {
        "summary": "；".join(parts) + "。请检查后再保存。", "roles": roles, "cities": cities,
        "company_sizes": company_sizes, "experience": experiences[0] if experiences else None,
        "experiences": experiences, "candidate_type": candidate_types[0] if candidate_types else None,
        "candidate_types": candidate_types,
        "job_type": job_type, "industries": industries, "include_keywords": include_keywords,
        "exclude_keywords": _dedupe(exclude_keywords),
    }


def _experience_bucket(start: int, end: int) -> str:
    if end <= 1:
        return "1年以内"
    if start <= 1 and end <= 3:
        return "1-3年"
    if start <= 3 and end <= 5:
        return "3-5年"
    if start <= 5 and end <= 10:
        return "5-10年"
    return "10年以上"


def _allowed_value(value, allowed: tuple[str, ...]) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text if text in allowed else None


def _dedupe(values) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        text = str(value).strip()
        key = text.lower()
        if text and key not in seen:
            seen.add(key)
            result.append(text)
    return result
