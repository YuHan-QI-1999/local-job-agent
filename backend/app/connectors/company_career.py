from __future__ import annotations

import re
import urllib.parse
import urllib.request
import time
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
            queue: list[tuple[str, int]] = [(start_url, 0)]
            crawled: set[str] = set()
            while queue and len(crawled) < max_pages:
                page_url, depth = queue.pop(0)
                if page_url in crawled or not same_origin(start_url, page_url):
                    continue
                html = self.fetch_html(page_url)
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
        result = await UrlConnector().fetch(ref)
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

    def fetch_html(self, url: str) -> str:
        validate_public_http_url(url)
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "LocalJobAgent/0.1 (+limited company career discovery)"},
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
    return detail_path_signal or default_signal or user_signal


def looks_like_career_navigation(url: str, title: str) -> bool:
    haystack = f"{url} {title}".lower()
    return any(keyword.lower() in haystack for keyword in DEFAULT_JOB_KEYWORDS)
