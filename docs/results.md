# Accuracy results (25 December 2026)

Model: `openai/gpt-oss-120b` on Groq. Two full runs over five invented brochures.

| Set | Recall (problems found) | Precision (reports that were right) |
|---|---|---|
| Tuning: 3 brochures used while improving the checker | 21 of 22 (95%) | 21 of 21 |
| **Held out: 2 brochures never used for tuning** | **8 of 10 (80%)** | **8 of 8** |

The held-out result is the fairer one. Both runs use the same 5 held-out problems, so 10 is not 10 different problems.

## What it missed
- Larkmere, both runs: the testimonial has one required warning but not the second ("no guarantee").
  Cause not confirmed yet: the daily request limit stopped the investigation.
- NovaCrest, run 1 only: the hand-picked winning investments. Run 2 found it, so results vary between runs.

## Limits
- Very small, invented sample. The answers were decided by the project author, not a compliance expert.
- Quillfield in run 2 was INCOMPLETE because Groq's 100 requests a day ran out. It had nothing to find, so recall
  is unaffected, but its false alarms were measured only once.
- A finding counts as correct if the page and rule match, even if it quotes a different sentence.
- About 34 seconds per document, including waiting for rate limits.
