"""Step 6a: turn a result into a Word report a compliance officer can act on."""

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import psycopg
from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from app.checker import Finding, Result
from app.config import settings
from app.retrieval import get_provisions

COLOURS = {"FAIL": "B42318", "CHANGES NEEDED": "B54708", "NEEDS REVIEW": "B54708", "INCOMPLETE": "475467", "PASS": "067647"}
MEANING = {
    "FAIL": "At least one serious problem was found. Do not publish this document.",
    "CHANGES NEEDED": "Problems were found that should be fixed before publishing.",
    "NEEDS REVIEW": "Nothing was confirmed, but a person must decide on some points.",
    "INCOMPLETE": "Part of the document could not be checked, so this is not a clean result.",
    "PASS": "No problems were found for the rules checked.",
}


@dataclass
class Issue:
    """Findings with the same rule, page and citation are one issue, such as three rows of one table."""
    first: Finding
    quotes: list[str]
    reasons: list[str]


def group_findings(findings: list[Finding]) -> list[Issue]:
    issues: dict[tuple, Issue] = {}
    for f in findings:
        # Without a page (an unproven quote) nothing links two findings, so keep them apart.
        key = (f.kind, f.status, f.rule_id, f.citation, _section(f) or f.quote)
        issue = issues.setdefault(key, Issue(f, [], []))
        if f.quote and f.quote not in issue.quotes:
            issue.quotes.append(f.quote)
        if f.reason not in issue.reasons:
            issue.reasons.append(f.reason)
    return list(issues.values())


def place(f: Finding) -> str:
    return f.place or (f"page {f.page}" if f.page else "unknown place")


def _section(f: Finding) -> str:
    """Rows of one Word table have different paragraph numbers but belong to one section."""
    return f.place.split(", paragraph")[0] or (f"page {f.page}" if f.page else "")


def write_report(result: Result, checked_file: Path, conn: psycopg.Connection, out: Path) -> Path:
    issues = group_findings(result.findings)
    confirmed = [i for i in issues if i.first.status == "violation"]
    unsure = [i for i in issues if i.first.status == "needs_review"]
    provisions = {m.citation: m for m in get_provisions(conn, [f.citation for f in result.findings])}
    regulations = conn.execute("SELECT name, valid_to, retrieved_as_of, source FROM regulations"
                               " WHERE 'brochure' = ANY(applies_to) ORDER BY name").fetchall()

    doc = Document()
    for section in doc.sections:
        section.left_margin = section.right_margin = Cm(2)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)

    doc.add_heading("Compliance check report", level=0)
    doc.add_paragraph(_clean(result.source)).runs[0].bold = True

    box = doc.add_table(rows=1, cols=1)
    cell = box.rows[0].cells[0]
    _shade(cell, COLOURS[result.verdict])
    verdict = cell.paragraphs[0].add_run(result.verdict)
    verdict.bold, verdict.font.size, verdict.font.color.rgb = True, Pt(18), RGBColor(255, 255, 255)
    meaning = cell.add_paragraph().add_run(MEANING[result.verdict])
    meaning.font.color.rgb = RGBColor(255, 255, 255)

    doc.add_heading("Summary", level=1)
    _table(doc, ["Result", "Count"], [
        ["Confirmed problems", str(len(confirmed))],
        ["Need a person to decide", str(len(unsure))],
        ["Parts not checked", str(len(result.not_checked))],
    ], [12, 5])

    if result.not_checked:
        doc.add_heading("Not checked", level=1)
        for item in result.not_checked:
            doc.add_paragraph(_clean(item), style="List Bullet")
    if confirmed:
        doc.add_heading("Confirmed problems", level=1)
        for number, issue in enumerate(confirmed, start=1):
            _add_issue(doc, number, issue, provisions)
    if unsure:
        doc.add_heading("Needs a person to decide", level=1)
        for number, issue in enumerate(unsure, start=1):
            _add_issue(doc, number, issue, provisions)
    if result.dismissed:
        doc.add_heading("Flagged at first, then dismissed", level=1)
        doc.add_paragraph("Listed so that a reviewer can disagree.")
        _table(doc, ["Place", "Text", "Why it was dismissed"],
               [[d.get("place") or f"page {d['page']}", d["quote"], d["reason"]] for d in result.dismissed], [3, 6.5, 7.5])

    doc.add_heading("How this check was done", level=1)
    _table(doc, ["Item", "Detail"], [
        ["Checked on", datetime.now().strftime("%d %B %Y, %H:%M")],
        ["File fingerprint (SHA-256)", hashlib.sha256(checked_file.read_bytes()).hexdigest()],
        ["AI model", settings.llm_model],
        *[[name, _version(valid_to, as_of) + f"\n{source}"] for name, valid_to, as_of, source in regulations],
    ], [5, 12])
    note = doc.add_paragraph()
    note.paragraph_format.space_before = Pt(10)
    note.add_run("This report was made by an automated tool that checks a limited set of rules. It can miss problems and "
                 "is not legal advice. A qualified person should review it before any decision.").italic = True

    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return out


def _add_issue(doc, number: int, issue: Issue, provisions: dict) -> None:
    f = issue.first
    title = "Missing information" if f.kind == "missing" else "Problem in the text"
    doc.add_heading(f"{number}. {title} ({f.severity})", level=2)
    for quote in issue.quotes:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.8)
        p.paragraph_format.keep_with_next = True
        where = f"Needed because of {place(f)}: " if f.kind == "missing" else f"{place(f)[0].upper()}{place(f)[1:]}: "
        p.add_run(where).bold = True
        run = p.add_run(_clean(quote))
        if f.kind == "prohibited":
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    _line(doc, "Why", issue.reasons[0])  # for grouped rows the reasons say the same thing
    m = provisions.get(f.citation)
    page = f", page {f.regulation_page} of our copy" if f.regulation_page else ""
    _line(doc, "Regulation", f"{m.regulation if m else ''}, paragraph {f.citation}{page}".lstrip(", "))
    _line(doc, "Suggested fix", f.fix)


def _line(doc, label: str, text: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(3)
    p.add_run(f"{label}: ").bold = True
    p.add_run(_clean(text))


def _version(valid_to: date | None, as_of: date | None) -> str:
    if valid_to:
        return f"Valid until {valid_to}" + (" (EXPIRED: check the new version)" if valid_to < date.today() else "")
    return f"Copy from {as_of}"


def _table(doc, header: list[str], rows: list[list[str]], widths_cm: list[float]) -> None:
    table = doc.add_table(rows=1, cols=len(header), style="Table Grid")
    table.autofit = False
    for cell, text in zip(table.rows[0].cells, header):
        cell.paragraphs[0].add_run(text).bold = True
        _shade(cell, "E4E7EC")
    for row in rows:
        for cell, text in zip(table.add_row().cells, row):
            cell.text = _clean(text)
    for row in table.rows:
        for cell, width in zip(row.cells, widths_cm):
            cell.width = Cm(width)


def _shade(cell, colour: str) -> None:
    shade = OxmlElement("w:shd")
    for name, value in (("val", "clear"), ("color", "auto"), ("fill", colour)):
        shade.set(qn(f"w:{name}"), value)
    cell._tc.get_or_add_tcPr().append(shade)


def _clean(text: str) -> str:
    """Word files cannot hold control characters, which PDFs sometimes contain."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", text)
