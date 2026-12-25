"""The whole check for one file. Used by the scripts now, and by the API later."""

from pathlib import Path

import psycopg

from app.checker import Result, check_document, load_rules
from app.chunking import chunk_document
from app.llm import LLM
from app.parsing import DocumentError, read_document
from app.retrieval import get_provisions, search


def check_file(path: str | Path, conn: psycopg.Connection, llm: LLM | None = None) -> Result:
    doc = read_document(path)
    if not doc.blocks and not doc.repeated and not doc.unread:
        raise DocumentError("There is no text in this document.")  # nothing checked must not become PASS

    def retrieve(query: str, citations: list[str]) -> list[tuple[str, str, int | None]]:
        known = get_provisions(conn, citations)
        found = [m for m in search(conn, query, "brochure") if m.citation not in citations]
        return [(m.citation, f"{m.context} > {m.text}", m.page) for m in known + found]

    return check_document(doc.source, chunk_document(doc), load_rules(), llm or LLM(), retrieve, doc.unread)
