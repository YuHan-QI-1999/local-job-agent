from __future__ import annotations

import json
import re
import urllib.parse
import urllib.error
import urllib.request
import time
import subprocess
import tempfile
from pathlib import Path
from html import unescape

from app.connectors.base import RawFetchResult, SearchQuery, SearchResult, SourceConnector, SourceRef
from app.connectors.url import UrlConnector, guess_title, normalize_space, strip_tags
from app.connectors.http_safety import read_bounded, validate_public_http_url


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
    "招聘",
    "职位",
    "岗位",
    "校招",
    "社招",
    "实习",
]


class CompanyCareerConnector(SourceConnector):
    name = "company_career"
    source_type = "company_career"
    risk_level = "limited_public_pages"

    async def search(self, query: SearchQuery) -> list[SearchResult]:
        start_urls = query.filters.get("start_urls") or []
        max_pages = int(query.filters.get("max_pages", 20))
        max_results = int(query.filters.get("max_results", max_pages))
        max_depth = int(query.filters.get("max_depth", 2))
        rate_limit_seconds = max(0.2, float(query.filters.get("rate_limit_seconds", 1.0)))
        keywords = normalize_keywords([query.keyword, *query.filters.get("keywords", [])])
        results: list[SearchResult] = []
        seen: set[str] = set()
        for start_url in start_urls:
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
                if page_url in crawled or not same_origin(start_url, page_url):
                    continue
                try:
                    html = self.fetch_html(page_url)
                except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
                    html = self.fetch_rendered_html(page_url)
                    if not html:
                        raise
                if _looks_like_dynamic_app(html):
                    static_links = extract_links(page_url, html)
                    if not any(looks_like_job_link(link.url, link.title, keywords) for link in static_links):
                        html = self.fetch_rendered_html(page_url) or html
                crawled.add(page_url)
                for link in extract_links(page_url, html):
                    if link.url in seen:
                        continue
                    if not same_origin(start_url, link.url):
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
        api_result = self.fetch_official_api(ref.url)
        if api_result is not None:
            return api_result
        result = await UrlConnector().fetch(ref)
        if len(result.text.strip()) < 240:
            rendered = self.fetch_rendered_html(ref.url)
            rendered_text = normalize_space(unescape(strip_tags(rendered))) if rendered else ""
            if len(rendered_text) > len(result.text):
                return RawFetchResult(
                    title=ref.title or guess_title(rendered), text=rendered_text,
                    source_url=ref.url, source_type=self.source_type, item_type="job_post",
                    metadata={"connector": self.name, "rendered_browser": True},
                    raw_content=rendered, raw_content_type="text/html",
                )
        return RawFetchResult(
            title=result.title,
            text=result.text,
            source_url=result.source_url,
            source_type=self.source_type,
            item_type=str(ref.metadata.get("item_type", "job_post")),
            metadata={**result.metadata, "connector": self.name},
            raw_content=result.raw_content,
            raw_content_type=result.raw_content_type,
        )

    def search_official_api(self, start_url: str, query: SearchQuery, max_results: int) -> list[SearchResult] | None:
        host = (urllib.parse.urlparse(start_url).hostname or "").lower()
        keywords = [str(value).strip() for value in query.filters.get("keywords", []) if str(value).strip()]
        keyword = keywords[0] if keywords else query.keyword.strip()
        # A few intent-bearing role queries are enough; skills belong in ranking,
        # not in expensive full-site searches.
        roles = (_dedupe_text([*query.filters.get("roles", []), keyword]) or [keyword])[:4]
        candidate_limit = max(30, max_results * 8)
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
            return _rank_official_results(results, roles, max_results)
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
                        snippet=" ".join(str(item.get(key) or "") for key in ("jobDuty", "jobRequirement")),
                        metadata={"official_api": "meituan", "company": "美团"},
                    ))
            return _rank_official_results(results, roles, max_results)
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
            return _rank_official_results(results, roles, max_results)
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
        with urllib.request.urlopen(request, timeout=20) as response:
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
            content_type = response.headers.get("content-type", "")
            raw = read_bounded(response)
        encoding = "utf-8"
        match = re.search(r"charset=([\w.-]+)", content_type, re.IGNORECASE)
        if match:
            encoding = match.group(1)
        return raw.decode(encoding, errors="replace")

    def fetch_rendered_html(self, url: str) -> str:
        """Render a public JS career page when its initial HTML has no job links."""
        chrome_candidates = (
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            Path("/usr/bin/google-chrome"), Path("/usr/bin/chromium"),
        )
        chrome = next((path for path in chrome_candidates if path.exists()), None)
        if chrome is None:
            return ""
        with tempfile.TemporaryDirectory(prefix="local-job-agent-chrome-") as profile:
            try:
                completed = subprocess.run(
                    [str(chrome), "--headless=new", "--disable-gpu", "--no-sandbox",
                     "--disable-dev-shm-usage", f"--user-data-dir={profile}",
                     "--virtual-time-budget=10000", "--dump-dom", url],
                    check=False, capture_output=True, text=True, timeout=35,
                )
            except (OSError, subprocess.TimeoutExpired):
                return ""
        return completed.stdout if completed.returncode == 0 else ""


