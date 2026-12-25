"""Step 1 check: are the database, embeddings and LLM ready?

Run from the project folder:  .venv\\Scripts\\python scripts\\check_setup.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx
import psycopg
from fastembed import TextEmbedding
from pgvector.psycopg import register_vector

from app.config import settings


def check_embeddings_and_database() -> str:
    """Rank two sentences by meaning, using pgvector to do the comparison."""
    model = TextEmbedding(settings.embedding_model, cache_dir=str(ROOT / "models"))
    texts = ["Promises of certain profit are prohibited.", "Emails must include an unsubscribe link."]
    query = next(iter(model.query_embed("guaranteed returns")))
    with psycopg.connect(settings.database_url, connect_timeout=5) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        register_vector(conn)
        conn.execute(f"CREATE TEMP TABLE t (body text, embedding vector({len(query)}))")
        for text, vector in zip(texts, model.passage_embed(texts)):
            conn.execute("INSERT INTO t VALUES (%s, %s)", (text, vector))
        best = conn.execute("SELECT body FROM t ORDER BY embedding <=> %s LIMIT 1", (query,)).fetchone()[0]
    if best != texts[0]:
        raise RuntimeError(f"unexpected best match: {best}")
    return f"'guaranteed returns' matched: {best}"


def check_llm() -> str:
    key = settings.llm_api_key.get_secret_value().strip()
    if not key:
        raise RuntimeError("no key yet: paste your Groq key after LLM_API_KEY= in .env")
    headers = {"Authorization": f"Bearer {key}"}
    response = httpx.get(f"{settings.llm_base_url}/models", headers=headers, timeout=20)
    if response.status_code == 401:
        raise RuntimeError("Groq rejected the key: check you copied all of it")
    response.raise_for_status()
    available = sorted(m["id"] for m in response.json()["data"])
    if settings.llm_model not in available:
        raise RuntimeError(f"{settings.llm_model} is not available. Set LLM_MODEL to one of: {', '.join(available)}")
    return f"key works, model {settings.llm_model} is available"


def main() -> int:
    failed = 0
    for name, check in [("Embeddings + pgvector", check_embeddings_and_database), ("Groq", check_llm)]:
        try:
            print(f"[OK]   {name}: {check()}")
        except Exception as exc:
            failed += 1
            print(f"[TODO] {name}: {exc}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
