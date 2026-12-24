from __future__ import annotations

import asyncio
import json
import re
import sys
from html import escape
from pathlib import Path
from urllib.parse import urlparse

from app.connectors.company_career import (
    allowed_company_url, dynamic_record_fit_score, dynamic_record_in_scope,
    dynamic_record_matches, extract_dynamic_job_records,
)
from app.connectors.http_safety import validate_public_http_url


async def render(url: str, keywords: list[str] | None = None, options: dict | None = None) -> dict:
    from playwright.async_api import async_playwright

    validate_public_http_url(url)
    records: list[dict] = []
    seen: set[tuple[str, str]] = set()
    pending: set[asyncio.Task] = set()
    options = options or {}
    max_records = min(200, max(1, int(options.get("max_records", 100))))
    wanted_cities = [str(value).strip() for value in options.get("cities", []) if str(value).strip()]

    async with async_playwright() as playwright:
        candidates = (
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            Path("/usr/bin/google-chrome"), Path("/usr/bin/chromium"),
        )
        executable = next((str(path) for path in candidates if path.exists()), None)
        launch_options = {"headless": True, "args": ["--disable-dev-shm-usage", "--no-sandbox"]}
        if executable:
            launch_options["executable_path"] = executable
        browser = await playwright.chromium.launch(**launch_options)
        context = await browser.new_context()
        page = await context.new_page()

        async def inspect_response(response) -> None:
            content_type = (await response.all_headers()).get("content-type", "")
            if "json" not in content_type.lower():
                return
            try:
                payload = await response.json()
            except Exception:
                return
            # Keep the channel selected by the caller. Some SPAs briefly
            # rewrite history to a social landing route while their campus API
            # response is still in flight; using page.url would then generate
            # a social detail link for a genuine internship record.
            response_page_url = url
            response_url = response.url.lower()
            allow_listing = bool(re.search(r"(?:job|position|recruit).*(?:list|query|search)|(?:list|query|search).*(?:job|position)", response_url))
            for record in extract_dynamic_job_records(
                payload, response_page_url or url, allow_listing=allow_listing,
            ):
                key = (record["job_id"], record["title"])
                if key not in seen:
                    seen.add(key)
                    records.append(record)

        def schedule_response(response) -> None:
            task = asyncio.create_task(inspect_response(response))
            pending.add(task)
            task.add_done_callback(pending.discard)

        context.on("response", schedule_response)
        await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        await page.wait_for_timeout(4_000)
        parsed_input = urlparse(url)
        if parsed_input.hostname == "jobs.bilibili.com":
            match = re.search(r"/social/positions/(\d+)", parsed_input.path)
            if match:
                try:
                    detail_response = await context.request.get(
                        f"https://jobs.bilibili.com/api/srs/position/detail/{match.group(1)}",
                        headers={"X-Channel": "social"}, timeout=15_000,
                    )
                    detail_payload = await detail_response.json()
                    for record in extract_dynamic_job_records(detail_payload, url):
                        key = (record["job_id"], record["title"])
                        if key not in seen:
                            seen.add(key)
                            records.append(record)
                except Exception:
                    pass
        if pending:
            await asyncio.gather(*list(pending), return_exceptions=True)
        output_page = page
        if not records and parsed_input.hostname == "talent.alibaba.com":
            try:
                entry = page.get_by_text("进入招聘官网", exact=True).first
                if await entry.is_visible():
                    await entry.click(timeout=5_000)
                    await page.wait_for_timeout(1_000)
                    candidate = context.pages[-1]
                    if allowed_company_url(url, candidate.url):
                        output_page = candidate
                        await output_page.wait_for_load_state("domcontentloaded", timeout=30_000)
                        await output_page.wait_for_timeout(4_000)
                        if pending:
                            await asyncio.gather(*list(pending), return_exceptions=True)
            except Exception:
                pass
        if not records:
            # Some company-owned landing pages open their actual job list in a
            # new tab only after a semantic “all jobs” action. Follow only a
            # unique, visible intent label; ambiguous controls are left alone.
            action_labels = (
                "查看全部社招岗位", "查看全部社会招聘岗位", "全部社招岗位", "全部社会招聘岗位",
                "查看全部职位", "全部职位", "所有职位", "职位搜索", "社会招聘", "社招职位",
                "View all jobs", "Search jobs", "Experienced hires",
            )
            for label in action_labels:
                locator = page.get_by_text(label, exact=True)
                try:
                    if await locator.count() != 1 or not await locator.is_visible():
                        continue
                    record_count_before_click = len(records)
                    await locator.click(timeout=5_000)
                    await page.wait_for_timeout(1_000)
                    pages = context.pages
                    candidate = pages[-1]
                    if candidate.url != url and allowed_company_url(url, candidate.url):
                        output_page = candidate
                        await candidate.wait_for_load_state("domcontentloaded", timeout=30_000)
                    elif candidate.url != url:
                        del records[record_count_before_click:]
                        break
                    await output_page.wait_for_timeout(4_000)
                    if pending:
                        await asyncio.gather(*list(pending), return_exceptions=True)
                    break
                except Exception:
                    continue
            if output_page is page and not records:
                navigation_labels = ("社会招聘", "Social recruitment", "Experienced hires")
                for label in navigation_labels:
                    for role in ("menuitem", "link", "button"):
                        locator = page.get_by_role(role, name=label, exact=True)
                        try:
                            if await locator.count() != 1 or not await locator.is_visible():
                                continue
                            record_count_before_click = len(records)
                            await locator.click(timeout=5_000)
                            await page.wait_for_timeout(1_000)
                            candidate = context.pages[-1]
                            if candidate.url != url and allowed_company_url(url, candidate.url):
                                output_page = candidate
                                await candidate.wait_for_load_state("domcontentloaded", timeout=30_000)
                                await output_page.wait_for_timeout(4_000)
                                if pending:
                                    await asyncio.gather(*list(pending), return_exceptions=True)
                            elif candidate.url != url:
                                del records[record_count_before_click:]
                            break
                        except Exception:
                            continue
                    if output_page is not page or records:
                        break
        keyword = next((str(value).strip() for value in (keywords or []) if str(value).strip()), "")
        if parsed_input.hostname in {"campus.kuaishou.cn", "talent.antgroup.com"} and (
            "campus" in parsed_input.path or "campus" in parsed_input.fragment
        ):
            # These student pages already return the current catalog in one
            # public response. Their visible search control can redirect to a
            # social shell and discard the campus response, so filter locally.
            keyword = ""
        if wanted_cities:
            city_filter = output_page.locator('[data-test="TreeFilterCity"]')
            for city in wanted_cities:
                locator = city_filter.get_by_text(city, exact=True).first
                try:
                    if not await locator.is_visible():
                        continue
                    await locator.click(timeout=3_000)
                    await output_page.wait_for_timeout(3_000)
                    if pending:
                        await asyncio.gather(*list(pending), return_exceptions=True)
                    break
                except Exception:
                    continue
        if keyword:
            placeholders = (
                "搜索职位", "搜索岗位", "请输入职位关键词", "请输入岗位关键词", "职位关键词",
                "输入关键词搜索更多职位", "输入关键字，如",
                "Search jobs", "Search by keyword", "Keywords",
            )
            for placeholder in placeholders:
                locator = output_page.get_by_placeholder(re.compile(re.escape(placeholder), re.I)).first
                try:
                    if not await locator.is_visible():
                        continue
                    await locator.fill(keyword, timeout=3_000)
                    await locator.press("Enter", timeout=3_000)
                    await output_page.wait_for_timeout(4_000)
                    if pending:
                        await asyncio.gather(*list(pending), return_exceptions=True)
                    break
                except Exception:
                    continue
        # Capture successive public list pages until the requested catalog
        # budget is satisfied. Detail pages are still fetched separately and
        # deduplicated by their stable official URL.
        card_html: list[str] = []
        max_list_pages = min(20, max(1, (max_records + 9) // 10))
        for _ in range(max_list_pages):
            try:
                cards = await output_page.locator('a[data-id][href*="/position/"]').evaluate_all(
                    "nodes => nodes.map(node => node.outerHTML)"
                )
                card_html.extend(str(card) for card in cards)
            except Exception:
                pass
            if len(records) >= max_records:
                break
            next_page = output_page.locator(
                'li[title="下一页"]:not(.atsx-pagination-disabled), '
                'button[aria-label="Next"]:not([disabled])'
            ).first
            try:
                if not await next_page.is_visible():
                    break
                previous_count = len(records)
                await next_page.click(timeout=3_000)
                await output_page.wait_for_timeout(2_500)
                if pending:
                    await asyncio.gather(*list(pending), return_exceptions=True)
                if len(records) <= previous_count:
                    break
            except Exception:
                break
        # Preserve accessible names for overlay links whose visible job title
        # lives in a sibling referenced by aria-labelledby.
        await output_page.eval_on_selector_all(
            "a[href][aria-labelledby]",
            """nodes => nodes.forEach(node => {
                if ((node.textContent || '').trim()) return;
                const ids = (node.getAttribute('aria-labelledby') || '').split(/\\s+/).filter(Boolean);
                const text = ids.map(id => document.getElementById(id)?.innerText || '').join(' ').trim();
                if (text) node.setAttribute('data-lja-title', text);
            })""",
        )
        html = await output_page.content()
        if card_html:
            html = html.replace(
                "</body>", f'<section data-lja-collected-cards="1">{"".join(dict.fromkeys(card_html))}</section></body>', 1,
            )
        try:
            visible_text = await output_page.locator("body").inner_text(timeout=10_000)
        except Exception:
            visible_text = ""
        if visible_text:
            visible_section = f'<section data-lja-visible-text="1">{escape(visible_text[:200_000])}</section>'
            html = html.replace("</body>", f"{visible_section}</body>", 1)
        await browser.close()
    selected = prioritize_records(records, keywords or [], wanted_cities, options.get("candidate_types", []), max_records)
    return {"html": html, "records": selected}


def prioritize_records(records, keywords, cities, candidate_types, limit):
    # Initial unfiltered responses can arrive before the search response. Rank
    # both sets before truncating so those first records cannot fill the budget.
    if not (cities or keywords or candidate_types):
        return records[:limit]

    def priority(record):
        return (
            dynamic_record_in_scope(record, cities, candidate_types, keywords),
            dynamic_record_matches(record, keywords),
            dynamic_record_fit_score(record, keywords, cities=cities, candidate_types=candidate_types),
        )

    return sorted(records, key=priority, reverse=True)[:limit]


def main() -> None:
    if len(sys.argv) not in {3, 4, 5}:
        raise SystemExit("usage: career_browser_worker URL OUTPUT_JSON [KEYWORDS_JSON] [OPTIONS_JSON]")
    keywords = json.loads(sys.argv[3]) if len(sys.argv) == 4 else []
    if len(sys.argv) == 5:
        keywords = json.loads(sys.argv[3])
    options = json.loads(sys.argv[4]) if len(sys.argv) == 5 else {}
    result = asyncio.run(render(sys.argv[1], keywords, options))
    Path(sys.argv[2]).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
