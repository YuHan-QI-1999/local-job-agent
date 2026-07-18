from __future__ import annotations

import re
import urllib.parse
import urllib.request
from html import unescape

from app.connectors.base import RawFetchResult, SearchQuery, SearchResult, SourceConnector, SourceRef
from app.connectors.url import UrlConnector, guess_title, normalize_space, strip_tags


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
        keywords = normalize_keywords([query.keyword, *query.filters.get("keywords", [])])
        results: list[SearchResult] = []
        seen: set[str] = set()
        for start_url in start_urls:
            html = self.fetch_html(start_url)
            for link in extract_links(start_url, html):
                if link.url in seen:
                    continue
                if not same_origin(start_url, link.url):
                    continue
                if not looks_like_job_link(link.url, link.title, keywords):
                    continue
                seen.add(link.url)
                results.append(
                    SearchResult(
                        title=link.title or link.url,
                        url=link.url,
                        source_type=self.source_type,
                        snippet=link.title,
                        metadata={"start_url": start_url},
                    )
                )
                if len(results) >= max_pages:
                    return results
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
        )

    def fetch_html(self, url: str) -> str:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "LocalJobAgent/0.1 (+limited company career discovery)"},
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            content_type = response.headers.get("content-type", "")
            raw = response.read()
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
    default_signal = any(keyword.lower() in haystack for keyword in DEFAULT_JOB_KEYWORDS)
    user_signal = any(keyword in haystack for keyword in keywords)
    return default_signal or user_signal
