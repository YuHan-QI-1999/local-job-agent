from __future__ import annotations

import json
import os
import re
import signal
import urllib.parse
import urllib.error
import urllib.request
import time
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from html import unescape

from app.search_agent.industries import ENTRY_HOSTS, INTERNSHIP_PORTALS, PORTAL_COMPANY, PORTALS
from app.connectors.industry_portal import portal_search
from app.jobs.application_links import vacancy_id
from app.connectors.base import RawFetchResult, SearchQuery, SearchResult, SourceConnector, SourceRef
from app.connectors.url import UrlConnector, guess_title, html_to_text, normalize_space, strip_tags
from app.connectors.http_safety import read_bounded, validate_public_http_url
from app.jobs.fields import labelled_city, labelled_type
from app.jobs.relevance import contains_term, title_matches_role


DEFAULT_JOB_KEYWORDS = [
    "job",
    "jobs",
    "career",
    "careers",
    "position",
    "recruit",
    "campus",
    "social",
    "intern",
    "hire",
    "join us",
    "招聘",
    "职位",
    "岗位",
    "校招",
    "社招",
    "实习",
    "加入我们",
    "人才招聘",
]

JOB_CONTENT_SIGNALS = (
    "岗位职责", "工作职责", "职位描述", "工作内容", "任职要求", "岗位要求", "任职资格",
    "responsibilities", "responsibility", "qualifications", "requirements", "job description",
    "what you'll do", "what you will do", "who you are",
)

GENERIC_LINK_TITLES = {
    "查看详情", "了解更多", "立即申请", "申请职位", "详情", "more", "learn more", "apply", "apply now",
}

# A full search run can process several companies concurrently, but each
# rendered career site starts its own browser process. Keeping this pool small
# prevents four dynamic sites from exhausting the machine at the same time.
_BROWSER_RENDER_SLOTS = threading.BoundedSemaphore(2)


