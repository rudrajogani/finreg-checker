"""Step 6b: compare what the checker reported with the correct answers.

Matching: a finding is correct if its page and rule match an expected problem (the main
rule or an `also_accept` one). A missing item has no page, so only the rule must match.
Two findings about the same expected problem count once.
Limit: the wrong sentence on the right page, under the right rule, would count as correct.
"""

from dataclasses import dataclass, field

from app.checker import Finding
from app.report import group_findings, place
from app.verify import normalise


@dataclass
class Score:
    expected: int = 0
    found: int = 0
    false_alarms: int = 0
    needs_review: int = 0
    not_checked: int = 0
    missed: list[str] = field(default_factory=list)
    wrong: list[str] = field(default_factory=list)

    def add(self, other: "Score") -> None:
        for name, value in vars(other).items():
            setattr(self, name, getattr(self, name) + value)

    @property
    def recall(self) -> float | None:
        return self.found / self.expected if self.expected else None

    @property
    def precision(self) -> float | None:
        reported = self.found + self.false_alarms
        return self.found / reported if reported else None


def score(findings: list[Finding], not_checked: list[str], answers: dict) -> Score:
    expected = [("prohibited", {v["rule_id"], *v["also_accept"]}, v["page"], v["quote"]) for v in answers["violations"]]
    expected += [("missing", {m["rule_id"]}, None, f"missing {m['rule_id']}") for m in answers["missing"]]
    allowed_text = [normalise(item["quote"]) for item in answers["must_not_flag"]]

    result = Score(expected=len(expected), not_checked=len(not_checked))
    matched: set[int] = set()
    for issue in group_findings(findings):
        f = issue.first
        if f.status == "needs_review":  # honest, but not a find: counted on its own
            result.needs_review += 1
            continue
        flagged_safe_text = f.kind == "prohibited" and any(s in normalise(q) for s in allowed_text for q in issue.quotes)
        hits = [i for i, (kind, rules, page, text) in enumerate(expected)
                if kind == f.kind and f.rule_id in rules and (
                    page in (None, f.page)
                    # Word files have no pages, so there the quote itself must match.
                    or (f.page is None and any(normalise(text) in normalise(q) for q in issue.quotes)))]
        if not hits or flagged_safe_text:
            result.false_alarms += 1
            result.wrong.append(f"{f.rule_id}, {place(f)}: {issue.quotes[0] if issue.quotes else f.reason}")
            continue
        # Two expected problems can fit (same page, same rule): use the one whose quote matches.
        best = [i for i in hits if any(normalise(expected[i][3]) in normalise(q) for q in issue.quotes)] or \
               [i for i in hits if i not in matched] or hits
        matched.update(best)
    result.found = len(matched)
    result.missed = [text for i, (*_, text) in enumerate(expected) if i not in matched]
    return result
