"""The answer list is only useful if it matches the PDFs, so check it against them."""

from pathlib import Path

import pymupdf
import pytest
import yaml

FOLDER = Path(__file__).resolve().parent.parent / "data" / "brochures"
ANSWERS = yaml.safe_load((FOLDER / "answers.yaml").read_text(encoding="utf-8"))
RULES = ANSWERS["rules_in_scope"]


def page_texts(filename: str) -> list[str]:
    with pymupdf.open(FOLDER / filename) as pdf:
        return [" ".join(page.get_text().split()) for page in pdf]


@pytest.mark.parametrize("filename", ANSWERS["brochures"])
def test_quotes_are_on_the_stated_page(filename):
    expected, pages = ANSWERS["brochures"][filename], page_texts(filename)
    assert len(pages) == expected["pages"]
    for item in expected["violations"] + expected["must_not_flag"]:
        assert item["quote"] in pages[item["page"] - 1], item["quote"]


@pytest.mark.parametrize("filename", ANSWERS["brochures"])
def test_rule_ids_are_in_scope_and_the_right_type(filename):
    expected = ANSWERS["brochures"][filename]
    for item in expected["violations"]:
        assert {item["rule_id"], *item["also_accept"]} <= set(RULES["prohibited"])
    for item in expected["missing"]:
        assert item["rule_id"] in RULES["required"]


@pytest.mark.parametrize("filename, present", [("brightpeak.pdf", False), ("harborstone.pdf", True), ("novacrest.pdf", True)])
def test_risk_warning_is_present_only_where_expected(filename, present):
    assert ("involves risk" in " ".join(page_texts(filename))) is present
