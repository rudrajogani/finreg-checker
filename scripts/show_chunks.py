"""Step 3: see how a PDF is read and split.

.venv\\Scripts\\python scripts\\show_chunks.py data\\brochures\\novacrest.pdf
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

from app.chunking import chunk_document
from app.parsing import read_document

if len(sys.argv) != 2:
    raise SystemExit("Usage: python scripts/show_chunks.py <file.pdf or .docx>")

doc = read_document(sys.argv[1])
chunks = chunk_document(doc)
print(f"{doc.source}: {doc.page_count} pages, {len(chunks)} chunks")
for problem in doc.unread:
    print(f"WARNING: {problem}")
for c in chunks:
    print(f"\n[{c.index}] {c.place(c.sentences[0])} | {c.section or '(no heading)'} | {len(c.text.split())} words")
    print("    " + c.text.replace("\n", "\n    "))
