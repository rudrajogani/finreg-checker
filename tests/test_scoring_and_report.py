from datetime import date

import pytest
from docx import Document

from app.checker import Finding, Result
from app.report import group_findings, write_report
from app.scoring import score

ANSWERS = {
    "violations": [{"rule_id": "A", "also_accept": ["B"], "page": 2, "quote": "We guarantee profit."}],
    "missing": [{"rule_id": "R", "because": "x"}],
    "must_not_flag": [{"page": 2, "quote": "We do not guarantee profit."}],
}


def finding(rule="A", page=2, quote="We guarantee profit.", kind="prohibited", status="violation"):
    return Finding(kind, status, rule, "high", False, "2210(d)(1)(B)", 5, quote, page, "Because.", "Fix it.")


MISSING = finding("R", None, None, "missing")


def test_perfect_answer():
    s = score([finding(), MISSING], [], ANSWERS)
    assert (s.recall, s.precision, s.missed) == (1, 1, [])


def test_accepted_other_rule_counts_but_wrong_rule_or_page_does_not():
    assert score([finding("B")], [], ANSWERS).found == 1
    for bad in (finding("C"), finding(page=3)):
        s = score([bad], [], ANSWERS)
        assert (s.found, s.false_alarms) == (0, 1)


def test_flagging_safe_text_is_a_false_alarm_even_on_the_right_page():
    s = score([finding(quote="We do not guarantee profit.")], [], ANSWERS)
    assert (s.found, s.false_alarms) == (0, 1)


def test_rows_of_one_table_are_one_issue():
    rows = [finding(quote="Row 1"), finding(quote="Row 2")]
    assert group_findings(rows)[0].quotes == ["Row 1", "Row 2"]
    assert score(rows, [], ANSWERS).found == 1


def test_needs_review_is_not_counted_as_found():
    s = score([finding(status="needs_review")], [], ANSWERS)
    assert (s.found, s.false_alarms, s.needs_review) == (0, 0, 1)


class FakeConnection:
    def execute(self, sql, params=None):
        self.rows = [] if "regulation_chunks" in sql else [("FINRA Rule 2210", date(2020, 1, 1), None, "https://x")]
        return self

    def fetchall(self):
        return self.rows


@pytest.mark.parametrize("verdict", ["FAIL", "CHANGES NEEDED", "NEEDS REVIEW", "INCOMPLETE", "PASS"])
def test_report_opens_and_contains_the_evidence(tmp_path, verdict):
    source = tmp_path / "a.pdf"
    source.write_bytes(b"x")
    findings = [finding(quote="Bad\x00 text"), MISSING, finding(page=None, status="needs_review")]
    result = Result("a.pdf", verdict, findings, [{"page": 1, "quote": "q", "reason": "r"}], ["Page 3"], {})
    doc = Document(write_report(result, source, FakeConnection(), tmp_path / "r.docx"))
    text = "\n".join(p.text for p in doc.paragraphs) + "\n".join(c.text for t in doc.tables for r in t.rows for c in r.cells)
    for expected in ("Page 2: Bad text", "2210(d)(1)(B)", "Unknown place", "Page 3", verdict, "EXPIRED"):
        assert expected in text
