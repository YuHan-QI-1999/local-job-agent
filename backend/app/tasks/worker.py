from __future__ import annotations

import argparse
import time

from app.credibility.service import ensure_default_profile
from app.db.init_db import init_db
from app.rag.settings import ensure_default_rag_settings
from app.settings.model_settings import ensure_default_model_settings
from app.tasks.service import recover_unfinished_tasks


def initialize_worker() -> None:
    init_db()
    ensure_default_profile()
    ensure_default_model_settings()
    ensure_default_rag_settings()


def run_worker_once(limit: int = 20) -> int:
    initialize_worker()
    recovery = recover_unfinished_tasks(limit=limit, run_now=True)
    return recovery.scheduled_count


def run_worker_loop(interval_seconds: float = 10, limit: int = 20) -> None:
    initialize_worker()
    while True:
        recover_unfinished_tasks(limit=limit, run_now=True)
        time.sleep(interval_seconds)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Recover unfinished local job-agent search tasks.")
    parser.add_argument("--once", action="store_true", help="Run one recovery pass and exit.")
    parser.add_argument("--interval", type=float, default=10, help="Seconds between recovery passes in loop mode.")
    parser.add_argument("--limit", type=int, default=20, help="Maximum recoverable tasks to process per pass.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.once:
        recovered = run_worker_once(limit=args.limit)
        print(f"Recovered {recovered} unfinished task(s).")
        return
    run_worker_loop(interval_seconds=args.interval, limit=args.limit)


if __name__ == "__main__":
    main()
