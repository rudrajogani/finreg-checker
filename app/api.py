"""The web API. It accepts work and answers quickly; the worker does the slow part.

There is no login yet, so docker-compose only opens it on this computer.
"""

import io
import logging
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Iterator, Literal
from uuid import UUID, uuid4

import psycopg
import pymupdf
import redis
from fastapi import Depends, FastAPI, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from app import jobs
from app.config import settings
from app.retrieval import connect, search
from app.word import MAX_UNPACKED
from app.worker import run_check

log = logging.getLogger(__name__)
PAGE = Path(__file__).with_name("page.html")
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        jobs.create_table(conn)
    yield


app = FastAPI(title="FinReg Checker", lifespan=lifespan)


def database() -> Iterator[psycopg.Connection]:
    with connect() as conn:
        yield conn


Database = Annotated[psycopg.Connection, Depends(database)]


@app.exception_handler(psycopg.OperationalError)
def database_down(request, exc) -> JSONResponse:
    return JSONResponse({"detail": "The database is not available."}, status_code=503)


class CheckStatus(BaseModel):
    id: UUID
    filename: str
    status: Literal["queued", "running", "done", "failed"]
    verdict: str | None = None
    error: str | None = None
    result: dict | None = None


class SearchHit(BaseModel):
    regulation: str
    citation: str
    page: int | None
    context: str
    text: str


# These are plain `def`, not `async def`: they use blocking code (database, files), and
# FastAPI runs plain functions in threads, so one slow request does not stop the others.

@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def home() -> str:
    return PAGE.read_text(encoding="utf-8")


@app.get("/health")
def health(conn: Database) -> dict:
    conn.execute("SELECT 1")
    try:
        redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2).ping()
    except redis.RedisError:
        raise HTTPException(503, "The job queue is not available.")
    return {"status": "ok"}


@app.post("/checks", status_code=202, response_model=CheckStatus)
def create_check(file: UploadFile, conn: Database) -> CheckStatus:
    data = file.file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    _reject_bad_file(data)
    job_id = uuid4()
    filename = _display_name(file.filename)
    jobs.upload_path(job_id).write_bytes(data)
    jobs.create(conn, job_id, filename)
    try:
        run_check.apply_async([str(job_id)], retry=False)
    except Exception as exc:  # the queue is down: say so now, do not leave a job waiting for ever
        log.error("could not queue check %s: %s", job_id, type(exc).__name__)
        jobs.fail(conn, job_id, "The job queue was not available.")
        jobs.upload_path(job_id).unlink(missing_ok=True)
        raise HTTPException(503, "The job queue is not available. Try again later.")
    return CheckStatus(id=job_id, filename=filename, status="queued")


@app.get("/checks/{job_id}", response_model=CheckStatus)
def get_check(job_id: UUID, conn: Database) -> CheckStatus:
    return CheckStatus(**vars(_find(conn, job_id)))


@app.get("/checks/{job_id}/report", response_class=FileResponse)
def get_report(job_id: UUID, conn: Database) -> FileResponse:
    job = _find(conn, job_id)
    if job.status != "done":
        raise HTTPException(409, f"There is no report: this check is {job.status}.")
    if not jobs.report_path(job_id).exists():
        raise HTTPException(404, "The report file no longer exists.")
    return FileResponse(jobs.report_path(job_id), media_type=WORD, filename=f"{Path(job.filename).stem}_report.docx")


@app.get("/search", response_model=list[SearchHit])
def search_regulations(
    conn: Database,
    q: Annotated[str, Query(min_length=2, max_length=500)],
    doc_type: Literal["brochure", "email"] = "brochure",
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> list[SearchHit]:
    return [SearchHit(regulation=m.regulation, citation=m.citation, page=m.page, context=m.context, text=m.text)
            for m in search(conn, q.replace("\x00", " "), doc_type, limit)]


def _find(conn: psycopg.Connection, job_id: UUID) -> jobs.Job:
    job = jobs.get(conn, job_id)
    if job is None:
        raise HTTPException(404, "No check with this id.")
    return job


def _reject_bad_file(data: bytes) -> None:
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"The file is larger than {settings.max_upload_mb} MB.")
    # Look at the content: a file name proves nothing.
    if data.startswith(b"PK"):
        _reject_bad_word_file(data)
        return
    if data.startswith(bytes.fromhex("D0CF11E0")):
        raise HTTPException(415, "This is an old or password-protected Word file. Save it as .docx without a password.")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(415, "Only PDF and Word (.docx) files are supported.")
    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            locked, pages = pdf.needs_pass, len(pdf)
    except Exception:
        raise HTTPException(422, "This PDF is damaged and cannot be read.")
    if locked:
        raise HTTPException(422, "This PDF needs a password.")
    if not 1 <= pages <= settings.max_pages:
        raise HTTPException(422, f"The PDF must have between 1 and {settings.max_pages} pages.")


def _reject_bad_word_file(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            size = sum(item.file_size for item in archive.infolist())
    except zipfile.BadZipFile:
        raise HTTPException(422, "This file is damaged and cannot be read.")
    if "word/document.xml" not in names:  # Excel, PowerPoint and ordinary zip files start the same way
        raise HTTPException(415, "Only PDF and Word (.docx) files are supported.")
    if size > MAX_UNPACKED:
        raise HTTPException(413, "This Word file is too large when unpacked.")


def _display_name(name: str | None) -> str:
    last = (name or "").replace("\\", "/").split("/")[-1]
    return "".join(c for c in last if c.isprintable())[:150] or "document"