class LinkCandidate:
    def __init__(self, url: str, title: str):
        self.url = url
        self.title = title


def extract_links(base_url: str, html: str) -> list[LinkCandidate]:
    links: list[LinkCandidate] = []
    for match in re.finditer(r"(?is)<a\b[^>]*href=[\"']?([^\"'\s>]+)[\"']?[^>]*>(.*?)</a>", html):
        href = unescape(match.group(1)).strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        url = urllib.parse.urljoin(base_url, href)
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            continue
        title = normalize_space(unescape(strip_tags(match.group(2)))) or guess_title(html) or url
        links.append(LinkCandidate(url=remove_fragment(url), title=title))
    return links


def remove_fragment(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    return urllib.parse.urlunparse(parsed._replace(fragment=""))


def same_origin(left: str, right: str) -> bool:
    left_parsed = urllib.parse.urlparse(left)
    right_parsed = urllib.parse.urlparse(right)
    return left_parsed.scheme in {"http", "https"} and left_parsed.netloc == right_parsed.netloc


def normalize_keywords(values: list[str]) -> list[str]:
    keywords = [value.strip().lower() for value in values if value and value.strip()]
    return keywords or DEFAULT_JOB_KEYWORDS


def looks_like_job_link(url: str, title: str, keywords: list[str]) -> bool:
    haystack = f"{url} {title}".lower()
    parsed_path = urllib.parse.urlparse(url).path.lower()
    detail_path_signal = bool(re.search(r"/(jobs?|positions?|vacancies)/[^/]+", parsed_path))
    default_signal = any(keyword.lower() in haystack for keyword in ("position", "vacancy", "opening", "recruit", "hire", "招聘", "职位", "岗位", "校招", "社招", "实习"))
    user_signal = any(keyword in haystack for keyword in keywords)
    # Career landing/navigation links often contain “招聘 / career” but are
    # not job records. Keep a link only when it looks like a detail URL, or its
    # label also matches the requested role/skill.
    return detail_path_signal or (default_signal and user_signal)


def looks_like_career_navigation(url: str, title: str) -> bool:
    haystack = f"{url} {title}".lower()
    return any(keyword.lower() in haystack for keyword in DEFAULT_JOB_KEYWORDS)


def _official_job_fetch_result(
    *, company: str, title: str, city: str, experience: str, duty: str,
    requirement: str, source_url: str, metadata: dict,
) -> RawFetchResult:
    text = "\n".join(part for part in (
        title, f"公司：{company}", f"工作地点：{city}" if city else "",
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
    if keyword_text in title_text:
        return True
    shortened_terms = []
    for suffix in ("开发工程师", "工程师", "开发", "实习生", "专家", "经理"):
        shortened = keyword_text.removesuffix(suffix).strip()
        if len(shortened) >= 2:
            shortened_terms.append(shortened)
    role_signal = any(token in title_text for token in (
        "开发", "研发", "工程师", "架构", "实习生", "专家", "developer", "engineer",
    ))
    return role_signal and any(term in title_text for term in dict.fromkeys(shortened_terms))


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


def _rank_official_results(results: list[SearchResult], roles: list[str], limit: int) -> list[SearchResult]:
    def score(result: SearchResult) -> tuple[float, str]:
        title = result.title.lower()
        value = 0.0
        for index, role in enumerate(roles):
            role_text = role.lower().strip()
            if role_text and role_text in title:
                value = max(value, 100 - index * 6)
            elif _title_matches_keyword(title, role_text):
                value = max(value, 78 - index * 6)
        if any(token in title for token in ("产品经理", "运营", "销售", "设计师")):
            value -= 45
        return value, result.title

    unique: dict[str, SearchResult] = {}
    for result in results:
        unique.setdefault(result.url, result)
    return sorted(unique.values(), key=score, reverse=True)[:limit]


def _looks_like_dynamic_app(html: str) -> bool:
    lowered = html.lower()
    app_root = any(token in lowered for token in ('id="app"', "id='app'", 'id="root"', "id='root'"))
    return app_root and lowered.count("<script") >= 2
