"""Check a brochure and write a Word report.

.venv\\Scripts\\python scripts\\check.py data\\brochures\\brightpeak.pdf
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from app.pipeline import check_file
from app.report import group_findings, place, write_report
from app.retrieval import connect

if len(sys.argv) != 2:
    raise SystemExit("Usage: python scripts/check.py <brochure.pdf or .docx>")
path = Path(sys.argv[1])

with connect() as conn:
    result = check_file(path, conn)
    report = write_report(result, path, conn, ROOT / "output" / f"{path.stem}_report.docx")
(ROOT / "output" / f"{path.stem}.json").write_text(
    json.dumps(result.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")

print(f"\n{result.source}: {result.verdict}")
for issue in group_findings(result.findings):
    f = issue.first
    print(f"\n[{f.severity.upper()}] {'MISSING' if f.kind == 'missing' else 'PROBLEM'} | {f.citation}"
          + (" | NEEDS REVIEW" if f.status == "needs_review" else ""))
    for quote in issue.quotes:
        print(f'  {place(f)}: "{quote}"')
    print(f"  Why: {issue.reasons[0]}")
for d in result.dismissed:
    print(f"\n[dismissed] {d['place']}: \"{d['quote']}\"\n  Why: {d['reason']}")
for item in result.not_checked:
    print(f"\n[NOT CHECKED] {item}")
u = result.usage
print(f"\n{u['calls']} AI calls, {u['input_tokens'] + u['output_tokens']} tokens, {u['seconds']:.1f}s\nReport: {report}")
