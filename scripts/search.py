"""Step 4: search the regulations by meaning.

.venv\\Scripts\\python scripts\\search.py "guaranteed returns"
.venv\\Scripts\\python scripts\\search.py "charge to unsubscribe" email
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

from app.retrieval import connect, search

if len(sys.argv) not in (2, 3):
    raise SystemExit('Usage: python scripts/search.py "your question" [brochure|email]')

with connect() as conn:
    matches = search(conn, sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else "brochure")
if not matches:
    print("Nothing found.")
for place, m in enumerate(matches, start=1):
    where = f", page {m.page}" if m.page else ""
    print(f"\n{place}. {m.regulation} | {m.citation}{where}\n   Under: {m.context}\n   {m.text[:300]}")
