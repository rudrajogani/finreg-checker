"""Step 5: the AI finds possible problems, and code decides what we may report.

1. Scan      the AI reads EVERY chunk against the rules (no top-5 search here: it could miss one)
2. Verify    code checks each quote exists, and finds its page
3. Retrieve  we search the regulations with the AI's formal description of the problem
4. Confirm   the AI judges the sentence again, now with the regulation text in front of it
5. Missing   code compares what was required with what was found in the WHOLE document
6. Verdict   code decides, from the severities
"""

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Literal

import yaml
from pydantic import BaseModel, ValidationInfo, field_validator, model_validator

from app.chunking import Chunk
from app.config import ROOT
from app.llm import LLM, LLMError
from app.prompts import CONFIRM_SYSTEM, SCAN_SYSTEM, confirm_message, scan_message
from app.verify import Located, locate

# Chunks sent together. Measured: 400 words found 6 of 7 planted problems, 120 found all 7,
# for about twice the tokens. In compliance a missed problem costs more than the tokens.
BATCH_WORDS = 120
MAX_PARAGRAPH_CHARS = 700  # of each regulation paragraph shown to the AI


class Rule(BaseModel):
    id: str
    type: Literal["prohibited", "required"]
    citation: str
    severity: Literal["critical", "high", "medium", "low"]
    hard_fail: bool
    description: str
    fix: str
    when: str | None = None
    evidence: str | None = None


# ---- What the AI must answer. Anything else is rejected. ----

class ScanViolation(BaseModel):
    rule_id: str
    quote: str
    problem: str

    @field_validator("rule_id")
    @classmethod
    def known(cls, value: str, info: ValidationInfo) -> str:
        if value not in info.context["prohibited"]:
            raise ValueError(f"{value} is not a PROHIBITED rule id from the list")
        return value


class ScanRequired(BaseModel):
    rule_id: str
    kind: Literal["trigger", "evidence"]
    quote: str

    @field_validator("rule_id")
    @classmethod
    def known(cls, value: str, info: ValidationInfo) -> str:
        if value not in info.context["required"]:
            raise ValueError(f"{value} is not a REQUIRED rule id from the list")
        return value


class ScanAnswer(BaseModel):
    violations: list[ScanViolation]
    required: list[ScanRequired]


class ConfirmAnswer(BaseModel):
    confirmed: bool
    rule_id: str | None = None
    paragraph: int | None = None  # a number is safer than a citation: nothing to miscopy
    reason: str

    @model_validator(mode="after")
    def from_the_lists(self, info: ValidationInfo) -> "ConfirmAnswer":
        if self.confirmed:
            if self.rule_id not in info.context["rules"]:
                raise ValueError("rule_id must be one of the possible rules")
            if self.paragraph is None or not 1 <= self.paragraph <= info.context["paragraphs"]:
                raise ValueError(f"paragraph must be a number from 1 to {info.context['paragraphs']}")
        return self


# ---- What we report ----

@dataclass
class Finding:
    kind: Literal["prohibited", "missing"]
    status: Literal["violation", "needs_review"]
    rule_id: str
    severity: str
    hard_fail: bool
    citation: str
    regulation_page: int | None
    quote: str | None  # for a missing item: the text that made it required
    page: int | None
    reason: str
    fix: str
    place: str = ""  # for people: "page 2", or a section and paragraph in a Word file


@dataclass
class Result:
    source: str
    verdict: str
    findings: list[Finding]
    dismissed: list[dict]    # flagged at first, then rejected: kept so a person can check
    not_checked: list[str]   # sections the AI failed on: never silently treated as fine
    usage: dict

    def to_dict(self) -> dict:
        return asdict(self)


# (query, always include this citation) -> [(citation, text, page)]
Retriever = Callable[[str, list[str]], list[tuple[str, str, int | None]]]


def load_rules(path: Path = ROOT / "data" / "rules.yaml") -> list[Rule]:
    return [Rule(**r) for r in yaml.safe_load(path.read_text(encoding="utf-8"))]


def check_document(source: str, chunks: list[Chunk], rules: list[Rule], llm: LLM, retrieve: Retriever,
                   unread: list[str] | None = None) -> Result:
    by_id = {r.id: r for r in rules}
    allowed = {kind: {r.id for r in rules if r.type == kind} for kind in ("prohibited", "required")}

    flagged: list[tuple[Located, list[ScanViolation]]] = []
    seen: dict[tuple[str, str], list[Located]] = {}    # (rule, trigger or evidence) -> where
    unproven: dict[tuple[str, str], str] = {}          # the same, but the quote was not found
    findings: list[Finding] = []
    dismissed: list[dict] = []
    # Parts that could not be read count from the start: a "missing" warning may be on that very page.
    not_checked: list[str] = list(unread or [])

    for batch in _batches(chunks):
        try:
            text = "\n\n".join(c.text for c in batch)
            answer = llm.ask(SCAN_SYSTEM, scan_message(rules, text), ScanAnswer, allowed)
        except LLMError as exc:
            not_checked += [f"{c.section or 'Section'} ({c.place(c.sentences[0])}): {exc}" for c in batch]
            continue
        for item in answer.violations:
            where = locate(item.quote, batch)
            if where is None:
                findings.append(_unverified(item, by_id[item.rule_id]))
            else:
                _add_flag(flagged, where, item)
        for item in answer.required:
            key = (item.rule_id, item.kind)
            if where := locate(item.quote, batch):
                seen.setdefault(key, []).append(where)
            else:
                unproven[key] = item.quote

    for where, items in flagged:
        _confirm(where, items, by_id, llm, retrieve, findings, dismissed)
    findings += _missing(rules, seen, unproven, bool(not_checked), retrieve)

    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    findings.sort(key=lambda f: (f.status != "violation", order[f.severity], f.page or 0))
    return Result(source, decide_verdict(findings, not_checked), findings, dismissed, not_checked, asdict(llm.usage))


