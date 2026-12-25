"""Step 4: load the regulations into the database.  .venv\\Scripts\\python scripts\\index_regulations.py"""

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.retrieval import connect, index_regulations

with connect() as conn:
    for name, count in index_regulations(conn).items():
        print(f"{name}: {count} paragraphs stored")
    soon = date.today() + timedelta(days=60)
    for name, end in conn.execute("SELECT name, valid_to FROM regulations WHERE valid_to <= %s", (soon,)):
        print(f"WARNING: our copy of {name} is valid only until {end}. Get the new version.")
