"""Step 4: how often is a correct paragraph in the top results?  .venv\\Scripts\\python scripts\\measure_search.py"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

import yaml

from app.retrieval import connect, search

questions = yaml.safe_load((ROOT / "data" / "search_questions.yaml").read_text(encoding="utf-8"))


def first_correct(matches, expected) -> int | None:
    for place, m in enumerate(matches, start=1):
        if any(m.citation == e or m.citation.startswith(e + "(") for e in expected):
            return place
    return None


with connect() as conn:
    for mode in ("keyword", "vector", "hybrid"):
        places = [first_correct(search(conn, q["query"], q["doc_type"], 10, mode), q["expected"]) for q in questions]
        top = lambda n: sum(p is not None and p <= n for p in places)
        print(f"{mode:8} top 1: {top(1)}/{len(places)}   top 5: {top(5)}/{len(places)}   top 10: {top(10)}/{len(places)}")
    print("\nHybrid, place of the first correct paragraph:")
    for q, place in zip(questions, places):
        print(f"  {place or 'not in top 10':>13}  {q['query'][:70]}")
