"""These tests use a fake AI: free, fast, and able to misbehave on purpose."""

import json

import httpx
import pytest

from app.checker import check_document, load_rules
from app.chunking import chunk_document
from app.llm import LLM, LLMError, Usage
from app.parsing import Block, Document
from app.verify import locate

RULES = load_rules()
PROMISE, RISK, FIRM = "FINRA-2210(d)(1)(B)", "FINRA-2210(d)(1)(D)-risk", "FINRA-2210(d)(3)"
NAME = {"rule_id": FIRM, "kind": "evidence", "quote": "Acme Securities LLC"}
WARNING = {"rule_id": RISK, "kind": "evidence", "quote": "Investing involves risk."}
YES = {"confirmed": True, "rule_id": PROMISE, "paragraph": 1, "reason": "Promises profit."}
TEXT = "Offered by Acme Securities LLC. We guarantee profits. Investing involves risk."


class FakeLLM:
    """Gives prepared answers in order. An exception in the list is raised."""

    def __init__(self, *answers):
        self.answers, self.usage = list(answers), Usage()

    def ask(self, system, user, answer, context=None):
        value = self.answers.pop(0)
        if isinstance(value, Exception):
            raise value
        return answer.model_validate(value, context=context)


def make_chunks(*pages: str):
    return chunk_document(Document("test.pdf", len(pages), [Block("text", t, n) for n, t in enumerate(pages, 1)]))


def run(chunks, *answers):
    return check_document("test.pdf", chunks, RULES, FakeLLM(*answers), lambda q, cs: [(c, "text", 5) for c in cs])


def scan(*violations, required=(NAME, WARNING)):
    return {"violations": [{"rule_id": PROMISE, "quote": q, "problem": "promissory claim"} for q in violations],
            "required": list(required)}


def test_confirmed_violation_has_quote_page_and_citation():
    result = run(make_chunks("Welcome to the fund.", TEXT), scan("We guarantee profits."), YES)
    finding = result.findings[0]
    assert (finding.quote, finding.page, finding.citation) == ("We guarantee profits.", 2, "2210(d)(1)(B)")
    assert result.verdict == "FAIL"


def test_invented_quote_is_never_reported_as_a_violation():
    result = run(make_chunks(TEXT), scan("We promise to double your money."))
    assert [f.status for f in result.findings] == ["needs_review"]
    assert result.verdict == "NEEDS REVIEW"


def test_rejected_by_second_check_is_dismissed_not_hidden():
    result = run(make_chunks(TEXT), scan("We guarantee profits."), {"confirmed": False, "reason": "Not a claim."})
    assert (result.verdict, result.findings, len(result.dismissed)) == ("PASS", [], 1)


def test_missing_risk_warning_is_found_by_code():
    result = run(make_chunks("Offered by Acme Securities LLC."), scan(required=[NAME]))
    assert [(f.kind, f.rule_id) for f in result.findings] == [("missing", RISK)]
    assert result.verdict == "CHANGES NEEDED"


def test_testimonial_rules_apply_only_when_there_is_a_testimonial():
    trigger = {"rule_id": "FINRA-2210(d)(6)(B)(i)", "kind": "trigger", "quote": "We guarantee profits."}
    assert run(make_chunks(TEXT), scan()).findings == []
    assert run(make_chunks(TEXT), scan(required=[NAME, WARNING, trigger])).findings[0].rule_id == trigger["rule_id"]


def test_invented_evidence_does_not_hide_a_missing_warning():
    fake = {**WARNING, "quote": "Please read our risk warning."}
    finding = run(make_chunks("Offered by Acme Securities LLC."), scan(required=[NAME, fake])).findings[0]
    assert (finding.rule_id, finding.status) == (RISK, "needs_review")


def test_ai_outage_is_incomplete_never_a_pass():
    result = run(make_chunks(TEXT), LLMError("service down"))
    assert result.verdict == "INCOMPLETE"
    assert result.not_checked and all(f.status == "needs_review" for f in result.findings)


def test_failed_second_check_goes_to_a_person():
    result = run(make_chunks(TEXT), scan("We guarantee profits."), LLMError("timeout"))
    assert [f.status for f in result.findings] == ["needs_review"]


def test_same_sentence_flagged_twice_is_judged_once():
    result = run(make_chunks(TEXT), scan("We guarantee profits.", "guarantee profits"), YES)
    assert len(result.findings) == 1


def test_locate_ignores_quote_marks_and_spacing_and_returns_the_full_sentence():
    chunks = make_chunks("Hello there. We do not “guarantee” returns.")
    assert locate('"guarantee"  returns', chunks).text == "We do not “guarantee” returns."
    assert locate("guarantee big returns", chunks) is None
    assert locate("We", chunks) is None


# ---- the real client, with a fake server ----

def client(*replies, **kwargs) -> LLM:
    queue = list(replies)
    return LLM(transport=httpx.MockTransport(lambda request: queue.pop(0)), **kwargs)


def reply(content) -> httpx.Response:
    text = content if isinstance(content, str) else json.dumps(content)
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}})


def ask(llm):
    from app.checker import ConfirmAnswer
    return llm.ask("s", "u", ConfirmAnswer, {"rules": {PROMISE}, "paragraphs": 5})


def test_bad_json_gets_one_correction():
    llm = client(reply("not json"), reply(YES))
    assert ask(llm).confirmed and llm.usage.calls == 2


def test_paragraph_outside_the_list_is_rejected():
    with pytest.raises(LLMError, match="invalid answer twice"):
        ask(client(reply({**YES, "paragraph": 9}), reply({**YES, "paragraph": 9})))


def test_rate_limit_is_retried_but_a_daily_limit_is_not(monkeypatch):
    monkeypatch.setattr("app.llm.time.sleep", lambda s: None)
    assert ask(client(httpx.Response(429, headers={"retry-after": "3"}), reply(YES))).confirmed
    with pytest.raises(LLMError, match="429"):
        ask(client(httpx.Response(429, headers={"retry-after": "3600"})))


def test_wrong_key_fails_at_once():
    with pytest.raises(LLMError, match="401") as error:
        ask(client(httpx.Response(401, text="bad key for org_secret")))
    assert "org_secret" not in str(error.value)  # raw errors must not reach a report
