from __future__ import annotations

import os
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent
DATA_DIR = Path(os.environ.get("LOCAL_JOB_AGENT_DATA_DIR", PROJECT_ROOT / "data"))
ARTIFACTS_DIR = DATA_DIR / "artifacts"
SNAPSHOTS_DIR = DATA_DIR / "snapshots"
INDEXES_DIR = DATA_DIR / "indexes"
EXPORTS_DIR = DATA_DIR / "exports"
DB_PATH = DATA_DIR / "app.db"


def ensure_data_dirs() -> None:
    for path in (DATA_DIR, ARTIFACTS_DIR, SNAPSHOTS_DIR, INDEXES_DIR, EXPORTS_DIR):
        path.mkdir(parents=True, exist_ok=True)