class CompanyCareerConnector(SourceConnector):
    known_listings: dict[str, str] | None = None
    name = "company_career"
    source_type = "company_career"
    risk_level = "limited_public_pages"

    async def search(self, query: SearchQuery) -> list[SearchResult]:
        start_urls = query.filters.get("start_urls") or []
        max_pages = int(query.filters.get("max_pages", 20))
        max_results = int(query.filters.get("max_results", max_pages))
        max_depth = int(query.filters.get("max_depth", 2))
        rate_limit_seconds = max(0.2, float(query.filters.get("rate_limit_seconds", 1.0)))
        roles = [str(value).strip() for value in query.filters.get("roles", []) if str(value).strip()]
        collection_keywords = [
            str(value).strip() for value in query.filters.get("collection_keywords", []) if str(value).strip()
        ]
        requested = roles or collection_keywords or [
            str(value).strip() for value in query.filters.get("keywords", []) if str(value).strip()
        ]
        keywords = normalize_keywords(requested or [query.keyword])
        start_urls = preferred_search_urls(start_urls, keywords, query.filters.get("candidate_types", []))
        results: list[SearchResult] = []
        seen: set[str] = set()
        for start_url in start_urls:
            if start_url in PORTALS.values() or start_url in INTERNSHIP_PORTALS.values():
                api_results = await portal_search(
                    start_url, requested or [query.keyword], query.filters.get("cities") or
                    ([query.city] if query.city else []), max_results, max_pages, rate_limit_seconds,
                    candidate_types=query.filters.get("candidate_types"), known_listings=self.known_listings,
                )
            else:
                api_results = self.search_official_api(start_url, query, max_results)
            if api_results is not None:
                results.extend(api_results)
                if len(results) >= max_results:
                    return results[:max_results]
                continue
            queue: list[tuple[str, int]] = [(start_url, 0)]
            crawled: set[str] = set()
            while queue and len(crawled) < max_pages:
                page_url, depth = queue.pop(0)
                if page_url in crawled or not allowed_company_url(start_url, page_url):
                    continue
                rendered_once = False
                try:
                    html = self.fetch_html(page_url)
                except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
                    html, dynamic_records = self.fetch_rendered_page(
                        page_url, keywords, max_records=max_results,
                        cities=query.filters.get("cities", []), candidate_types=query.filters.get("candidate_types", []),
                    )
                    rendered_once = True
                    if not html:
                        raise
                else:
                    dynamic_records = []
                static_candidates = [*extract_structured_job_links(page_url, html), *extract_links(page_url, html)]
                # Framework roots are not reliable indicators: several large
                # career sites use custom mount ids or server-side shells. Render
                # listing pages when the public response has no detail candidate.
                # If a landing page already exposes career navigation, crawl that
                # first instead of paying the browser cost on the landing page.
                has_job_candidate = any(
                    looks_like_job_link(link.url, link.title, keywords) for link in static_candidates
                )
                has_career_navigation = any(
                    allowed_company_url(start_url, link.url)
                    and looks_like_career_navigation(link.url, link.title)
                    for link in static_candidates
                )
                if not rendered_once and (
                    _looks_like_listing_url(page_url)
                    or (not has_job_candidate and (_looks_like_dynamic_app(html) or not has_career_navigation))
                ):
                    rendered_html, dynamic_records = self.fetch_rendered_page(
                        page_url, keywords, max_records=max_results,
                        cities=query.filters.get("cities", []), candidate_types=query.filters.get("candidate_types", []),
                    )
                    html = rendered_html or html
                dynamic_records = enrich_dynamic_records_from_html(html, dynamic_records)
                dynamic_records.sort(
                    key=lambda record: dynamic_record_fit_score(
                        record, roles or keywords, query.city or query.filters.get("city"),
                        query.filters.get("cities", []), query.filters.get("candidate_types", []),
                    ),
                    reverse=True,
                )
                crawled.add(page_url)
                for record in dynamic_records:
                    if len(results) >= max_results:
                        return results
                    if not dynamic_record_matches(record, keywords):
                        continue
                    if not dynamic_record_in_scope(
                        record, query.filters.get("cities", []), query.filters.get("candidate_types", []), roles,
                    ):
                        continue
                    source_page = str(record.get("page_url") or page_url)
                    if not allowed_company_url(start_url, source_page):
                        continue
                    record_url = dynamic_record_url(source_page, record["job_id"], record.get("detail_url"))
                    if not record_url:
                        continue
                    if record_url in seen:
                        continue
                    seen.add(record_url)
                    results.append(SearchResult(
                        title=record["text"], url=record_url, source_type=self.source_type,
                        snippet=record["text"],
                        metadata={"start_url": start_url, "discovered_on": source_page, "depth": depth,
                                  "official_job_id": record["job_id"], "dynamic_json": True},
                    ))
                candidates = [*extract_structured_job_links(page_url, html), *extract_links(page_url, html)]
                for link in candidates:
                    if link.url in seen:
                        continue
                    if not allowed_company_url(start_url, link.url):
                        continue
                    is_job = looks_like_job_link(link.url, link.title, keywords)
                    if not is_job:
                        if link.url not in crawled and depth < max_depth and looks_like_career_navigation(link.url, link.title):
                            queue.append((link.url, depth + 1))
                        continue
                    seen.add(link.url)
                    results.append(
                        SearchResult(
                            title=link.title or link.url,
                            url=link.url,
                            source_type=self.source_type,
                            snippet=link.title,
                            metadata={"start_url": start_url, "discovered_on": page_url, "depth": depth},
                        )
                    )
                    if len(results) >= max_results:
                        return results
                if queue:
                    time.sleep(rate_limit_seconds)
        return results

    async def fetch(self, ref: SourceRef) -> RawFetchResult:
        company = PORTAL_COMPANY.get(urllib.parse.urlsplit(ref.url or "").hostname)
        if company and ref.title.startswith(f"公司：{company}\n"):
            lines = ref.title.splitlines()
            if len(lines) < 3 or lines[2] != f"职位 ID：{vacancy_id(ref.url)}":
                raise ValueError("招聘列表与详情编号不一致")
            result = RawFetchResult(
                title=lines[1].strip(), text=ref.title, source_url=ref.url, source_type=self.source_type,
                item_type="job_post", metadata={"connector": self.name, "official_job": True},
                raw_content=ref.title, raw_content_type="text/plain",
            )
            validate_job_detail(result, ref)
            return result
        api_result = self.fetch_official_api(ref.url)
        if api_result is not None:
            return api_result
        inline_text = normalize_space(ref.title)
        if has_verifiable_job_content(inline_text):
            inline_result = RawFetchResult(
                title=_job_title_from_card(inline_text), text=inline_text,
                source_url=ref.url, source_type=self.source_type, item_type="job_post",
                metadata={"connector": self.name, "official_job": True, "inline_listing": True},
                raw_content=inline_text, raw_content_type="text/plain",
            )
            validate_job_detail(inline_result, ref)
            return inline_result
        result = await UrlConnector().fetch(ref)
        generic_result = RawFetchResult(
            title=result.title,
            text=result.text,
            source_url=result.source_url,
            source_type=self.source_type,
            item_type=str(ref.metadata.get("item_type", "job_post")),
            metadata={**result.metadata, "connector": self.name},
            raw_content=result.raw_content,
            raw_content_type=result.raw_content_type,
        )
        try:
            validate_job_detail(generic_result, ref)
            return generic_result
        except ValueError:
            pass

        rendered, rendered_records = self.fetch_rendered_page(ref.url)
        expected_id = vacancy_id(ref.url) or next((part for part in reversed(urllib.parse.urlparse(ref.url).path.split("/")) if part), "")
        for record in rendered_records:
            if expected_id and str(record.get("job_id") or "") != expected_id:
                continue
            record_text = str(record.get("text") or "")
            if not has_verifiable_job_content(record_text):
                continue
            record_result = RawFetchResult(
                title=str(record.get("title") or ref.title), text=record_text,
                source_url=ref.url, source_type=self.source_type, item_type="job_post",
                metadata={"connector": self.name, "rendered_browser": True, "dynamic_json": True},
                raw_content=json.dumps(record, ensure_ascii=False), raw_content_type="application/json",
            )
            validate_job_detail(record_result, ref)
            return record_result
        rendered_text = html_to_text(rendered) if rendered else ""
        rendered_result = RawFetchResult(
            title=ref.title or guess_title(rendered) or result.title, text=rendered_text,
            source_url=ref.url, source_type=self.source_type, item_type="job_post",
            metadata={"connector": self.name, "rendered_browser": True},
            raw_content=rendered, raw_content_type="text/html",
        )
        validate_job_detail(rendered_result, ref)
        return rendered_result

    def search_official_api(self, start_url: str, query: SearchQuery, max_results: int) -> list[SearchResult] | None:
        host = (urllib.parse.urlparse(start_url).hostname or "").lower()
        keywords = [str(value).strip() for value in query.filters.get("keywords", []) if str(value).strip()]
        keyword = keywords[0] if keywords else query.keyword.strip()
        # A few intent-bearing role queries are enough; skills belong in ranking,
        # not in expensive full-site searches.
        target_roles = _dedupe_text([*query.filters.get("roles", []), keyword]) or [keyword]
        collection_roles = _dedupe_text(query.filters.get("collection_keywords", []))
        roles = _dedupe_text([*target_roles, *collection_roles])[:4]
        rank_roles = target_roles[:8]
        candidate_limit = min(200, max(100, max_results * 2))
        if host == "join.qq.com":
            results: list[SearchResult] = []
            seen: set[str] = set()
            for role in roles:
                payload = self.request_json(
                    "https://join.qq.com/api/v1/position/searchPosition",
                    method="POST",
                    body={
                        "projectId": None, "keyword": role, "bgList": [], "workCountryType": 1,
                        "workCityList": [], "recruitCityList": [], "positionFidList": [],
                        "pageIndex": 1, "pageSize": min(1000, candidate_limit),
                    },
                    headers={"Origin": "https://join.qq.com", "Referer": "https://join.qq.com/"},
                )
                posts = (payload.get("data") or {}).get("positionList") or []
                for item in posts:
                    post_id = str(item.get("postId") or "")
                    title = str(item.get("positionTitle") or "")
                    if not post_id or post_id in seen or not _title_matches_keyword(title, role):
                        continue
                    seen.add(post_id)
                    candidate_label = str(item.get("recruitLabelName") or item.get("projectName") or "校园招聘")
                    results.append(SearchResult(
                        title=title or "腾讯校园招聘岗位",
                        url=(f"https://join.qq.com/jobdesc.html?postId={post_id}&recruitType="
                             f"{urllib.parse.quote(candidate_label, safe='')}"),
                        source_type=self.source_type,
                        snippet=" ".join(str(item.get(key) or "") for key in (
                            "workCities", "projectName", "recruitLabelName", "bgs",
                        )),
                        metadata={"official_api": "tencent_campus", "company": "腾讯"},
                    ))
            return _rank_official_results(
                results, rank_roles, max_results,
                cities=query.filters.get("cities", []), candidate_types=query.filters.get("candidate_types", []),
            )
        if host == "careers.tencent.com":
            results: list[SearchResult] = []
            seen: set[str] = set()
            for role in roles:
                params = urllib.parse.urlencode({
                    "timestamp": int(time.time() * 1000), "countryId": "", "cityId": "", "bgIds": "",
                    "productId": "", "categoryId": "", "parentCategoryId": "", "attrId": "",
                    "keyword": role, "pageIndex": 1, "pageSize": candidate_limit,
                    "language": "zh-cn", "area": "cn",
                })
                payload = self.request_json(f"https://careers.tencent.com/tencentcareer/api/post/Query?{params}")
                posts = ((payload.get("Data") or {}).get("Posts") or []) if payload.get("Code") == 200 else []
                for item in posts:
                    post_id = str(item.get("PostId") or "")
                    title = str(item.get("RecruitPostName") or "")
                    if not post_id or post_id in seen or not _title_matches_keyword(title, role):
                        continue
                    seen.add(post_id)
                    results.append(SearchResult(
                        title=title or "腾讯招聘岗位",
                        url=f"https://careers.tencent.com/zh-cn/jobdesc.html?postId={post_id}",
                        source_type=self.source_type,
                        snippet=" ".join(str(item.get(key) or "") for key in ("Responsibility", "Requirement")),
                        metadata={"official_api": "tencent", "company": "腾讯"},
                    ))
            return _rank_official_results(
                results, rank_roles, max_results,
                cities=query.filters.get("cities", []), candidate_types=query.filters.get("candidate_types", []),
            )
        if host == "zhaopin.meituan.com":
            results = []
            seen = set()
            for role in roles:
                payload = self.request_json(
                    "https://zhaopin.meituan.com/api/official/job/getJobList",
                    method="POST", body={"page": {"pageNo": 1, "pageSize": candidate_limit}, "keywords": role},
                    headers={"Origin": "https://zhaopin.meituan.com", "Referer": "https://zhaopin.meituan.com/web/social"},
                )
                posts = (payload.get("data") or {}).get("list") or []
                for item in posts:
                    job_id = str(item.get("jobUnionId") or "")
                    title = str(item.get("name") or "")
                    if not job_id or job_id in seen or not _title_matches_keyword(title, role):
                        continue
                    seen.add(job_id)
                    results.append(SearchResult(
                        title=title or "美团招聘岗位",
                        url=f"https://zhaopin.meituan.com/web/position/detail?jobUnionId={job_id}",
                        source_type=self.source_type,
                        snippet=" ".join([
                            *[str(city.get("name") or "") for city in item.get("cityList") or []],
                            str(item.get("name") or ""), str(item.get("jobDuty") or ""),
                            str(item.get("jobRequirement") or ""),
                        ]),
                        metadata={"official_api": "meituan", "company": "美团"},
                    ))
            return _rank_official_results(
                results, rank_roles, max_results,
                cities=query.filters.get("cities", []), candidate_types=query.filters.get("candidate_types", []),
            )
        if host == "talent.baidu.com":
            results: list[SearchResult] = []
            seen: set[str] = set()
            for recruit_type in _baidu_recruit_types(query.filters.get("candidate_types", [])):
                for role in roles:
                    params = urllib.parse.urlencode({"search": role, "recruitType": recruit_type})
                    payload = _extract_baidu_initial_data(self.fetch_html(
                        f"https://talent.baidu.com/jobs/social-list?{params}"
                    ))
                    posts = (payload.get("listData") or {}).get("listDetailData") or []
                    for item in posts:
                        post_id = str(item.get("postId") or "")
                        title = str(item.get("name") or "")
                        if not post_id or post_id in seen or not _title_matches_keyword(title, role):
                            continue
                        seen.add(post_id)
                        results.append(SearchResult(
                            title=title or "百度招聘岗位",
                            url=f"https://talent.baidu.com/jobs/detail/{recruit_type}/{post_id}",
                            source_type=self.source_type,
                            snippet=" ".join(str(item.get(key) or "") for key in ("workContent", "serviceCondition")),
                            metadata={"official_api": "baidu", "company": "百度"},
                        ))
            return _rank_official_results(
                results, rank_roles, max_results,
                cities=query.filters.get("cities", []), candidate_types=query.filters.get("candidate_types", []),
            )
        if host == "talent.didiglobal.com":
            results = []
            seen = set()
            for role in roles:
                params = urllib.parse.urlencode({"jobName": role, "pageNum": 1, "pageSize": candidate_limit})
                payload = self.request_json(
                    f"https://talent.didiglobal.com/recruit-portal-service/api/job/front/list?{params}"
                )
                posts = (payload.get("data") or {}).get("items") or []
                for item in posts:
                    job_id = str(item.get("jdId") or "")
                    title = str(item.get("jobName") or "")
                    if not job_id or job_id in seen or not _title_matches_keyword(title, role):
                        continue
                    seen.add(job_id)
                    results.append(SearchResult(
                        title=title or "滴滴招聘岗位",
                        url=f"https://talent.didiglobal.com/social/p/{job_id}",
                        source_type=self.source_type,
                        snippet=" ".join(str(item.get(key) or "") for key in ("deptName", "jobTypeName", "workArea")),
                        metadata={"official_api": "didi", "company": "滴滴"},
                    ))
            return _rank_official_results(
                results, rank_roles, max_results,
                cities=query.filters.get("cities", []), candidate_types=query.filters.get("candidate_types", []),
            )
        if host == "talent.antgroup.com":
            results = []
            seen = set()
            wanted_types = " ".join(str(value) for value in query.filters.get("candidate_types", []))
            student_search = any(token in wanted_types for token in ("校招", "应届", "实习")) and "社招" not in wanted_types
            # The campus endpoint requires a short-lived public-page ctoken.
            # Let the renderer establish that session and capture the same JSON
            # response instead of treating a tokenless 503 as an empty catalog.
            if student_search:
                return None
            for role in roles:
                if student_search:
                    payload = self.request_json(
                        "https://hrcareersweb.antgroup.com/api/campus/position/search",
                        method="POST",
                        body={
                            "key": role, "regions": "", "subCategories": "", "bgCode": "",
                            "pageIndex": 1, "pageSize": candidate_limit, "recruitType": [], "batchIds": [],
                            "channel": "campus_group_official_site", "language": "zh",
                        },
                        headers={"Origin": "https://talent.antgroup.com", "Referer": "https://talent.antgroup.com/campus-full-list"},
                    )
                else:
                    payload = self.request_json(
                        "https://hrcareersweb.antgroup.com/api/social/position/search",
                        method="POST",
                        body={
                            "key": role, "regions": "", "categories": "", "subCategories": "",
                            "bgCode": "", "socialQrCode": "", "pageIndex": 1,
                            "pageSize": candidate_limit, "channel": "group_official_site", "language": "zh",
                        },
                        headers={"Origin": "https://talent.antgroup.com", "Referer": "https://talent.antgroup.com/"},
                    )
                posts = payload.get("content") or []
                for item in posts:
                    job_id = str(item.get("id") or "")
                    title = str(item.get("name") or "")
                    if not job_id or job_id in seen or not _title_matches_keyword(title, role):
                        continue
                    seen.add(job_id)
                    locations = " ".join(str(value) for value in item.get("workLocations") or [])
                    candidate_label = "实习" if "实习" in title else ("校园招聘" if student_search else "社会招聘")
                    results.append(SearchResult(
                        title=title or "蚂蚁集团招聘岗位",
                        url=(f"https://talent.antgroup.com/campus-position?positionId={job_id}" if student_search
                             else f"https://talent.antgroup.com/off-campus-position?positionId={job_id}"),
                        source_type=self.source_type,
                        snippet=" ".join([
                            locations, candidate_label,
                            *[str(item.get(key) or "") for key in ("description", "requirement")],
                        ]),
                        metadata={"official_api": "antgroup_campus" if student_search else "antgroup", "company": "蚂蚁集团"},
                    ))
            return _rank_official_results(
                results, rank_roles, max_results,
                cities=query.filters.get("cities", []), candidate_types=query.filters.get("candidate_types", []),
            )
        if host == "career.vivo.com":
            results = []
            seen = set()
            for role in roles:
                payload = self.request_json(
                    "https://career.vivo.com/api/social/webSite/portal/page",
                    method="POST",
                    body={
                        "city_code_list": [], "company_id": 1, "group_id": 1, "user_id": None,
                        "job_category_id_list": [], "keyword": role, "max_results": candidate_limit,
                        "page": 1, "yoe_list": [], "loading": True,
                    },
                    headers={"Origin": "https://career.vivo.com", "Referer": "https://career.vivo.com/jobs"},
                )
                for item in payload.get("data") or []:
                    job_id = str(item.get("job_id") or "")
                    title = str(item.get("job_title") or "")
                    if not job_id or job_id in seen or not _title_matches_keyword(title, role):
                        continue
                    seen.add(job_id)
                    results.append(SearchResult(
                        title=title or "vivo招聘岗位",
                        url=f"https://career.vivo.com/job-detail?_irjid={urllib.parse.quote(job_id, safe='')}",
                        source_type=self.source_type,
                        snippet=str(item.get("job_desc") or ""),
                        metadata={"official_api": "vivo", "company": "vivo"},
                    ))
            return _rank_official_results(
                results, rank_roles, max_results,
                cities=query.filters.get("cities", []), candidate_types=query.filters.get("candidate_types", []),
            )
        if host == "join.yuewen.com":
            results = []
            seen = set()
            candidate_types = " ".join(str(value) for value in query.filters.get("candidate_types", []))
            recruit_types = [1]
            if any(token in candidate_types for token in ("校招", "应届")):
                recruit_types.append(2)
            if "实习" in candidate_types:
                recruit_types.append(3)
            for recruit_type in recruit_types:
                payload = self.request_json(
                    "https://joinapi.yuewen.com/getJobList",
                    method="POST",
                    body={
                        "workLocation": [], "jobCategory": [], "jobTitle": "",
                        "recruitType": str(recruit_type),
                    },
                    headers={"Origin": "https://join.yuewen.com", "Referer": start_url},
                )
                for item in payload.get("data") or []:
                    title = str(item.get("jobTitle") or "")
                    apply_url = str(item.get("applyUrl") or "").replace("http://", "https://", 1)
                    job_id = (urllib.parse.parse_qs(urllib.parse.urlparse(apply_url).query).get("jobAdId") or [""])[0]
                    if not job_id or job_id in seen or not any(_title_matches_keyword(title, role) for role in roles):
                        continue
                    seen.add(job_id)
                    results.append(SearchResult(
                        title=title or "阅文集团招聘岗位", url=apply_url,
                        source_type=self.source_type,
                        snippet=" ".join([
                            str(item.get("workLocationName") or ""),
                            *[str(value) for value in item.get("duty") or []],
                            *[str(value) for value in item.get("require") or []],
                        ]),
                        metadata={"official_api": "yuewen", "company": "阅文集团", "job_id": job_id},
                    ))
            return _rank_official_results(
                results, rank_roles, max_results,
                cities=query.filters.get("cities", []), candidate_types=query.filters.get("candidate_types", []),
            )
        return None

    def fetch_official_api(self, url: str) -> RawFetchResult | None:
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)
        host = (parsed.hostname or "").lower()
        if host == "careers.tencent.com" and params.get("postId"):
            post_id = params["postId"][0]
            query = urllib.parse.urlencode({
                "timestamp": int(time.time() * 1000), "postId": post_id, "language": "zh-cn",
            })
            payload = self.request_json(f"https://careers.tencent.com/tencentcareer/api/post/ByPostId?{query}")
            data = payload.get("Data") or {}
            return _official_job_fetch_result(
                company="腾讯", title=str(data.get("RecruitPostName") or "腾讯招聘岗位"),
                city=str(data.get("LocationName") or ""), experience=str(data.get("RequireWorkYearsName") or ""),
                duty=str(data.get("Responsibility") or ""), requirement=str(data.get("Requirement") or ""),
                source_url=url, metadata={"official_api": "tencent", "post_id": post_id},
            )
        if host == "join.qq.com" and params.get("postId"):
            post_id = params["postId"][0]
            candidate_type = (params.get("recruitType") or ["校园招聘"])[0]
            payload = self.request_json(
                f"https://join.qq.com/api/v1/jobDetails/getJobDetailsByPostId?postId={urllib.parse.quote(post_id, safe='')}"
            )
            data = payload.get("data") or {}
            if not data:
                return None
            cities = "、".join(str(value) for value in data.get("workCityList") or [] if value)
            return _official_job_fetch_result(
                company="腾讯", title=str(data.get("title") or "腾讯校园招聘岗位"), city=cities,
                experience="", duty=str(data.get("desc") or ""), requirement=str(data.get("request") or ""),
                source_url=url, metadata={"official_api": "tencent_campus", "post_id": post_id},
                candidate_type=candidate_type,
            )
        if host == "zhaopin.meituan.com" and params.get("jobUnionId"):
            job_id = params["jobUnionId"][0]
            payload = self.request_json(
                "https://zhaopin.meituan.com/api/official/job/getJobDetail",
                method="POST", body={"jobUnionId": job_id},
                headers={"Origin": "https://zhaopin.meituan.com", "Referer": "https://zhaopin.meituan.com/web/social"},
            )
            data = payload.get("data") or {}
            cities = "、".join(str(item.get("name") or "") for item in data.get("cityList", []) if item.get("name"))
            return _official_job_fetch_result(
                company="美团", title=str(data.get("name") or "美团招聘岗位"), city=cities,
                experience=str(data.get("workYear") or ""), duty=str(data.get("jobDuty") or ""),
                requirement=str(data.get("jobRequirement") or ""), source_url=url,
                metadata={"official_api": "meituan", "job_union_id": job_id},
            )
        if host == "talent.baidu.com" and "/jobs/detail/" in parsed.path:
            payload = _extract_baidu_initial_data(self.fetch_html(url))
            data = (payload.get("detailData") or {}).get("postInfo") or {}
            if not data:
                return None
            return _official_job_fetch_result(
                company="百度", title=str(data.get("name") or "百度招聘岗位"),
                city=str(data.get("workPlace") or ""), experience=str(data.get("workYears") or ""),
                duty=str(data.get("workContent") or ""), requirement=str(data.get("serviceCondition") or ""),
                source_url=url, metadata={"official_api": "baidu", "post_id": str(data.get("postId") or "")},
            )
        if host == "talent.didiglobal.com" and re.search(r"/social/p/(\d+)", parsed.path):
            job_id = re.search(r"/social/p/(\d+)", parsed.path).group(1)
            payload = self.request_json(
                f"https://talent.didiglobal.com/recruit-portal-service/api/job/front/view/{job_id}"
            )
            data = payload.get("data") or {}
            if not data:
                return None
            return _official_job_fetch_result(
                company="滴滴", title=str(data.get("jobName") or "滴滴招聘岗位"),
                city=str(data.get("workArea") or ""), experience="",
                duty=str(data.get("jobDesc") or ""), requirement=str(data.get("qualification") or ""),
                source_url=url, metadata={"official_api": "didi", "job_id": job_id},
            )
        if host == "talent.antgroup.com" and params.get("positionId") and params["positionId"][0].isdigit():
            job_id = params["positionId"][0]
            campus = parsed.path == "/campus-position"
            if campus:
                # Campus list records already contain the full JD and location.
                # A direct detail call lacks the page's short-lived ctoken;
                # returning None allows the verified inline listing to be used.
                return None
            payload = self.request_json(
                ("https://hrcareersweb.antgroup.com/api/campus/position/detail" if campus
                 else "https://hrcareersweb.antgroup.com/api/social/position/detail"),
                method="POST",
                body={
                    "channel": "campus_group_official_site" if campus else "group_official_site",
                    "language": "zh", "id": int(job_id),
                },
                headers={"Origin": "https://talent.antgroup.com", "Referer": url},
            )
            data = payload.get("content") or {}
            if not data:
                return None
            cities = "、".join(str(item) for item in data.get("workLocations", []) if item)
            experience = data.get("experience") or {}
            experience_text = str(experience.get("from") or "") if isinstance(experience, dict) else str(experience)
            return _official_job_fetch_result(
                company="蚂蚁集团", title=str(data.get("name") or "蚂蚁集团招聘岗位"),
                city=cities, experience=experience_text,
                duty=str(data.get("description") or ""), requirement=str(data.get("requirement") or ""),
                source_url=url, metadata={"official_api": "antgroup_campus" if campus else "antgroup", "job_id": job_id},
                candidate_type=("实习" if "实习" in str(data.get("name") or "") else "校园招聘") if campus else "社会招聘",
            )
        if host == "career.vivo.com" and params.get("_irjid"):
            job_id = params["_irjid"][0]
            payload = self.request_json(
                "https://career.vivo.com/api/social/webSite/portal/job/detail",
                method="POST", body={"job_id": job_id},
                headers={"Origin": "https://career.vivo.com", "Referer": url},
            )
            data = payload.get("data") or {}
            if not data:
                return None
            duty, requirement = _split_vivo_job_desc(str(data.get("job_desc") or ""))
            cities = "、".join(
                str(item.get("city") or item.get("location") or "")
                for item in data.get("job_location_list", []) if item.get("city") or item.get("location")
            )
            yoe_min = data.get("yoe_min")
            return _official_job_fetch_result(
                company="vivo", title=str(data.get("job_title") or "vivo招聘岗位"),
                city=cities, experience=(f"{yoe_min}年以上" if isinstance(yoe_min, int) and yoe_min >= 0 else ""),
                duty=duty, requirement=requirement, source_url=url,
                metadata={"official_api": "vivo", "job_id": job_id},
            )
        if host == "yuewen.zhiye.com" and params.get("jobAdId"):
            job_id = params["jobAdId"][0]
            payload = self.request_json(
                "https://joinapi.yuewen.com/getJobList",
                method="POST",
                body={"workLocation": [], "jobCategory": [], "jobTitle": "", "recruitType": "1"},
                headers={"Origin": "https://join.yuewen.com", "Referer": "https://join.yuewen.com/social"},
            )
            for item in payload.get("data") or []:
                item_url = str(item.get("applyUrl") or "")
                item_id = (urllib.parse.parse_qs(urllib.parse.urlparse(item_url).query).get("jobAdId") or [""])[0]
                if item_id != job_id:
                    continue
                return _official_job_fetch_result(
                    company="阅文集团", title=str(item.get("jobTitle") or "阅文集团招聘岗位"),
                    city=str(item.get("workLocationName") or ""), experience="",
                    duty="\n".join(str(value) for value in item.get("duty") or []),
                    requirement="\n".join(str(value) for value in item.get("require") or []),
                    source_url=url, metadata={"official_api": "yuewen", "job_id": job_id},
                )
            return None
        return None

    def request_json(
        self, url: str, *, method: str = "GET", body: dict | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict:
        validate_public_http_url(url)
        request = urllib.request.Request(
            url, data=json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None,
            headers={"User-Agent": "Mozilla/5.0 LocalJobAgent/0.1", "Content-Type": "application/json", **(headers or {})},
            method=method,
        )
        with urllib.request.urlopen(request, timeout=12) as response:
            validate_public_http_url(response.geturl() if hasattr(response, "geturl") else url)
            return json.loads(read_bounded(response).decode("utf-8"))

    def fetch_html(self, url: str) -> str:
        validate_public_http_url(url)
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36"},
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            validate_public_http_url(response.geturl() if hasattr(response, "geturl") else url)
            content_type = response.headers.get("content-type", "") or ""
            raw = read_bounded(response)
        encoding = "utf-8"
        match = re.search(r"charset=([\w.-]+)", content_type, re.IGNORECASE)
        if match:
            encoding = match.group(1)
        return raw.decode(encoding, errors="replace")

    def fetch_rendered_html(self, url: str) -> str:
        """Render a public JS career page when its initial HTML has no job links."""
        return self.fetch_rendered_page(url)[0]

    def fetch_rendered_page(
        self, url: str, keywords: list[str] | None = None, *, max_records: int = 100,
        cities: list[str] | None = None, candidate_types: list[str] | None = None,
    ) -> tuple[str, list[dict]]:
        """Render a page and capture job records returned by its public JSON APIs."""
        validate_public_http_url(url)
        with _BROWSER_RENDER_SLOTS:
            with tempfile.TemporaryDirectory(prefix="local-job-agent-career-") as output_dir:
                output_path = Path(output_dir) / "result.json"
                try:
                    completed = subprocess.run(
                        [sys.executable, "-m", "app.connectors.career_browser_worker", url, str(output_path),
                         json.dumps((keywords or [])[:8], ensure_ascii=False),
                         json.dumps({
                             "max_records": min(200, max(1, max_records)), "cities": cities or [],
                             "candidate_types": candidate_types or [],
                         }, ensure_ascii=False)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45, check=False,
                    )
                    if completed.returncode == 0 and output_path.exists():
                        payload = json.loads(output_path.read_text(encoding="utf-8"))
                        return str(payload.get("html") or ""), list(payload.get("records") or [])
                except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
                    pass
        # The renderer is a declared runtime dependency. Retrying the same URL
        # in a second Chrome process used to turn one failure into another
        # 65-second wait and made a full company run appear hung.
        return "", []

    def _fetch_rendered_html_chrome(self, url: str) -> str:
        """Dependency-free DOM fallback when Playwright is unavailable."""
        chrome_candidates = (
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            Path("/usr/bin/google-chrome"), Path("/usr/bin/chromium"),
        )
        chrome = next((path for path in chrome_candidates if path.exists()), None)
        if chrome is None:
            return ""
        with tempfile.TemporaryDirectory(prefix="local-job-agent-chrome-") as profile:
            # Do not use PIPE here. Chrome may leave helper processes holding
            # inherited pipe descriptors, which makes subprocess.run hang even
            # after the browser timeout. A temporary file keeps cleanup bounded.
            with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as output:
                process = None
                try:
                    process = subprocess.Popen(
                        [str(chrome), "--headless=new", "--disable-gpu", "--no-sandbox",
                         "--disable-dev-shm-usage", f"--user-data-dir={profile}",
                         "--disable-background-networking", "--disable-component-update",
                         "--run-all-compositor-stages-before-draw",
                         "--virtual-time-budget=15000", "--dump-dom", url],
                        stdout=output, stderr=subprocess.DEVNULL, text=True, start_new_session=True,
                    )
                    return_code = process.wait(timeout=65)
                except subprocess.TimeoutExpired:
                    if process is not None:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait(timeout=5)
                    return ""
                except OSError:
                    return ""
                if return_code != 0:
                    return ""
                output.seek(0)
                return output.read()


class LinkCandidate:
    def __init__(self, url: str, title: str):
        self.url = url
        self.title = title


def extract_links(base_url: str, html: str) -> list[LinkCandidate]:
    links: list[LinkCandidate] = []
    seen: set[str] = set()

    def append_candidate(href: str | None, body: str, fallback_title: str = "") -> None:
        if href is None:
            return
        href = unescape(href).strip().replace("\\/", "/")
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            return
        url = urllib.parse.urljoin(base_url, href)
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            return
        title = normalize_space(unescape(strip_tags(body))) or normalize_space(unescape(fallback_title)) or url
        if len(title) > 120:
            title = _job_title_from_card(title)
        normalized_url = remove_fragment(url)
        if normalized_url not in seen:
            seen.add(normalized_url)
            links.append(LinkCandidate(url=normalized_url, title=title[:5000]))

    # Parse anchors separately. A single regex over divs and anchors loses all
    # nested anchors because regular-expression matches do not overlap.
    for match in re.finditer(r"(?is)<a\b(?P<attrs>[^>]*)>(?P<body>.*?)</a>", html):
        attrs = match.group("attrs")
        target = re.search(r"(?is)href\s*=\s*(?:([\"'])(.*?)\1|([^\s>]+))", attrs)
        if target:
            fallback = re.search(
                r"(?is)(?:data-lja-title|aria-label|title)\s*=\s*(?:([\"'])(.*?)\1|([^\s>]+))", attrs
            )
            append_candidate(
                target.group(2) or target.group(3), match.group("body"),
                (fallback.group(2) or fallback.group(3)) if fallback else "",
            )

    # Modern career sites also put targets on buttons/cards via data-* attrs.
    element_pattern = re.compile(r"(?is)<(?P<tag>button|div|li|article)\b(?P<attrs>[^>]*)>(?P<body>.*?)</(?P=tag)>")
    for match in element_pattern.finditer(html):
        target = re.search(
            r"(?is)(?:data-href|data-url|data-link|to)\s*=\s*(?:([\"'])(.*?)\1|([^\s>]+))",
            match.group("attrs"),
        )
        if target:
            append_candidate(target.group(2) or target.group(3), match.group("body"))
    return links


def extract_structured_job_links(base_url: str, html: str) -> list[LinkCandidate]:
    """Extract schema.org JobPosting records embedded by framework-agnostic sites."""
    results: list[LinkCandidate] = []
    seen: set[str] = set()
    for match in re.finditer(
        r"(?is)<script\b[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", html
    ):
        try:
            payload = json.loads(unescape(match.group(1)).strip())
        except (json.JSONDecodeError, TypeError):
            continue
        for item in _walk_json(payload):
            item_type = item.get("@type")
            types = item_type if isinstance(item_type, list) else [item_type]
            if not any(str(value).lower() == "jobposting" for value in types):
                continue
            title = str(item.get("title") or item.get("name") or "").strip()
            target = str(item.get("url") or item.get("sameAs") or base_url).strip()
            url = remove_fragment(urllib.parse.urljoin(base_url, target))
            if title and url not in seen:
                seen.add(url)
                results.append(LinkCandidate(url=url, title=title[:240]))
    return results


def _walk_json(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_json(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_json(child)


_DYNAMIC_TITLE_KEYS = (
    "title", "name", "jobTitle", "job_title", "jobName", "positionTitle", "position_title",
    "positionName", "postName", "post_name",
)
_DYNAMIC_ID_KEYS = ("id", "jobId", "job_id", "positionId", "position_id", "postId", "post_id", "jobUnionId", "code")
_DYNAMIC_DUTY_KEYS = (
    "description", "jobDescription", "job_description", "jobDesc", "job_desc", "jobDuty", "job_duty",
    "positionDescription", "position_description", "duty", "responsibility", "responsibilities",
    "workContent", "work_content",
)
_DYNAMIC_REQUIREMENT_KEYS = (
    "requirement", "requirements", "jobRequirement", "job_requirement", "jobRequire", "job_require",
    "qualification", "qualifications", "serviceCondition", "service_condition", "workRequire",
    "work_require", "condition", "positionDemand", "position_demand", "Require",
)
_DYNAMIC_LOCATION_KEYS = (
    "location", "city", "workPlace", "work_place", "workplace", "workPlaceList", "work_place_list",
    "workPlaceNameList", "work_place_name_list", "job_location_list", "workCityName", "work_city_name",
    "workCityNameList", "work_city_name_list", "workLocation", "work_location", "workLocations",
    "work_locations", "workLocationDicts", "work_location_dicts", "workCity", "work_city",
    "cityInfo", "city_info", "currentLocation", "current_location", "LocNames", "loc_names",
)
_DYNAMIC_CANDIDATE_KEYS = (
    "recruitTypeName", "recruit_type_name", "recruitLabelName", "recruit_label_name",
    "projectName", "project_name", "positionTypeName", "position_type_name",
    "recruitType", "recruit_type", "jobType", "job_type", "Category", "category",
)
_DYNAMIC_URL_KEYS = (
    "detailUrl", "detail_url", "jobUrl", "job_url", "positionUrl", "position_url",
    "applyUrl", "apply_url", "url", "href", "link",
)


def extract_dynamic_job_records(payload, base_url: str, *, allow_listing: bool = False) -> list[dict]:
    """Recognize job-shaped objects in public SPA JSON without site-specific rules."""
    records: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for item in _walk_json(payload):
        field_names = " ".join(str(key).lower() for key in item)
        if not re.search(r"job|position|require|qualif|duty|responsib|work[_ ]?(?:place|city|location)", field_names):
            continue
        title = _first_dynamic_text(item, _DYNAMIC_TITLE_KEYS)
        job_id = _first_dynamic_text(item, _DYNAMIC_ID_KEYS)
        duty = _first_dynamic_text(item, _DYNAMIC_DUTY_KEYS)
        requirement = _first_dynamic_text(item, _DYNAMIC_REQUIREMENT_KEYS)
        location = normalize_job_location(_first_dynamic_text(item, _DYNAMIC_LOCATION_KEYS))
        candidate_type = _dynamic_candidate_type(item, base_url, title)
        detail_url = _first_dynamic_text(item, _DYNAMIC_URL_KEYS)
        if not title or not job_id or len(title) > 180:
            continue
        detail = normalize_space(f"{duty} {requirement}")
        if len(detail) < 60 and not allow_listing:
            continue
        key = (job_id, title)
        if key in seen:
            continue
        seen.add(key)
        text = "\n".join(part for part in (
            title, f"职位 ID：{job_id}", f"工作地点：{location}" if location else "",
            f"招聘类型：{candidate_type}" if candidate_type else "",
            "岗位职责：" if duty else "", duty, "任职要求：" if requirement else "", requirement,
        ) if part)
        records.append({
            "job_id": job_id[:160], "title": title, "text": text[:20_000], "page_url": base_url,
            "detail_url": urllib.parse.urljoin(base_url, detail_url) if detail_url else None,
        })
    return records


def enrich_dynamic_records_from_html(html: str, records: list[dict]) -> list[dict]:
    """Add card-only location/type fields to API records before result capping.

    Some public APIs return the JD and id while the rendered card contains its
    city and internship/campus label.  Joining them by the genuine job id keeps
    selection accurate without inventing a detail URL.
    """
    if not html or not records:
        return records
    card_facts: dict[str, tuple[str, str]] = {}
    for match in re.finditer(r"(?is)<a\b(?P<attrs>[^>]*)>(?P<body>.*?)</a>", html):
        attrs = match.group("attrs")
        id_match = re.search(r"\bdata-id=[\"']([^\"']+)[\"']", attrs, re.I)
        if not id_match:
            id_match = re.search(r"/(?:position|positions)/([^/\"'?]+)/detail", attrs, re.I)
        if not id_match:
            continue
        subtitle = re.search(
            r"(?is)<div\b[^>]*class=[\"'][^\"']*(?:subTitle|subtitle)[^\"']*[\"'][^>]*>(.*?)</div>",
            match.group("body"),
        )
        if not subtitle:
            continue
        values = [normalize_space(unescape(strip_tags(value))) for value in re.findall(
            r"(?is)<span\b[^>]*>(.*?)</span>", subtitle.group(1)
        )]
        values = [value for value in values if value]
        card_facts[id_match.group(1)] = (values[0] if values else "", values[1] if len(values) > 1 else "")
    enriched: list[dict] = []
    for record in records:
        copy = dict(record)
        location, candidate_type = card_facts.get(str(record.get("job_id") or ""), ("", ""))
        additions = []
        if location and "工作地点：" not in str(copy.get("text") or ""):
            additions.append(f"工作地点：{location}")
        if candidate_type and candidate_type not in str(copy.get("text") or ""):
            additions.append(f"招聘类型：{candidate_type}")
        if additions:
            copy["text"] = "\n".join([str(copy.get("text") or ""), *additions])[:20_000]
        enriched.append(copy)
    return enriched


def dynamic_record_fit_score(
    record: dict, roles: list[str], city: str | None = None,
    cities: list[str] | None = None, candidate_types: list[str] | None = None,
) -> int:
    text = normalize_space(f"{record.get('title', '')} {record.get('text', '')}").lower()
    wanted_cities = [str(value).strip() for value in [*(cities or []), city or ""] if str(value).strip()]
    wanted_types = " ".join(str(value) for value in candidate_types or [])
    score = 0
    title = str(record.get("title") or "")
    if any(title_matches_role(title, role) for role in roles):
        score += 150
    elif any(_title_matches_keyword(title, role) for role in roles):
        score += 40
    if wanted_cities:
        if any(value.lower() in text for value in wanted_cities):
            score += 80
        elif "工作地点：" in text:
            score -= 40
    if "实习" in wanted_types and ("实习" in text or "intern" in text):
        score += 60
    if any(token in wanted_types for token in ("校招", "应届")) and any(
        token in text for token in ("校招", "应届", "校园招聘", "届毕业")
    ):
        score += 45
    if any(token in wanted_types for token in ("校招", "应届", "实习")) and any(
        token in text for token in ("社会招聘", "社招", "experienced")
    ):
        score -= 70
    return score


def dynamic_record_in_scope(
    record: dict, cities: list[str] | None = None, candidate_types: list[str] | None = None,
    target_roles: list[str] | None = None,
) -> bool:
    """Apply only explicit acquisition filters; unknown fields remain collectable."""
    text = normalize_space(f"{record.get('text', '')} {record.get('page_url', '')}").lower()
    if _is_technical_direction(target_roles or []) and _is_non_technical_title(str(record.get("title") or "")):
        return False
    wanted_cities = [str(value).strip().lower() for value in cities or [] if str(value).strip()]
    location = labelled_city(str(record.get("text") or ""))
    if wanted_cities and location:
        location = location.lower()
        if not any(city in location for city in wanted_cities):
            return False
    wanted_types = " ".join(str(value) for value in candidate_types or [])
    student_only = any(token in wanted_types for token in ("校招", "应届", "实习")) and "社招" not in wanted_types
    if student_only:
        if labelled_type(text) in {"社会招聘", "社招"}:
            return False
        student_signal = any(token in text for token in ("实习", "校招", "应届", "校园招聘", "/campus/", "届毕业"))
        social_signal = any(token in text for token in (
            "社会招聘", "社招", "/experienced/", "/social/", "/off-campus",
        ))
        if social_signal and not student_signal:
            return False
    return True


def _first_dynamic_text(item: dict, names: tuple[str, ...]) -> str:
    lowered = {str(key).lower(): value for key, value in item.items()}
    for name in names:
        value = lowered.get(name.lower())
        text = _dynamic_value_text(value)
        if text:
            return text
    return ""


def _dynamic_value_text(value) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (str, int, float)):
        return normalize_space(unescape(strip_tags(str(value))))
    if isinstance(value, list):
        parts = [_dynamic_value_text(child) for child in value[:20]]
        return "、".join(dict.fromkeys(part for part in parts if part))
    if isinstance(value, dict):
        for key in ("name", "title", "label", "value", "city", "location"):
            if key in value:
                return _dynamic_value_text(value[key])
    return ""


_ENGLISH_CITY_ALIASES = {
    "peking": "北京", "beijing": "北京", "shanghai": "上海", "shenzhen": "深圳",
    "guangzhou": "广州", "hangzhou": "杭州", "chengdu": "成都", "nanjing": "南京",
    "wuhan": "武汉", "xian": "西安", "xi'an": "西安", "suzhou": "苏州",
}


def normalize_job_location(value: str) -> str:
    """Keep the official value while making common English city values filterable in Chinese."""
    normalized = normalize_space(value)
    if not normalized:
        return ""
    additions = [city for alias, city in _ENGLISH_CITY_ALIASES.items()
                 if re.search(rf"(?i)(?<![a-z]){re.escape(alias)}(?![a-z])", normalized) and city not in normalized]
    return "、".join([normalized, *dict.fromkeys(additions)])


def _dynamic_candidate_type(item: dict, base_url: str, title: str) -> str:
    value = _first_dynamic_text(item, _DYNAMIC_CANDIDATE_KEYS)
    text = normalize_space(f"{title} {value} {base_url}").lower()
    if "实习" in text or "intern" in text or "type=0" in text:
        return "实习"
    if any(token in text for token in ("校园招聘", "校招", "应届", "graduate", "/campus/", "type=3")):
        return "校园招聘"
    if any(token in text for token in ("社会招聘", "社招", "social", "experienced")):
        return "社会招聘"
    return value if value and not value.isdigit() else ""


def dynamic_record_url(page_url: str, job_id: str, detail_url: str | None = None) -> str | None:
    """Return a genuine company URL; never expose a synthetic fragment as a detail link."""
    if detail_url:
        candidate = urllib.parse.urljoin(page_url, detail_url)
        if allowed_company_url(page_url, candidate):
            return candidate
    parsed = urllib.parse.urlparse(page_url)
    host = (parsed.hostname or "").lower()
    encoded_id = urllib.parse.quote(str(job_id), safe="")
    if host == "jobs.bytedance.com":
        channel = "campus" if parsed.path.startswith("/campus/") else "experienced"
        return f"https://jobs.bytedance.com/{channel}/position/{encoded_id}/detail"
    if host == "hr.xiaomi.com":
        return f"https://hr.xiaomi.com/job/view/{encoded_id}"
    if host == "xiaomi.jobs.f.mioffice.cn":
        channel = "internship" if parsed.path.startswith("/internship") else "campus"
        return f"https://xiaomi.jobs.f.mioffice.cn/{channel}/position/{encoded_id}/detail"
    if host == "zhaopin.kuaishou.cn":
        return f"https://zhaopin.kuaishou.cn/recruit/e/#/official/social/job-info/{encoded_id}"
    if host == "campus.kuaishou.cn":
        return f"https://campus.kuaishou.cn/recruit/campus/e/#/campus/job-info/{encoded_id}"
    if host == "jobs.bilibili.com":
        channel = "campus" if parsed.path.startswith("/campus") else "social"
        return f"https://jobs.bilibili.com/{channel}/positions/{encoded_id}"
    if host == "talent.antgroup.com":
        channel = "campus-position" if parsed.path.startswith("/campus") else "off-campus-position"
        return f"https://talent.antgroup.com/{channel}?positionId={encoded_id}"
    if host == "career.huawei.com":
        return (
            "https://career.huawei.com/reccampportal/portal5/"
            f"social-recruitment-detail.html?dataSource=1&jobId={encoded_id}"
        )
    return None


def preferred_search_urls(start_urls: list[str], keywords: list[str], candidate_types=None) -> list[str]:
    """Turn known company landing pages into their public job-list search entry."""
    keyword = next((value for value in keywords if value.strip()), "")
    candidate_text = " ".join(str(value) for value in candidate_types or [])
    student_search = any(token in candidate_text for token in ("校招", "应届", "实习")) and "社招" not in candidate_text
    resolved: list[str] = []
    for start_url in start_urls:
        parsed = urllib.parse.urlparse(start_url)
        host = (parsed.hostname or "").lower()
        company = PORTAL_COMPANY.get(host)
        if company in INTERNSHIP_PORTALS and start_url in (PORTALS[company], INTERNSHIP_PORTALS[company]):
            # Also route old saved internship URLs to the campus list for graduate searches.
            if any(token in candidate_text for token in ("校招", "应届", "校园", "campus", "graduate")):
                resolved.append(PORTALS[company])
            elif "实习" not in candidate_text:
                resolved.append(start_url)
            if "实习" in candidate_text:
                resolved.append(INTERNSHIP_PORTALS[company])
        elif host == "careers.tencent.com" and student_search:
            resolved.append("https://join.qq.com/")
        elif host == "join.qq.com" and student_search:
            resolved.append("https://join.qq.com/")
        elif host == "jobs.bytedance.com" and "/position" not in parsed.path:
            query = urllib.parse.urlencode({"keywords": keyword}) if keyword else ""
            channel = "campus" if student_search else "experienced"
            resolved.append(f"https://jobs.bytedance.com/{channel}/position" + (f"?{query}" if query else ""))
        elif host == "talent.alibaba.com" and "/position-list" not in parsed.path:
            query = urllib.parse.urlencode({"search": keyword}) if keyword else ""
            resolved.append("https://talent.alibaba.com/off-campus/position-list" + (f"?{query}" if query else ""))
        elif host == "talent.antgroup.com" and student_search:
            resolved.append("https://talent.antgroup.com/campus-full-list")
        elif host == "talent.antgroup.com" and parsed.path.rstrip("/") in {"", "/home", "/off-campus-home"}:
            query = urllib.parse.urlencode({"search": keyword}) if keyword else ""
            resolved.append("https://talent.antgroup.com/off-campus" + (f"?{query}" if query else ""))
        elif host == "jobs.bilibili.com" and student_search:
            types = []
            if "实习" in candidate_text:
                types.append("0")
            if any(token in candidate_text for token in ("校招", "应届")):
                types.append("3")
            resolved.extend(f"https://jobs.bilibili.com/campus/positions?type={value}" for value in (types or ["3"]))
        elif host == "jobs.bilibili.com" and not parsed.path.startswith("/social/positions"):
            query = urllib.parse.urlencode({"type": keyword}) if keyword else ""
            resolved.append("https://jobs.bilibili.com/social/positions" + (f"?{query}" if query else ""))
        elif host == "job.xiaohongshu.com" and not parsed.path.startswith("/social/position"):
            query = urllib.parse.urlencode({"positionName": keyword}) if keyword else ""
            resolved.append("https://job.xiaohongshu.com/social/position" + (f"?{query}" if query else ""))
        elif host in {"zhaopin.kuaishou.cn", "campus.kuaishou.cn"} and student_search:
            resolved.append("https://campus.kuaishou.cn/recruit/campus/e/#/campus/jobs/")
        elif host in {"hr.xiaomi.com", "xiaomi.jobs.f.mioffice.cn"} and student_search:
            if "实习" in candidate_text:
                resolved.append("https://xiaomi.jobs.f.mioffice.cn/internship/")
            if any(token in candidate_text for token in ("校招", "应届")):
                resolved.append("https://xiaomi.jobs.f.mioffice.cn/campus/")
        elif host == "hr.xiaomi.com" and parsed.path.rstrip("/") == "/job":
            resolved.append("https://hr.xiaomi.com/website/opportunities.html")
        elif host in {"career.vivo.com", "hr-campus.vivo.com"} and student_search:
            resolved.append("https://hr-campus.vivo.com/")
        else:
            resolved.append(start_url)
    return list(dict.fromkeys(resolved))


def dynamic_record_matches(record: dict, keywords: list[str]) -> bool:
    haystack = normalize_space(f"{record.get('title', '')} {record.get('text', '')}").lower()
    meaningful = [keyword.lower() for keyword in keywords if len(keyword.strip()) >= 2]
    return not meaningful or any(
        title_matches_role(str(record.get("title") or ""), keyword) or contains_term(haystack, keyword)
        for keyword in meaningful
    )


def _split_vivo_job_desc(value: str) -> tuple[str, str]:
    parts = re.split(r"(?:能力要求|任职要求)\s*[：:]", value, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return value.strip(), ""


def remove_fragment(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    return url if parsed.fragment.startswith(("/", "!/")) else urllib.parse.urlunparse(parsed._replace(fragment=""))


def same_origin(left: str, right: str) -> bool:
    left_parsed = urllib.parse.urlparse(left)
    right_parsed = urllib.parse.urlparse(right)
    return left_parsed.scheme in {"http", "https"} and left_parsed.netloc == right_parsed.netloc


def allowed_company_url(start_url: str, candidate_url: str) -> bool:
    """Allow the entry host plus clearly named career subdomains of its company domain."""
    start = urllib.parse.urlparse(start_url)
    candidate = urllib.parse.urlparse(candidate_url)
    start_host = (start.hostname or "").lower().strip(".")
    candidate_host = (candidate.hostname or "").lower().strip(".")
    if candidate.scheme not in {"http", "https"} or not start_host or not candidate_host:
        return False
    if start_host == candidate_host:
        return True
    if candidate_host in PORTAL_COMPANY or start_host in PORTAL_COMPANY:
        return candidate.scheme == "https" and ENTRY_HOSTS.get(start_host) == PORTAL_COMPANY.get(candidate_host, "")
    if registrable_domain(start_host) != registrable_domain(candidate_host):
        return False
    changed_labels = set(candidate_host.split(".")) - set(start_host.split("."))
    return any(
        token in label
        for label in changed_labels
        for token in ("job", "career", "talent", "recruit", "hire", "hr", "zhaopin")
    )


def registrable_domain(host: str) -> str:
    labels = host.lower().strip(".").split(".")
    if len(labels) <= 2:
        return ".".join(labels)
    multi_part_suffixes = {"com.cn", "net.cn", "org.cn", "com.hk", "com.au", "co.uk", "co.jp", "co.kr"}
    suffix = ".".join(labels[-2:])
    return ".".join(labels[-3:] if suffix in multi_part_suffixes else labels[-2:])


def normalize_keywords(values: list[str]) -> list[str]:
    keywords = [value.strip().lower() for value in values if value and value.strip()]
    return keywords or DEFAULT_JOB_KEYWORDS


def looks_like_job_link(url: str, title: str, keywords: list[str]) -> bool:
    haystack = f"{url} {title}".lower()
    parsed_path = urllib.parse.urlparse(url).path.lower()
    parsed = urllib.parse.urlparse(url)
    query_keys = {key.lower() for key in urllib.parse.parse_qs(parsed.query)}
    path_parts = [part for part in parsed_path.split("/") if part]
    detail_path_signal = bool(re.search(
        r"/(?:jobs?|positions?|vacancies|openings?|jobdetail|job-detail|details?)/(?:detail/)?[^/?]+"
        r"|/social/p/\d+", parsed_path
    )) and not parsed_path.endswith("/locationpicker")
    opaque_detail_signal = bool(
        len(path_parts) >= 2
        and re.search(r"(?:\d{5,}|[0-9a-f]{8,})$", path_parts[-1], re.IGNORECASE)
        and any(token in parsed_path for token in ("job", "position", "career", "recruit", "detail"))
    )
    id_query_signal = bool(query_keys & {"jobid", "job_id", "postid", "post_id", "positionid", "position_id", "jobunionid"})
    if _looks_like_listing_url(url) and not id_query_signal:
        return False
    default_signal = any(keyword.lower() in haystack for keyword in ("position", "vacancy", "opening", "recruit", "hire", "招聘", "职位", "岗位", "校招", "社招", "实习"))
    default_terms = {keyword.lower() for keyword in DEFAULT_JOB_KEYWORDS}
    specific_keywords = [keyword for keyword in keywords if keyword not in default_terms]
    user_signal = any(
        contains_term(haystack, keyword) or _title_matches_keyword(title, keyword)
        for keyword in specific_keywords
    )
    title_text = normalize_space(title).lower()
    meaningful_title = bool(title_text and title_text not in GENERIC_LINK_TITLES and len(title_text) <= 120)
    # Career landing/navigation links often contain “招聘 / career” but are
    # not job records. Keep a link only when it looks like a detail URL, or its
    # label also matches the requested role/skill.
    detail_signal = detail_path_signal or opaque_detail_signal or id_query_signal
    return (
        (detail_signal and meaningful_title and (not specific_keywords or user_signal))
        or (default_signal and user_signal and meaningful_title)
    )


def looks_like_career_navigation(url: str, title: str) -> bool:
    haystack = f"{url} {title}".lower()
    return any(keyword.lower() in haystack for keyword in DEFAULT_JOB_KEYWORDS)


def validate_job_detail(result: RawFetchResult, ref: SourceRef) -> None:
    """Reject navigation/error pages so they cannot become durable fake jobs."""
    text = normalize_space(result.text)
    lowered = text.lower()
    title = normalize_space(result.title or ref.title or "")
    error_signal = any(token in lowered for token in (
        "page not found", "页面不存在", "职位已下线", "职位已关闭", "职位停止招聘",
        "job not found", "job has been filled", "position has been filled",
        "job you are trying to apply for has been filled", "no longer accepting applications",
    ))
    if error_signal or not title or not has_verifiable_job_content(text):
        raise ValueError("official page did not contain a verifiable job description")


def has_verifiable_job_content(text: str) -> bool:
    normalized = normalize_space(text)
    lowered = normalized.lower()
    if len(normalized) < 80:
        return False
    chinese_sections = (
        "岗位职责", "工作职责", "职位描述", "工作内容", "任职要求", "岗位要求", "任职资格",
    )
    if any(signal in normalized for signal in chinese_sections):
        return True
    duty_signal = any(signal in lowered for signal in (
        "responsibilities", "job description", "what you'll do", "what you will do",
    ))
    requirement_signal = any(signal in lowered for signal in (
        "qualifications", "requirements", "who you are", "what we're looking for", "what we are looking for",
    ))
    if duty_signal and requirement_signal:
        return True
    multilingual_sections = (
        (("responsabilidades",), ("requisitos", "qualificações", "qualificacoes")),
        (("responsabilités", "responsabilites", "missions"), ("qualifications", "exigences", "compétences", "competences")),
        (("aufgaben", "verantwortlichkeiten"), ("qualifikationen", "anforderungen", "ihr profil")),
    )
    if any(
        any(duty in lowered for duty in duties) and any(requirement in lowered for requirement in requirements)
        for duties, requirements in multilingual_sections
    ):
        return True
    # Several official SPA cards omit section headings but include a stable
    # position identifier followed by a substantial description.
    return (
        len(normalized) >= 140
        and bool(re.search(r"(?:职位\s*ID|job\s*id)\s*[:：]", normalized, re.IGNORECASE))
        and bool(re.search(r"(?:^|\s)1[、.)]", normalized))
    )


def _job_title_from_card(text: str) -> str:
    for marker in (
        " 北京市", " 上海市", " 深圳市", " 广州市", " 杭州市", " 成都市",
        " 北京 ", " 上海 ", " 深圳 ", " 广州 ", " 杭州 ", " 成都 ", " 职位 ID", " Job ID",
    ):
        if marker in text:
            return text.split(marker, 1)[0].strip()[:240]
    return text[:120]


def _official_job_fetch_result(
    *, company: str, title: str, city: str, experience: str, duty: str,
    requirement: str, source_url: str, metadata: dict, candidate_type: str = "",
) -> RawFetchResult:
    text = "\n".join(part for part in (
        title, f"公司：{company}", f"工作地点：{city}" if city else "",
        f"招聘类型：{candidate_type}" if candidate_type else "",
        f"工作经验：{experience}" if experience else "", "岗位职责：", duty,
        "任职要求：", requirement,
    ) if part)
    return RawFetchResult(
        title=title, text=text, source_url=source_url, source_type="company_career",
        item_type="job_post", metadata={**metadata, "company": company, "official_job": True},
        raw_content=json.dumps({"title": title, "text": text}, ensure_ascii=False),
        raw_content_type="application/json",
    )


def _title_matches_keyword(title: str, keyword: str) -> bool:
    title_text = title.strip().lower()
    keyword_text = keyword.strip().lower()
    if not keyword_text:
        return True
    if title_matches_role(title_text, keyword_text):
        return True
    if "后端" in keyword_text and any(contains_term(title_text, token) for token in (
        "后端", "后台", "服务端", "全栈", "java", "golang", "python", "node.js", "server",
    )) and any(token in title_text for token in ("开发", "研发", "工程师", "架构", "developer", "engineer")):
        return True
    if "software" in keyword_text:
        if any(token in title_text for token in ("software", "developer")):
            return True
        conflicting_domains = ("electrical", "mechanical", "hardware", "civil", "construction")
        if "engineering" in title_text and not any(token in title_text for token in conflicting_domains):
            return True
    shortened_terms = []
    for suffix in ("开发工程师", "工程师", "开发", "实习生", "专家", "经理"):
        shortened = keyword_text.removesuffix(suffix).strip()
        if len(shortened) >= 2:
            shortened_terms.append(shortened)
    role_signal = any(token in title_text for token in (
        "开发", "研发", "工程师", "架构", "实习生", "专家", "developer", "engineer",
    ))
    return role_signal and any(contains_term(title_text, term) for term in dict.fromkeys(shortened_terms))


def _dedupe_text(values) -> list[str]:
    return list(dict.fromkeys(str(value).strip() for value in values or [] if str(value).strip()))


def _baidu_recruit_types(candidate_types) -> list[str]:
    text = " ".join(str(value) for value in candidate_types or [])
    result = []
    if not text or "社招" in text:
        result.append("SOCIAL")
    if any(token in text for token in ("校招", "应届")):
        result.append("GRADUATE")
    if "实习" in text:
        result.append("INTERN")
    return result or ["SOCIAL"]


def _extract_baidu_initial_data(html: str) -> dict:
    marker = "window.__INITIAL_DATA__ ="
    if marker not in html:
        return {}
    source = html.split(marker, 1)[1].replace(":undefined", ":null")
    try:
        value, _ = json.JSONDecoder().raw_decode(source)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _rank_official_results(
    results: list[SearchResult], roles: list[str], limit: int,
    cities: list[str] | None = None, candidate_types: list[str] | None = None,
) -> list[SearchResult]:
    wanted_types = " ".join(str(value) for value in candidate_types or [])
    student_only = any(token in wanted_types for token in ("校招", "应届", "实习")) and "社招" not in wanted_types

    def score(result: SearchResult) -> tuple[float, str]:
        title = result.title.lower()
        text = normalize_space(f"{result.title} {result.snippet}").lower()
        value = 0.0
        for index, role in enumerate(roles):
            role_text = role.lower().strip()
            if role_text and title_matches_role(title, role_text):
                value = max(value, 160 - index * 6)
            elif _title_matches_keyword(title, role_text):
                value = max(value, 78 - index * 6)
        if any(token in title for token in ("产品经理", "运营", "销售", "设计师")):
            value -= 45
        if cities and any(str(city).lower() in text for city in cities if str(city).strip()):
            value += 70
        if "实习" in wanted_types and any(token in text for token in ("实习", "intern")):
            value += 55
        if any(token in wanted_types for token in ("校招", "应届")) and any(
            token in text for token in ("校招", "应届", "校园招聘", "graduate", "campus", "届毕业")
        ):
            value += 45
        if student_only and any(token in text for token in ("社会招聘", "社招", "experienced", "年以上")):
            value -= 60
        return value, result.title

    unique: dict[str, SearchResult] = {}
    for result in results:
        if _official_result_in_scope(result, cities, candidate_types, roles):
            unique.setdefault(result.url, result)
    return sorted(unique.values(), key=score, reverse=True)[:limit]


_COMMON_JOB_CITIES = (
    "北京", "上海", "深圳", "广州", "杭州", "成都", "南京", "武汉", "西安", "苏州",
    "长沙", "厦门", "重庆", "天津", "郑州", "合肥", "青岛", "大连", "珠海", "东莞",
)


def _official_result_in_scope(
    result: SearchResult, cities: list[str] | None, candidate_types: list[str] | None,
    target_roles: list[str] | None = None,
) -> bool:
    text = normalize_space(f"{result.title} {result.snippet} {result.url}").lower()
    if _is_technical_direction(target_roles or []) and _is_non_technical_title(result.title):
        return False
    wanted_cities = [str(city).strip().lower() for city in cities or [] if str(city).strip()]
    mentioned_cities = [city for city in _COMMON_JOB_CITIES if city.lower() in text]
    if wanted_cities and mentioned_cities and not any(city in text for city in wanted_cities):
        return False
    wanted_types = " ".join(str(value) for value in candidate_types or [])
    student_only = any(token in wanted_types for token in ("校招", "应届", "实习")) and "社招" not in wanted_types
    if student_only:
        student_signal = any(token in text for token in (
            "实习", "校招", "应届", "校园招聘", "graduate", "campus", "intern", "届毕业",
        ))
        social_signal = any(token in text for token in (
            "社会招聘", "社招", "experienced", "off-campus", "年以上",
        ))
        host = (urllib.parse.urlparse(result.url).hostname or "").lower()
        social_adapter_hosts = {
            "careers.tencent.com", "zhaopin.meituan.com", "talent.antgroup.com",
            "talent.didiglobal.com", "career.vivo.com",
        }
        if host in social_adapter_hosts and not student_signal:
            return False
        if social_signal and not student_signal:
            return False
    return True


def _is_technical_direction(roles: list[str]) -> bool:
    text = " ".join(roles).lower()
    return any(token in text for token in (
        "开发", "研发", "后端", "前端", "全栈", "算法", "测试", "数据", "软件", "工程师",
        "java", "python", "golang", "agent", "大模型",
    ))


def _is_non_technical_title(title: str) -> bool:
    normalized = normalize_space(title).lower()
    return any(token in normalized for token in (
        "产品经理", "运营", "销售", "市场", "商务", "人力资源", "招聘", "财务", "法务", "采购", "客服",
    ))


def _looks_like_dynamic_app(html: str) -> bool:
    lowered = html.lower()
    app_root = any(token in lowered for token in ('id="app"', "id='app'", 'id="root"', "id='root'"))
    return app_root and lowered.count("<script") >= 2


def _looks_like_listing_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    path = parsed.path.lower().rstrip("/")
    query_keys = {key.lower() for key in urllib.parse.parse_qs(parsed.query)}
    return (
        bool(re.search(r"/(?:jobs?|positions?|vacancies|openings)(?:/list)?$", path))
        or bool(re.search(r"/(?:job-list|search|search-results|social-recruitment)(?:\.html)?$", path))
        or bool(query_keys & {"search", "query", "keyword", "keywords", "base_query"})
    )
