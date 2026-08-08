from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from app.connectors.company_career import extract_dynamic_job_records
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
        page = await browser.new_page()

        async def inspect_response(response) -> None:
            content_type = (await response.all_headers()).get("content-type", "")
            if "json" not in content_type.lower():
                return
            try:
                payload = await response.json()
            except Exception:
                return
            for record in extract_dynamic_job_records(payload, url):
                key = (record["job_id"], record["title"])
                if key not in seen:
                    seen.add(key)
                    records.append(record)

        def schedule_response(response) -> None:
            task = asyncio.create_task(inspect_response(response))
            pending.add(task)
            task.add_done_callback(pending.discard)

        page.on("response", schedule_response)
        await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        await page.wait_for_timeout(8_000)
        if pending:
            await asyncio.gather(*list(pending), return_exceptions=True)
        html = await page.content()
        await browser.close()
    return {"html": html, "records": records[:100]}


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: career_browser_worker URL OUTPUT_JSON")
    result = asyncio.run(render(sys.argv[1]))
    Path(sys.argv[2]).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
