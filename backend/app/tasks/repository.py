from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.db.session import get_connection


class SearchTaskRepository:
    """Persistence and lease operations for resumable search tasks."""

    def claim(self, task_id: str, owner: str, lease_seconds: int = 120) -> bool:
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=lease_seconds)
        conn = get_connection()
        try:
            cursor = conn.execute(
                """
                UPDATE search_tasks
                SET lease_owner=?, lease_expires_at=?, heartbeat_at=?
                WHERE id=? AND (lease_owner IS NULL OR lease_expires_at IS NULL OR lease_expires_at < ? OR lease_owner=?)
                """,
                (owner, expires.isoformat(), now.isoformat(), task_id, now.isoformat(), owner),
            )
            conn.commit()
            return cursor.rowcount == 1
        finally:
            conn.close()

    def heartbeat(self, task_id: str, owner: str, lease_seconds: int = 120) -> bool:
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=lease_seconds)
        conn = get_connection()
        try:
            cursor = conn.execute(
                "UPDATE search_tasks SET heartbeat_at=?, lease_expires_at=? WHERE id=? AND lease_owner=?",
                (now.isoformat(), expires.isoformat(), task_id, owner),
            )
            conn.commit()
            return cursor.rowcount == 1
        finally:
            conn.close()

    def release(self, task_id: str, owner: str) -> None:
        conn = get_connection()
        try:
            conn.execute(
                "UPDATE search_tasks SET lease_owner=NULL, lease_expires_at=NULL WHERE id=? AND lease_owner=?",
                (task_id, owner),
            )
            conn.commit()
        finally:
            conn.close()

    def update_item(
        self, item_id: str, status: str, evidence_id: str | None,
        job_id: str | None, error: str | None, updated_at: str,
    ) -> None:
        conn = get_connection()
        try:
            conn.execute(
                """UPDATE search_task_items
                SET status=?, evidence_item_id=?, job_post_id=?, error=?, updated_at=? WHERE id=?""",
                (status, evidence_id, job_id, error, updated_at, item_id),
            )
            conn.commit()
        finally:
            conn.close()

    def list_task_rows(self, limit: int):
        conn = get_connection()
        try:
            return conn.execute("SELECT * FROM search_tasks ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        finally:
            conn.close()

    def get_task_row(self, task_id: str):
        conn = get_connection()
        try:
            return conn.execute("SELECT * FROM search_tasks WHERE id=?", (task_id,)).fetchone()
        finally:
            conn.close()

    def list_item_rows(self, task_id: str):
        conn = get_connection()
        try:
            return conn.execute(
                "SELECT * FROM search_task_items WHERE task_id=? ORDER BY created_at ASC", (task_id,)
            ).fetchall()
        finally:
            conn.close()
