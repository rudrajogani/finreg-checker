"""Step 4b: store regulation paragraphs in PostgreSQL and find the ones relevant to a text.

Hybrid search = three rankings merged into one:
- meaning:  pgvector compares embeddings ("guaranteed returns" finds "promissory")
- words:    PostgreSQL full-text search finds shared words
- citation: an exact paragraph number in the query, like (d)(1)(B)
"""

import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Literal

import psycopg
from fastembed import TextEmbedding
from pgvector.psycopg import register_vector

from app.config import ROOT, settings
from app.regulations import Provision, load_manifest, load_provisions

DIMENSIONS = 384   # what bge-small produces
CANDIDATES = 20    # how many each ranking proposes
RRF_K = 60         # standard constant for reciprocal rank fusion
_PART = r"(?:\((?:\d{1,2}|[A-Za-z]{1,5})\)(?:-\d)?)"
CITATION = re.compile(rf"\d[\d.]*{_PART}+|{_PART}{{2,}}")  # 2210(e), 206(4)-1(a)(5) or (d)(1)(B)

# No vector index: with a few hundred rows, comparing every row is fast and exact.
# An HNSW index is worth adding at tens of thousands of rows, and is approximate.
SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS regulations (
    id text PRIMARY KEY,
    name text NOT NULL,
    applies_to text[] NOT NULL,
    valid_from date,
    valid_to date,
    retrieved_as_of date,
    source text NOT NULL
);
CREATE TABLE IF NOT EXISTS regulation_chunks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    regulation_id text NOT NULL REFERENCES regulations(id) ON DELETE CASCADE,
    citation text NOT NULL,
    page int,
    context text NOT NULL,
    body text NOT NULL,
    embedding vector({DIMENSIONS}) NOT NULL,
    words tsvector GENERATED ALWAYS AS (to_tsvector('english', context || ' ' || body)) STORED,
    UNIQUE (regulation_id, citation)
);
"""

Mode = Literal["hybrid", "vector", "keyword"]


@dataclass
class Match:
    regulation: str
    citation: str
    page: int | None
    context: str
    text: str
    score: float  # for ordering only: it is not a probability
    valid_to: date | None


def connect() -> psycopg.Connection:
    conn = psycopg.connect(settings.database_url, connect_timeout=5)
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    return conn


@lru_cache
def _model() -> TextEmbedding:
    return TextEmbedding(settings.embedding_model, cache_dir=str(ROOT / "models"))


def index_regulations(conn: psycopg.Connection) -> dict[str, int]:
    """Load every regulation. Safe to run again: each one is replaced, in one transaction."""
    counts = {}
    with conn.transaction():
        conn.execute(SCHEMA)
        for reg_id, info in load_manifest().items():
            provisions = load_provisions(info["file"])
            if not provisions:
                raise ValueError(f"No paragraphs found in {info['file']}")
            conn.execute("DELETE FROM regulations WHERE id = %s", (reg_id,))
            conn.execute(
                "INSERT INTO regulations VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (reg_id, info["name"], info["applies_to"], info.get("valid_from"), info.get("valid_to"),
                 info.get("retrieved_as_of"), info["source"]),
            )
            vectors = _model().passage_embed([_text_to_embed(p) for p in provisions])
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO regulation_chunks (regulation_id, citation, page, context, body, embedding)"
                    " VALUES (%s, %s, %s, %s, %s, %s)",
                    [(reg_id, p.citation, p.page, p.context, p.text, v) for p, v in zip(provisions, vectors)],
                )
            counts[info["name"]] = len(provisions)
    return counts


def _text_to_embed(p: Provision) -> str:
    return f"{p.context}\n{p.text}" if p.context else p.text


def search(conn: psycopg.Connection, query: str, doc_type: str, limit: int = 5, mode: Mode = "hybrid") -> list[Match]:
    """Best paragraphs for `query`, only from regulations that cover this type of document."""
    if not query.strip():
        return []
    rankings = []
    if mode in ("hybrid", "vector"):
        rankings.append(_by_meaning(conn, query, doc_type))
    if mode in ("hybrid", "keyword"):
        rankings.append(_by_words(conn, query, doc_type))
    if mode == "hybrid" and (cited := CITATION.search(query)):
        # Counted twice so that asking for an exact paragraph always puts it first.
        rankings += [_by_citation(conn, cited.group(), doc_type)] * 2

    scores = fuse(rankings)
    best = sorted(scores, key=lambda i: (-scores[i], i))[:limit]
    rows = conn.execute(
        "SELECT c.id, r.name, c.citation, c.page, c.context, c.body, r.valid_to FROM regulation_chunks c"
        " JOIN regulations r ON r.id = c.regulation_id WHERE c.id = ANY(%s)", (best,)
    ).fetchall()
    found = {r[0]: Match(r[1], r[2], r[3], r[4], r[5], scores[r[0]], r[6]) for r in rows}
    return [found[i] for i in best]


def get_provisions(conn: psycopg.Connection, citations: list[str]) -> list[Match]:
    """Fetch known paragraphs directly: no search is needed when we know the citation."""
    rows = conn.execute(
        "SELECT r.name, c.citation, c.page, c.context, c.body, r.valid_to FROM regulation_chunks c"
        " JOIN regulations r ON r.id = c.regulation_id WHERE c.citation = ANY(%s)", (citations,)
    ).fetchall()
    return [Match(name, citation, page, context, body, 0.0, end) for name, citation, page, context, body, end in rows]


def fuse(rankings: list[list[int]]) -> dict[int, float]:
    """Reciprocal rank fusion: a high place in any list earns points, and they add up.

    We merge places, not scores, because a vector distance and a word score use
    different scales and cannot be compared.
    """
    scores: dict[int, float] = {}
    for ranking in rankings:
        for place, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0) + 1 / (RRF_K + place)
    return scores


_FROM = " FROM regulation_chunks c JOIN regulations r ON r.id = c.regulation_id WHERE %(doc_type)s = ANY(r.applies_to)"


def _by_meaning(conn, query: str, doc_type: str) -> list[int]:
    vector = next(iter(_model().query_embed(query)))
    return _ids(conn, "SELECT c.id" + _FROM + " ORDER BY c.embedding <=> %(vector)s LIMIT %(n)s",
                doc_type=doc_type, vector=vector)


def _by_words(conn, query: str, doc_type: str) -> list[int]:
    # plainto_tsquery wants ALL words to match. A brochure sentence never would, so use OR.
    any_word = "replace(plainto_tsquery('english', %(query)s)::text, '&', '|')::tsquery"
    return _ids(conn, f"SELECT c.id{_FROM} AND c.words @@ {any_word}"
                      f" ORDER BY ts_rank_cd(c.words, {any_word}, 1) DESC, c.id LIMIT %(n)s",
                doc_type=doc_type, query=query)


def _by_citation(conn, cited: str, doc_type: str) -> list[int]:
    return _ids(conn, "SELECT c.id" + _FROM + " AND right(c.citation, length(%(cited)s)) = %(cited)s"
                      " ORDER BY c.id LIMIT %(n)s", doc_type=doc_type, cited=cited)


def _ids(conn, sql: str, **params) -> list[int]:
    return [row[0] for row in conn.execute(sql, {"n": CANDIDATES, **params}).fetchall()]
