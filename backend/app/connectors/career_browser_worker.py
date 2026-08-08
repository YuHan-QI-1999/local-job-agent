from __future__ import annotations

import asyncio
import json
import sys
from html import escape
from pathlib import Path

from app.connectors.company_career import allowed_company_url, extract_dynamic_job_records
from app.connectors.http_safety import validate_public_http_url


async def render(url: str) -> dict:
    from playwright.async_api import async_playwright

    validate_public_http_url(url)
    records: list[dict] = []
    seen: set[tuple[str, str]] = set()
    pending: set[asyncio.Task] = set()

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
            try:
                response_page_url = response.frame.page.url
            except Exception:
                response_page_url = url
            for record in extract_dynamic_job_records(payload, response_page_url or url):
                key = (record["job_id"], record["title"])
                if key not in seen:
                    seen.add(key)
                    records.append(record)

        def schedule_response(response) -> None:
            task = asyncio.create_task(inspect_response(response))
            pending.add(task)
            task.add_done_callback(pending.discard)

        context.on("response", schedule_response)
        await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        await page.wait_for_timeout(8_000)
        if pending:
            await asyncio.gather(*list(pending), return_exceptions=True)
        output_page = page
        if not records:
            # Some company-owned landing pages open their actual job list in a
            # new tab only after a semantic “all jobs” action. Follow only a
            # unique, visible intent label; ambiguous controls are left alone.
            action_labels = (
                "查看全部社招岗位", "查看全部社会招聘岗位", "全部社招岗位", "全部社会招聘岗位",
                "查看全部职位", "全部职位", "View all jobs", "Search jobs", "Experienced hires",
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
                    await output_page.wait_for_timeout(8_000)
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
                                await output_page.wait_for_timeout(8_000)
                                if pending:
                                    await asyncio.gather(*list(pending), return_exceptions=True)
                            elif candidate.url != url:
                                del records[record_count_before_click:]
                            break
                        except Exception:
                            continue
                    if output_page is not page or records:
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
        try:
            visible_text = await output_page.locator("body").inner_text(timeout=10_000)
        except Exception:
            visible_text = ""
        if visible_text:
            visible_section = f'<section data-lja-visible-text="1">{escape(visible_text[:200_000])}</section>'
            html = html.replace("</body>", f"{visible_section}</body>", 1)
        await browser.close()
    return {"html": html, "records": records[:100]}


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: career_browser_worker URL OUTPUT_JSON")
    result = asyncio.run(render(sys.argv[1]))
    Path(sys.argv[2]).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
