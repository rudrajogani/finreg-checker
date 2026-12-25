"""The state of every check, kept in PostgreSQL.

Redis only carries "please do job X". The truth about job X lives here, so it survives a
restart and the API can always answer "is it done?".
"""

import json
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import psycopg

from app.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
    id uuid PRIMARY KEY,
    filename text NOT NULL,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    verdict text,
    result jsonb,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz
);
"""


@dataclass
class Job:
    id: UUID
    filename: str
    status: str
    verdict: str | None
    result: dict | None
    error: str | None


def upload_path(job_id: UUID) -> Path:
    return settings.storage_dir / f"{job_id}.upload"  # never the user's file name: it could contain ../


def report_path(job_id: UUID) -> Path:
    return settings.storage_dir / f"{job_id}_report.docx"


def create_table(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.commit()


def create(conn: psycopg.Connection, job_id: UUID, filename: str) -> None:
    conn.execute("INSERT INTO checks (id, filename) VALUES (%s, %s)", (job_id, filename))
    conn.commit()


def get(conn: psycopg.Connection, job_id: UUID) -> Job | None:
    row = conn.execute("SELECT id, filename, status, verdict, result, error FROM checks WHERE id = %s", (job_id,)).fetchone()
    return Job(*row) if row else None


def start(conn: psycopg.Connection, job_id: UUID) -> str | None:
    """Mark as running and return the file name, or None if there is nothing to do.

    A job can be delivered twice, so two things are refused, because both would waste AI calls:
    - a job another worker is doing now. That worker holds a lock, and PostgreSQL releases
      it by itself if the worker dies, so an abandoned "running" job can start again.
    - a job that is already finished.
    """
    locked = conn.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", (str(job_id),)).fetchone()[0]
    if not locked:
        conn.commit()
        return None
    row = conn.execute("UPDATE checks SET status = 'running', started_at = now()"
                       " WHERE id = %s AND status IN ('queued', 'running') RETURNING filename", (job_id,)).fetchone()
    conn.commit()
    return row[0] if row else None


def unfinished(conn: psycopg.Connection) -> list[UUID]:
    rows = conn.execute("SELECT id FROM checks WHERE status IN ('queued', 'running') ORDER BY created_at").fetchall()
    return [row[0] for row in rows]


def finish(conn: psycopg.Connection, job_id: UUID, verdict: str, result: dict) -> None:
    # PostgreSQL json cannot hold the NUL character, which broken PDFs sometimes contain.
    body = json.dumps(result, ensure_ascii=False).replace("\\u0000", "")
    conn.execute("UPDATE checks SET status = 'done', verdict = %s, result = %s::jsonb, finished_at = now()"
                 " WHERE id = %s", (verdict, body, job_id))
    conn.commit()


def fail(conn: psycopg.Connection, job_id: UUID, error: str) -> None:
    conn.execute("UPDATE checks SET status = 'failed', error = %s, finished_at = now()"
                 " WHERE id = %s AND status <> 'done'", (error, job_id))
    conn.commit()
