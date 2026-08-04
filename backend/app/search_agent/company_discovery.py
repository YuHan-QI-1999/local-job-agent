from __future__ import annotations

import json
import re

from app.llm.client import ModelConnection, ModelConnectionError, chat_completion
from app.llm.providers import get_provider_preset
from app.llm.secrets import get_api_key
from app.resumes.service import get_resume
from app.settings.model_settings import ensure_default_model_settings


COMPANY_POOLS = {
    "互联网大厂": [
        "字节跳动", "腾讯", "阿里巴巴", "蚂蚁集团", "百度", "美团", "京东", "拼多多",
        "快手", "网易", "滴滴", "小米", "华为",
    ],
    "互联网中厂": [
        "哔哩哔哩", "小红书", "知乎", "得物App", "携程集团", "同程旅行", "唯品会",
        "Soul", "Keep", "货拉拉", "转转", "汽车之家", "虎牙", "斗鱼", "贝壳找房",
    ],
    "人工智能": [
        "商汤科技", "科大讯飞", "智谱AI", "MiniMax", "月之暗面", "百川智能", "第四范式",
    ],
    "金融科技": ["蚂蚁集团", "京东科技", "度小满", "陆金所", "众安保险"],
    "游戏": ["腾讯", "网易", "米哈游", "莉莉丝游戏", "叠纸游戏", "完美世界"],
}

# Known official entries are a deterministic fallback. They are intentionally
# usable without a local meta-search service; job collection is a separate step.
OFFICIAL_CAREER_URLS = {
    "字节跳动": "https://jobs.bytedance.com/experienced/",
    "腾讯": "https://careers.tencent.com/zh-cn/",
    "阿里巴巴": "https://talent.alibaba.com/",
    "美团": "https://zhaopin.meituan.com/",
    "百度": "https://talent.baidu.com/jobs/social",
    "小红书": "https://job.xiaohongshu.com/",
    "快手": "https://zhaopin.kuaishou.cn/",
    "京东": "https://jobs.jd.com/",
    "拼多多": "https://careers.pinduoduo.com/",
    "网易": "https://hr.163.com/",
    "蚂蚁集团": "https://talent.antgroup.com/",
    "哔哩哔哩": "https://jobs.bilibili.com/",
    "米哈游": "https://jobs.mihoyo.com/",
    "携程": "https://careers.ctrip.com/",
    "携程集团": "https://careers.ctrip.com/",
    "滴滴": "https://talent.didiglobal.com/",
    "小米": "https://hr.xiaomi.com/job",
    "华为": "https://career.huawei.com/",
    "得物App": "https://campus.dewu.com/",
    "同程旅行": "https://mhr.ly.com/recruit/schoolPortal/",
    "唯品会": "https://app-tc.mokahr.com/m/social-recruitment/vipshophr/10038",
}


def propose_companies(target, resume_id: str | None, max_companies: int) -> tuple[list[dict], bool, str | None]:
    resume = get_resume(resume_id) if resume_id else None
    local = _local_candidates(target, max_companies)
    settings = ensure_default_model_settings()
    preset = get_provider_preset(settings["provider"])
    api_key = get_api_key(settings["provider"])
    reason: str | None = None
    enhanced: list[dict] = []
    if preset.region != "local" and (
        not settings["allow_remote_evidence"] or (resume is not None and not settings["allow_remote_resume"])
    ):
        reason = "remote_company_or_resume_permission_not_granted"
    elif preset.requires_api_key and not api_key:
        reason = "api_key_not_configured"
    else:
        try:
            enhanced = _request_ai_candidates(target, resume, max_companies, settings, api_key)
        except (ModelConnectionError, ValueError, json.JSONDecodeError):
            reason = "model_request_failed"
    merged: dict[str, dict] = {}
    for item in [*enhanced, *local]:
        name = str(item.get("name") or "").strip()
        key = _company_key(name)
        if not key:
            continue
        normalized = {
            "name": name[:80],
            "aliases": _dedupe(item.get("aliases", []))[:8],
            "fit_reason": str(item.get("fit_reason") or "符合当前公司方向，建议核对官网岗位。")[:300],
            "fit_score": max(0, min(100, float(item.get("fit_score") or 0))),
            "career_url": str(item.get("career_url") or OFFICIAL_CAREER_URLS.get(name) or "").strip() or None,
        }
        if key in merged and not normalized["career_url"]:
            normalized["career_url"] = merged[key].get("career_url")
        if key not in merged or normalized["fit_score"] > merged[key]["fit_score"]:
            merged[key] = normalized
        elif normalized["career_url"] and not merged[key].get("career_url"):
            merged[key]["career_url"] = normalized["career_url"]
    ranked = sorted(merged.values(), key=lambda item: item["fit_score"], reverse=True)
    return ranked[:max_companies], bool(enhanced), reason