def decide_verdict(findings: list[Finding], not_checked: list[str]) -> str:
    """Plain code, so the same findings always give the same verdict."""
    violations = [f for f in findings if f.status == "violation"]
    if any(f.hard_fail for f in violations):
        return "FAIL"
    if not_checked:
        return "INCOMPLETE"
    if violations:
        return "CHANGES NEEDED"
    return "NEEDS REVIEW" if findings else "PASS"


def _batches(chunks: list[Chunk]) -> list[list[Chunk]]:
    batches: list[list[Chunk]] = []
    words = 0
    for chunk in chunks:
        size = len(chunk.text.split())
        if not batches or words + size > BATCH_WORDS:
            batches.append([])
            words = 0
        batches[-1].append(chunk)
        words += size
    return batches


def _add_flag(flagged: list, where: Located, item: ScanViolation) -> None:
    """One sentence flagged under two rules is one problem to judge, not two."""
    for existing, items in flagged:
        if existing.overlaps(where) or existing.text == where.text:
            items.append(item)
            return
    flagged.append((where, [item]))


def _confirm(where, items, by_id, llm, retrieve, findings, dismissed) -> None:
    rules = [by_id[i] for i in dict.fromkeys(item.rule_id for item in items)]
    problem = " ".join(dict.fromkeys(item.problem for item in items))
    # Query rewriting: we search with the formal description, not with the sales language.
    paragraphs = retrieve(problem, [r.citation for r in rules])
    message = confirm_message(where.chunk.text, where.text, rules,
                              [(c, t[:MAX_PARAGRAPH_CHARS]) for c, t, _ in paragraphs])
    try:
        answer = llm.ask(CONFIRM_SYSTEM, message, ConfirmAnswer,
                         {"rules": {r.id for r in rules}, "paragraphs": len(paragraphs)})
    except LLMError as exc:
        rule = rules[0]
        findings.append(_finding(rule, "prohibited", "needs_review", where, rule.citation,
                                 _page_of(rule.citation, paragraphs), f"The second check failed, so a person must decide: {exc}"))
        return
    if not answer.confirmed:
        dismissed.append({"quote": where.text, "page": _page(where), "place": where.place, "rule_ids": [r.id for r in rules], "reason": answer.reason})
        return
    citation, _, regulation_page = paragraphs[answer.paragraph - 1]
    findings.append(_finding(by_id[answer.rule_id], "prohibited", "violation", where,
                             citation, regulation_page, answer.reason))


def _page_of(citation: str, paragraphs: list[tuple[str, str, int | None]]) -> int | None:
    return next((page for c, _, page in paragraphs if c == citation), None)


def _missing(rules, seen, unproven, incomplete: bool, retrieve) -> list[Finding]:
    result = []
    for rule in rules:
        triggers = seen.get((rule.id, "trigger"), [])
        if rule.type != "required" or (rule.when and not triggers) or seen.get((rule.id, "evidence")):
            continue
        # Only say "missing" when we truly looked everywhere and nothing is in doubt.
        doubt = None
        if incomplete:
            doubt = "Part of the document was not checked, so it may be there."
        elif quote := unproven.get((rule.id, "evidence")):
            doubt = f"The AI reported this text, but it is not in the document: {quote!r}"
        trigger = triggers[0] if triggers else None
        page = _page_of(rule.citation, retrieve("", [rule.citation]))
        result.append(_finding(
            rule, "missing", "needs_review" if doubt else "violation", trigger,
            rule.citation, page, f"Not found: {rule.description}" + (f" {doubt}" if doubt else "")))
    return result


def _unverified(item: ScanViolation, rule: Rule) -> Finding:
    return _finding(rule, "prohibited", "needs_review", item.quote, rule.citation, None,
                    "The AI gave this quote, but it is not in the document. A person must check.")


def _page(where: Located) -> int | None:
    return where.page if where.chunk.unit == "page" else None


def _finding(rule: Rule, kind, status, where: Located | str | None, citation, regulation_page, reason) -> Finding:
    """`where` is a place in the document, or only the text of a quote that we could not find."""
    found = isinstance(where, Located)
    return Finding(kind, status, rule.id, rule.severity, rule.hard_fail, citation, regulation_page,
                   where.text if found else where, _page(where) if found else None, reason, rule.fix,
                   where.place if found else "")
