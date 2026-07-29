from __future__ import annotations

import json
from collections.abc import Iterable

from app.db.session import get_connection


class SearchAgentRepository:
    """Small persistence boundary for search targets, companies, plans and steps."""

    def execute(self, sql: str, params: tuple = ()) -> None:
        conn = get_connection()
        try:
            conn.execute(sql, params)
            conn.commit()
        finally:
            conn.close()

    def execute_many(self, sql: str, rows: Iterable[tuple]) -> None:
        conn = get_connection()
        try:
            conn.executemany(sql, rows)
            conn.commit()
        finally:
            conn.close()

    def fetch_one(self, sql: str, params: tuple = ()):
        conn = get_connection()
        try:
            return conn.execute(sql, params).fetchone()
        finally:
            conn.close()

    def fetch_all(self, sql: str, params: tuple = ()):
        conn = get_connection()
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def create_task_with_items(
        self,
        *,
        task_id: str,
        name: str,
        query: dict,
        connector_ids: list[str],
        items: list[tuple[str, str]],
        now: str,
    ) -> None:
        conn = get_connection()
        try:
            conn.execute(
                """
                INSERT INTO search_tasks
                (id, name, query_json, connector_ids_json, status, found_count, imported_count,
                 parsed_job_count, error_json, created_at)
                VALUES (?, ?, ?, ?, 'pending', ?, 0, 0, '[]', ?)
                """,
                (task_id, name, json.dumps(query, ensure_ascii=False), json.dumps(connector_ids), len(items), now),
            )
            conn.executemany(
                """
                INSERT INTO search_task_items
                (id, task_id, source_url, title, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'pending', ?, ?)
                """,
                [(item_id, task_id, url, title, now, now) for item_id, (url, title) in zip(_item_ids(len(items)), items)],
            )
            conn.commit()
        finally:
            conn.close()


def _item_ids(count: int):
    import uuid

    return [f"taskitem_{uuid.uuid4().hex[:16]}" for _ in range(count)]

