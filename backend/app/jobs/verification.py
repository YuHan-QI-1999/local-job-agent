"""Claim bounded background work; a refreshed JD or user report invalidates in-flight results."""
import asyncio
import threading
from contextlib import closing
from datetime import datetime, timezone

from app.db.session import get_connection
from app.jobs.application_links import Check, fresh, verify
from app.jobs.service import get_job

_slots = threading.BoundedSemaphore(2)


def now():
    return datetime.now(timezone.utc).isoformat()


def request_check(job_id, force=False):
    with closing(get_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM job_posts WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise KeyError(job_id)
        if row["application_status"] == "checking" and fresh(row["check_started_at"], minutes=3):
            return None
        if not force and fresh(row["verified_at"]):
            return None
        token = now()
        db.execute("""UPDATE job_posts SET check_started_at=?,application_status='checking',
                   apply_url=NULL,verification_reason='正在检查申请入口' WHERE id=?""", (token, job_id))
        return token


def save_result(job_id, token, result):
    with closing(get_connection()) as db, db:
        db.execute("""UPDATE job_posts SET application_status=?, verification_reason=?, detail_url=?,
                   apply_url=?, verified_at=?, check_started_at=NULL WHERE id=? AND check_started_at=?""",
                   (result.status, result.reason, result.detail, result.apply, now(), job_id, token))


def run_check(job_id, token):
    with _slots:
        try:
            job = get_job(job_id)
            if job.application_status != "checking":
                return
            result = asyncio.run(verify(job))
        except KeyError:
            return
        except Exception:
            result = Check("unavailable", "检查未完成，请稍后重试")
        save_result(job_id, token, result)


def confirm_personally(job_id, status):
    # A user observation is independent of anonymous verification and application tracking.
    with closing(get_connection()) as db, db:
        changed = db.execute("UPDATE job_posts SET personal_status=?, personal_checked_at=? WHERE id=?",
                             (status, now() if status else None, job_id))
        if not changed.rowcount:
            raise KeyError(job_id)
    return get_job(job_id)


def report_broken(job_id):
    with closing(get_connection()) as db, db:
        db.execute("""UPDATE job_posts SET application_status='broken', apply_url=NULL, verified_at=NULL,
                   verification_reason='用户反馈链接错误', check_started_at=NULL WHERE id=?""", (job_id,))
    return get_job(job_id)
