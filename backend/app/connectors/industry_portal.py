"""Search the public Feishu/Beisen UI, using only job data delivered to that page."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, TimeoutError as BrowserTimeout

from app.connectors.base import SearchResult
from app.search_agent.industries import AI_ROLES, AI_ALIASES, PORTAL_COMPANY
from app.jobs.fields import recruitment
from app.storage.hash import short_hash
from app.jobs.relevance import ai_role_evidence, contains_term


def browser_options():
    chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    return {"channel": "chrome"} if chrome.exists() else {}


def listing_row(url, item):
    host = urlsplit(url).hostname
    company = PORTAL_COMPANY[host]
    subject = ""
    if host.endswith(".zhiye.com"):
        # JobAdId is an internal integer. The public portal uses the UUID in Id.
        key, title = item.get("Id"), item.get("JobAdName")
        if not re.fullmatch(r"[a-fA-F0-9-]{36}", str(key)):
            return
        detail = f"https://{host}/campus/detail?jobAdId={key}"
        locations, kind = item.get("LocNames") or [], item.get("Category")
        body, requirements = item.get("Duty"), item.get("Require")
    else:
        key, title = item.get("id"), item.get("title")
        if not str(key).isdigit():
            return
        detail = f"{url.split('?')[0].rstrip('/')}/{key}/detail"
        locations = [city["name"] for city in item.get("city_list") or [] if city.get("name")]
        recruit = item.get("recruit_type") or {}
        kind = recruit.get("name")
        parent = (recruit.get("parent") or {}).get("name")
        subject = (item.get("job_subject") or {}).get("name") or ""
        if isinstance(subject, dict):
            subject = subject.get("zh_cn") or subject.get("i18n") or ""
        # Feishu groups both formal and internship listings under 校招.
        if "实习" in subject or "实习" in (kind or ""):
            kind = "实习"
        elif parent in ("校招", "校园招聘", "社招", "社会招聘"):
            kind = parent
        elif re.search(r"校招|校园招聘", subject) and kind in (None, "正式", "全职"):
            kind = "校招"
        body, requirements = item.get("description"), item.get("requirement")
    if not title:
        return
    if re.search(r"实习|\b(?:internship|intern)\b", title, re.I | re.ASCII):
        kind = "实习"
    text = "\n".join(line for line in [
        f"公司：{company}", title, f"职位 ID：{key}", "工作地点：" + "、".join(locations) if locations else "",
        f"招聘类型：{kind}" if kind else "", f"招聘项目：{subject}" if subject else "",
        f"岗位职责：{body}" if body else "",
        f"任职要求：{requirements}" if requirements else "",
    ] if line)
    return SearchResult(title=text, snippet=text, url=detail, source_type="company_career",
                        metadata={"company": company, "official_job_id": key, "title": title,
                                  "locations": locations, "recruit_type": kind})


def search_terms(roles, beisen):
    """Short native search terms avoid treating a full direction as a literal phrase."""
    if not roles:
        return []
    if set(roles) <= set(AI_ROLES + AI_ALIASES):
        terms = []
        if "AI Agent开发" in roles:
            terms += ["Agent", "智能体"]
        if "大模型应用开发" in roles:
            terms += ["大模型", "AI", "RAG", "LLM"]
        if "AI测试开发" in roles:
            terms += ["评测", "测试开发", "AI", "大模型"]
        if terms:
            priority = ["AI", "大模型", "Agent"] if beisen else ["Agent", "大模型", "AI"]
            return list(dict.fromkeys([t for t in priority if t in terms] + terms))
    return roles


def location_matches(row, cities):
    return not cities or any(
        city.strip().removesuffix("市") in place
        for city in cities if city.strip().removesuffix("市")
        for place in row.metadata["locations"]
    )


def campus_listing(row):
    # A campus URL alone is insufficient for mixed programmes.
    return recruitment(row.metadata["title"], row.title).channel == "campus"


async def portal_search(url, roles, cities, limit, max_pages, delay, candidate_types=None, known_listings=None):
    from app.connectors.company_career import dynamic_record_fit_score
    host = urlsplit(url).hostname
    beisen = host.endswith(".zhiye.com")
    endpoint = "/api/jobad/getjobadpagelist" if beisen else "/api/v1/search/job/posts"
    terms = search_terms(roles, beisen)
    wanted = " ".join(candidate_types or [])
    campus_only = bool(re.search(r"校招|应届|校园|campus|graduate", wanted, re.I)) and not re.search(
        r"实习|intern|社招|社会招聘", wanted, re.I
    )
    ai_search = set(roles).intersection(AI_ROLES) and set(roles) <= set(AI_ROLES + AI_ALIASES)
    changes = {}
    found = {}
    scores = {}
    async with async_playwright() as w:
        browser = await w.chromium.launch(**browser_options())
        try:
            page = await browser.new_page(locale="zh-CN", service_workers="block")
            def is_list(response):
                parsed = urlsplit(response.url)
                return parsed.hostname == host and parsed.path.lower() == endpoint and response.status == 200
            async with page.expect_response(is_list, timeout=26000) as initial:
                await page.goto(url, wait_until="domcontentloaded", timeout=22000)
            initial_response = await initial.value
            await initial_response.body()
            await page.wait_for_timeout(3000 if beisen else 1800)
            field = page.locator("input[placeholder*='搜索']:visible, input[type='search']:visible").first
            for term in (terms or [""])[:max(1, min(max_pages, 8))]:
                await asyncio.sleep(max(0.5, delay))
                if term:
                    try:
                        async with page.expect_response(is_list, timeout=12000) as result:
                            await field.fill(term, timeout=4000)
                            await page.wait_for_timeout(400)
                            await field.press("Enter", timeout=3000)
                        response = await result.value
                    except BrowserTimeout:
                        if found:
                            break
                        if not beisen:
                            raise
                        response = initial_response
                else:
                    response = initial_response
                payload = await response.json()
                rows = payload.get("Data") if beisen else (payload.get("data") or {}).get("job_post_list")
                if not isinstance(rows, list):
                    raise ValueError("招聘列表结构发生变化")
                for raw in rows:
                    row = listing_row(url, raw)
                    if row and known_listings and row.url in known_listings:
                        if known_listings[row.url] != short_hash(row.title.strip()):
                            changes[row.url] = row
                    if not row or row.url in found or not location_matches(row, cities):
                        continue
                    if campus_only and not campus_listing(row):
                        continue
                    if ai_search:
                        evidence = ai_role_evidence(row.metadata["title"], row.title, roles)
                        if not evidence:
                            continue
                        scores[row.url] = evidence[0]
                    elif terms and not any(contains_term(row.title, term) for term in terms):
                        continue
                    found[row.url] = row
                if term and response is initial_response:
                    break
        finally:
            await browser.close()
    for row in changes.values():
        found[row.url] = row
        scores[row.url] = 100
    if ai_search:
        return sorted(found.values(), key=lambda row: scores[row.url], reverse=True)[:limit]
    return sorted(found.values(), key=lambda row: (row.url in changes, dynamic_record_fit_score(
        {"title": row.metadata["title"], "text": row.title}, roles, cities=cities)), reverse=True)[:limit]
