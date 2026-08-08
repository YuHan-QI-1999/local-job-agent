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
from pathlib import Path
from html import unescape

from app.connectors.base import RawFetchResult, SearchQuery, SearchResult, SourceConnector, SourceRef
from app.connectors.url import UrlConnector, guess_title, html_to_text, normalize_space, strip_tags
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
                if page_url in crawled or not allowed_company_url(start_url, page_url):
                    continue
                try:
                    html = self.fetch_html(page_url)
                except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
                    html, dynamic_records = self.fetch_rendered_page(page_url)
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
                if not has_job_candidate and (
                    _looks_like_dynamic_app(html)
                    or _looks_like_listing_url(page_url)
                    or not has_career_navigation
                ):
                    rendered_html, dynamic_records = self.fetch_rendered_page(page_url)
                    html = rendered_html or html
                crawled.add(page_url)
                for record in dynamic_records:
                    if len(results) >= max_results:
                        return results
                    if not dynamic_record_matches(record, keywords):
                        continue
                    source_page = str(record.get("page_url") or page_url)
                    if not allowed_company_url(start_url, source_page):
                        continue
                    record_url = dynamic_record_url(source_page, record["job_id"])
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

        rendered = self.fetch_rendered_html(ref.url)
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

    def fetch_rendered_page(self, url: str) -> tuple[str, list[dict]]:
        """Render a page and capture job records returned by its public JSON APIs."""
        validate_public_http_url(url)
        with tempfile.TemporaryDirectory(prefix="local-job-agent-career-") as output_dir:
            output_path = Path(output_dir) / "result.json"
            try:
                completed = subprocess.run(
                    [sys.executable, "-m", "app.connectors.career_browser_worker", url, str(output_path)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=65, check=False,
                )
                if completed.returncode == 0 and output_path.exists():
                    payload = json.loads(output_path.read_text(encoding="utf-8"))
                    return str(payload.get("html") or ""), list(payload.get("records") or [])
            except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
                pass
        return self._fetch_rendered_html_chrome(url), []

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
    "duty", "responsibility", "responsibilities", "workContent", "work_content",
)
_DYNAMIC_REQUIREMENT_KEYS = (
    "requirement", "requirements", "jobRequirement", "job_requirement", "jobRequire", "job_require",
    "qualification", "qualifications", "serviceCondition", "service_condition", "workRequire",
    "work_require", "condition",
)
_DYNAMIC_LOCATION_KEYS = (
    "location", "city", "workPlace", "work_place", "workplace", "workPlaceList", "work_place_list",
    "workPlaceNameList", "work_place_name_list", "job_location_list", "workCityName", "work_city_name",
    "workCityNameList", "work_city_name_list",
)


def extract_dynamic_job_records(payload, base_url: str) -> list[dict]:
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
        location = _first_dynamic_text(item, _DYNAMIC_LOCATION_KEYS)
        if not title or not job_id or len(title) > 180:
            continue
        detail = normalize_space(f"{duty} {requirement}")
        if len(detail) < 60:
            continue
        key = (job_id, title)
        if key in seen:
            continue
        seen.add(key)
        text = "\n".join(part for part in (
            title, f"职位 ID：{job_id}", f"工作地点：{location}" if location else "",
            "岗位职责：", duty, "任职要求：", requirement,
        ) if part)
        records.append({"job_id": job_id[:160], "title": title, "text": text[:20_000], "page_url": base_url})
    return records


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


def dynamic_record_url(page_url: str, job_id: str) -> str:
    parsed = urllib.parse.urlparse(page_url)
    fragment = f"official-job-{urllib.parse.quote(str(job_id), safe='')}"
    return urllib.parse.urlunparse(parsed._replace(fragment=fragment))


def dynamic_record_matches(record: dict, keywords: list[str]) -> bool:
    haystack = normalize_space(f"{record.get('title', '')} {record.get('text', '')}").lower()
    meaningful = [keyword.lower() for keyword in keywords if len(keyword.strip()) >= 2]
    return not meaningful or any(keyword in haystack for keyword in meaningful)


def remove_fragment(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    return urllib.parse.urlunparse(parsed._replace(fragment=""))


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
        r"/(?:jobs?|positions?|vacancies|openings?|jobdetail|job-detail|details?)/(?:detail/)?[^/?]+", parsed_path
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
        keyword in haystack or _title_matches_keyword(title, keyword)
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
    for marker in (" 北京 ", " 上海 ", " 深圳 ", " 广州 ", " 杭州 ", " 成都 ", " 职位 ID", " Job ID"):
        if marker in text:
            return text.split(marker, 1)[0].strip()[:240]
    return text[:240]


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
    if "后端" in keyword_text and any(token in title_text for token in (
        "后端", "服务端", "java", "golang", "python", "node.js", "server",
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


def _looks_like_listing_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    path = parsed.path.lower().rstrip("/")
    query_keys = {key.lower() for key in urllib.parse.parse_qs(parsed.query)}
    return (
        bool(re.search(r"/(?:jobs?|positions?|vacancies|openings)(?:/list)?$", path))
        or bool(re.search(r"/(?:job-list|search|search-results|social-recruitment)(?:\.html)?$", path))
        or bool(query_keys & {"search", "query", "keyword", "keywords", "base_query"})
    )
