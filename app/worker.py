"""The background worker. A check takes many seconds, far too long to keep a browser waiting."""

import logging
from uuid import UUID

from celery import Celery
from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready

from app import jobs
from app.config import settings
from app.parsing import DocumentError
from app.pipeline import check_file
from app.report import write_report
from app.retrieval import connect

log = logging.getLogger(__name__)

celery = Celery("finreg", broker=settings.redis_url)
celery.conf.update(
    task_ignore_result=True,          # results live in PostgreSQL
    task_acks_late=True,              # remove the job from the queue only when it is finished...
    task_reject_on_worker_lost=True,  # ...so if a worker dies, the job is given to another one
    worker_prefetch_multiplier=1,     # long jobs: take one at a time
    task_soft_time_limit=20 * 60,
    task_time_limit=21 * 60,
    # Must be longer than the time limit, or Redis hands a running job to a second worker.
    broker_transport_options={"visibility_timeout": 60 * 60, "socket_connect_timeout": 3},
    broker_connection_retry_on_startup=True,
)


@worker_ready.connect
def requeue_unfinished(**_) -> None:
    """If a whole worker was killed, Redis would return its job only after an hour. Do not wait:
    queue everything unfinished again. Duplicates are harmless, because jobs.start refuses them."""
    with connect() as conn:
        for job_id in jobs.unfinished(conn):
            log.warning("queueing unfinished check %s again", job_id)
            run_check.apply_async([str(job_id)])


@celery.task(name="run_check")
def run_check(job_id: str) -> None:
    key = UUID(job_id)
    with connect() as conn:
        filename = jobs.start(conn, key)
        if filename is None:
            log.info("check %s is finished or running elsewhere: skipped", job_id)
            return
        try:
            path = jobs.upload_path(key)
            result = check_file(path, conn)
            result.source = filename
            write_report(result, path, conn, jobs.report_path(key))
            jobs.finish(conn, key, result.verdict, result.to_dict())
            # Log numbers, never document text: these logs may be shared with support.
            log.info("check %s done: %s, %s findings, usage %s", job_id, result.verdict, len(result.findings), result.usage)
        except DocumentError as exc:  # the file is the problem, and the message is safe to show
            conn.rollback()
            jobs.fail(conn, key, str(exc))
        except SoftTimeLimitExceeded:
            conn.rollback()
            jobs.fail(conn, key, "The check took too long.")
        except Exception as exc:
            conn.rollback()
            log.error("check %s failed: %s", job_id, type(exc).__name__)
            jobs.fail(conn, key, "The check failed because of an internal error.")
