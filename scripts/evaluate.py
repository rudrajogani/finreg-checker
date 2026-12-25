"""Step 6: measure accuracy on all brochures.  .venv\\Scripts\\python scripts\\evaluate.py [runs]

Uses real AI calls: about 35,000 tokens for each run.
"""

import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

import yaml

from app.config import settings
from app.pipeline import check_file
from app.report import write_report
from app.retrieval import connect
from app.scoring import Score, score

runs = int(sys.argv[1]) if len(sys.argv) > 1 else 1
folder = ROOT / "data" / "brochures"
answers = yaml.safe_load((folder / "answers.yaml").read_text(encoding="utf-8"))["brochures"]
totals = {"tuning": Score(), "held_out": Score()}
rows, tokens, seconds = [], 0, 0.0

with connect() as conn:
    for run in range(1, runs + 1):
        for name, expected in answers.items():
            result = check_file(folder / name, conn)
            stem = Path(name).stem  # keep every result: calls are limited, so never waste one
            write_report(result, folder / name, conn, ROOT / "output" / f"{stem}_run{run}_report.docx")
            (ROOT / "output" / f"{stem}_run{run}.json").write_text(
                json.dumps(result.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
            s = score(result.findings, result.not_checked, expected)
            totals[expected["set"]].add(s)
            used = result.usage["input_tokens"] + result.usage["output_tokens"]
            tokens, seconds = tokens + used, seconds + result.usage["seconds"]
            rows.append({"run": run, "file": name, "set": expected["set"], "verdict": result.verdict,
                         "tokens": used, "seconds": round(result.usage["seconds"], 1), **vars(s)})
            print(f"run {run} {name:17} {expected['set']:9} {result.verdict:15} found {s.found}/{s.expected}"
                  f"  false alarms {s.false_alarms}  review {s.needs_review}  not checked {s.not_checked}", flush=True)
            for text in s.missed:
                print(f"      missed: {text}")
            for text in s.wrong:
                print(f"      false alarm: {text}")

show = lambda value: "n/a" if value is None else f"{value:.0%}"
print()
for name, s in totals.items():
    print(f"{name:9} recall {show(s.recall)} ({s.found}/{s.expected})   precision {show(s.precision)}"
          f" ({s.found}/{s.found + s.false_alarms})")
print(f"average per document: {tokens / len(rows):.0f} tokens, {seconds / len(rows):.0f}s (includes waiting for rate limits)")
out = ROOT / "output" / "evaluation.json"
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps({"date": str(date.today()), "model": settings.llm_model, "rows": rows}, indent=2,
                          ensure_ascii=False), encoding="utf-8")
