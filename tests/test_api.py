"""API and worker tests. They need the database, but not Redis, Docker or the AI."""

from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import api, jobs, worker
from app.checker import Result
from app.config import settings
from app.retrieval import connect

PDF = (Path(__file__).resolve().parent.parent / "data" / "brochures" / "brightpeak.pdf").read_bytes()


@pytest.fixture
def client(monkeypatch, tmp_path):
    try:
        connect().close()
    except psycopg.OperationalError:
        pytest.skip("database is not running")
    monkeypatch.setattr(settings, "storage_dir", tmp_path)
    queued = []
    monkeypatch.setattr(worker.run_check, "apply_async", lambda args, **kw: queued.append(args[0]))
    created = []
    real_create = jobs.create
    monkeypatch.setattr(jobs, "create", lambda conn, job_id, name: (created.append(job_id), real_create(conn, job_id, name)))
    with TestClient(api.app) as test_client:
        test_client.queued = queued
        yield test_client
    with connect() as conn:  # remove only what this test made
        conn.execute("DELETE FROM checks WHERE id = ANY(%s)", (created,))


def upload(client, data=PDF, name="brochure.pdf"):
    return client.post("/checks", files={"file": (name, data, "application/pdf")})


def fake_check(calls):
    def check(path, conn):
        calls.append(path)
        return Result(path.name, "PASS", [], [], [], {"calls": 1})
    return check


def test_upload_check_and_download(client, monkeypatch):
    calls = []
    monkeypatch.setattr(worker, "check_file", fake_check(calls))
    response = upload(client)
    job_id = response.json()["id"]
    assert (response.status_code, response.json()["status"], client.queued) == (202, "queued", [job_id])
    assert client.get(f"/checks/{job_id}/report").status_code == 409  # not ready yet

    worker.run_check(job_id)
    job = client.get(f"/checks/{job_id}").json()
    assert (job["status"], job["verdict"], job["result"]["source"]) == ("done", "PASS", "brochure.pdf")
    report = client.get(f"/checks/{job_id}/report")
    assert report.content[:2] == b"PK" and "brochure_report.docx" in report.headers["content-disposition"]

    worker.run_check(job_id)  # delivered a second time
    assert len(calls) == 1    # the AI was not paid twice


def test_job_left_running_by_a_dead_worker_can_start_again(client, monkeypatch):
    calls = []
    monkeypatch.setattr(worker, "check_file", fake_check(calls))
    job_id = upload(client).json()["id"]
    with connect() as conn:
        jobs.start(conn, UUID(job_id))
    worker.run_check(job_id)
    assert client.get(f"/checks/{job_id}").json()["status"] == "done"


def test_job_running_in_another_worker_is_not_done_twice(client, monkeypatch):
    calls = []
    monkeypatch.setattr(worker, "check_file", fake_check(calls))
    job_id = upload(client).json()["id"]
    with connect() as other_worker:  # still connected, so it still holds the lock
        jobs.start(other_worker, UUID(job_id))
        worker.run_check(job_id)
        assert calls == []


def test_restarted_worker_queues_unfinished_jobs_again(client):
    job_id = upload(client).json()["id"]
    client.queued.clear()
    worker.requeue_unfinished()
    assert job_id in client.queued


def test_crash_is_reported_without_internal_details(client, monkeypatch):
    def crash(path, conn):
        raise RuntimeError("secret detail")
    monkeypatch.setattr(worker, "check_file", crash)
    job_id = upload(client).json()["id"]
    worker.run_check(job_id)
    job = client.get(f"/checks/{job_id}").json()
    assert job["status"] == "failed" and "secret" not in job["error"]


def locked_pdf() -> bytes:
    with pymupdf.open() as pdf:
        pdf.new_page()
        return pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="a", owner_pw="b")


@pytest.mark.parametrize("data, code", [(b"hello", 415), (b"", 415), (b"%PDF-1.7 broken", 422), (locked_pdf(), 422)])
def test_bad_files_are_refused(client, data, code):
    assert upload(client, data).status_code == code
    assert client.queued == []


def test_too_large_file_is_refused(client, monkeypatch):
    monkeypatch.setattr(settings, "max_upload_mb", 0)
    assert upload(client).status_code == 413


def test_dangerous_file_name_is_not_used_on_disk(client, tmp_path):
    response = upload(client, name="../../evil.pdf")
    assert response.json()["filename"] == "evil.pdf"
    assert [p.name for p in tmp_path.iterdir()] == [f"{response.json()['id']}.upload"]


def test_queue_down_gives_503(client, monkeypatch, tmp_path):
    def down(args, **kwargs):
        client.queued.append(args[0])
        raise ConnectionError
    monkeypatch.setattr(worker.run_check, "apply_async", down)
    assert upload(client).status_code == 503
    assert client.get(f"/checks/{client.queued[0]}").json()["status"] == "failed"
    assert list(tmp_path.iterdir()) == []


def test_unknown_check_and_search(client):
    assert client.get(f"/checks/{uuid4()}").status_code == 404
    assert client.get("/checks/not-an-id").status_code == 422
    hits = client.get("/search", params={"q": "All income is tax-free"}).json()
    assert hits[0]["citation"].startswith("2210(d)(4)")
    assert client.get("/search", params={"q": "x"}).status_code == 422