def _request_ai_candidates(target, resume, max_companies: int, settings: dict, api_key: str | None) -> list[dict]:
    resume_context = ""
    if resume:
        resume_context = json.dumps({
            "target_direction": resume.target_direction,
            "skills": resume.profile.get("skills", []),
            "education": resume.profile.get("education", []),
            "experience_highlights": resume.profile.get("experience_highlights", []),
        }, ensure_ascii=False)
    target_context = json.dumps({
        "preference_text": target.preference_text,
        "company_preferences": target.company_preferences,
        "roles": target.roles,
        "cities": target.cities,
        "industries": target.industries,
        "company_sizes": target.company_sizes,
        "keywords": [*target.locked_keywords, *target.include_keywords],
        "excluded": target.exclude_keywords,
        "candidate_types": target.candidate_types,
    }, ensure_ascii=False)
    prompt = (
        f"为下面的求职目标推荐最多 {max_companies} 家真实存在、值得检索招聘官网的公司。"
        "公司选择要同时考虑目标公司类型、行业、城市、岗位方向和候选人技能。"
        "不要编造公司，不要输出招聘网址；网址会由独立公开搜索验证。"
        "输出严格 JSON 数组，每项包含 name、aliases（字符串数组）、fit_reason（中文短句）、"
        "fit_score（0-100）。分数表示该公司与用户目标的相关程度。\n"
        f"求职目标：{target_context}\n简历画像：{resume_context or '未提供'}"
    )
    reply = chat_completion(
        ModelConnection(provider=settings["provider"], base_url=settings["base_url"], model=settings["model"], api_key=api_key),
        [{"role": "system", "content": "只输出严格 JSON，不要 Markdown。"}, {"role": "user", "content": prompt}],
        max_tokens=2200,
    ).strip()
    if reply.startswith("```"):
        reply = reply.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    payload = json.loads(reply)
    if not isinstance(payload, list):
        raise ValueError("company suggestions must be a list")
    return [item for item in payload if isinstance(item, dict)]


def _local_candidates(target, max_companies: int) -> list[dict]:
    text = " ".join([
        target.preference_text or "", target.name, *target.company_preferences,
        *target.industries, *target.company_sizes,
    ])
    pools: list[tuple[str, list[str]]] = []
    if any(token in text for token in ("大厂", "头部", "大型互联网", "10000人以上")):
        pools.append(("互联网大厂", COMPANY_POOLS["互联网大厂"]))
    if any(token in text for token in ("中厂", "中型互联网", "中等规模", "100-499人", "500-999人", "1000-9999人")):
        pools.append(("互联网中厂", COMPANY_POOLS["互联网中厂"]))
    for label in ("人工智能", "金融科技", "游戏"):
        if label in text:
            pools.append((label, COMPANY_POOLS[label]))
    if "互联网" in text and not pools:
        pools.extend((("互联网大厂", COMPANY_POOLS["互联网大厂"]), ("互联网中厂", COMPANY_POOLS["互联网中厂"])))
    if not pools:
        pools.append(("综合科技公司", COMPANY_POOLS["互联网大厂"][:8]))
    result: list[dict] = []
    known_names = _dedupe(name for names in COMPANY_POOLS.values() for name in names)
    explicit_text = " ".join(target.company_preferences)
    for name in known_names:
        if name in explicit_text:
            result.append({
                "name": name,
                "aliases": [],
                "fit_reason": f"你在目标公司偏好中明确填写了{name}，优先核对其招聘官网和相关岗位。",
                "fit_score": 96,
            })
    for pool_index, (label, names) in enumerate(pools):
        for index, name in enumerate(names):
            result.append({
                "name": name,
                "aliases": [],
                "fit_reason": f"属于{label}候选池，可进一步核对是否有“{'、'.join(target.roles[:2])}”相关岗位。",
                "fit_score": max(55, 82 - pool_index * 4 - index * 0.8),
                "career_url": OFFICIAL_CAREER_URLS.get(name),
            })
    deduped: dict[str, dict] = {}
    for item in result:
        key = _company_key(item["name"])
        if key not in deduped or item["fit_score"] > deduped[key]["fit_score"]:
            deduped[key] = item
    return sorted(deduped.values(), key=lambda item: item["fit_score"], reverse=True)[:max_companies]


def _company_key(value: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", value.lower())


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
