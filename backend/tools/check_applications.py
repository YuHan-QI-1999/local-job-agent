"""Reproduce the anonymous application audit with a local JSON manifest."""
import argparse
import asyncio
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from app.jobs.application_links import vacancy_id, verify


async def run(sample, output):
    output.mkdir(parents=True, exist_ok=True)
    slots = asyncio.Semaphore(2)
    locks = {}

    async def check(number, row):
        job = SimpleNamespace(**row, external_job_id=vacancy_id(row["source_url"]))
        async with locks.setdefault(urlsplit(job.source_url).hostname, asyncio.Lock()), slots:
            result = await verify(job, output / f"{number:02}.png")
            report = dict(row, **asdict(result), checked_at=datetime.now(timezone.utc).isoformat())
            (output / f"{number:02}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
            print(number, job.title[:25], result.status, result.clicked, flush=True)
            await asyncio.sleep(1)
    await asyncio.gather(*(check(i, row) for i, row in enumerate(json.loads(sample.read_text()))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("sample", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    asyncio.run(run(args.sample, args.output))
