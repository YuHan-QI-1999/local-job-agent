from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator

from app.core.paths import DB_PATH, ensure_data_dirs


def get_connection() -> sqlite3.Connection:
    if os.environ.get("LOCAL_JOB_AGENT_DB_READ_ONLY") == "1":
        conn = sqlite3.connect(f"{DB_PATH.resolve().as_uri()}?mode=ro", uri=True, timeout=30)
    else:
        ensure_data_dirs()
        conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def connection_scope() -> Iterator[sqlite3.Connection]:
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
