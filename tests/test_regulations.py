import pytest

from app.regulations import CFR_LEVELS, FINRA_LEVELS, FOLDER, build_provisions, load_manifest, load_provisions, next_path


@pytest.mark.parametrize("current, marker, levels, expected", [
    (["h"], "i", CFR_LEVELS, ["i"]),                                    # letter i, after h
    (["d", "1", "F"], "i", FINRA_LEVELS, ["d", "1", "F", "i"]),         # roman one
    (["d", "1", "F", "iii"], "2", FINRA_LEVELS, ["d", "2"]),            # back up two levels
    (["e", "1", "i", "C"], "1", CFR_LEVELS, ["e", "1", "i", "C", "1"]),
    (["c", "2"], "9", FINRA_LEVELS, None),                              # does not fit: plain text
])
def test_next_path(current, marker, levels, expected):
    assert next_path(current, marker, levels) == expected


def test_context_keeps_the_parent_sentence():
    result = build_provisions("1", [("(a) An advertisement may not:", None), ("(1) Include lies.", None)], CFR_LEVELS)
    assert (result[1].citation, result[1].text) == ("1(a)(1)", "Include lies.")
    assert "An advertisement may not:" in result[1].context


def test_marker_after_a_short_title_is_found():
    result = build_provisions("1", [("(a) Rules.", None), ("(1) Exemptions. (i) A small firm.", None)], CFR_LEVELS)
    assert [p.citation for p in result] == ["1(a)", "1(a)(1)", "1(a)(1)(i)"]


@pytest.mark.parametrize("reg_id, citation, words", [
    ("finra_2210", "2210(d)(1)(B)", "false, exaggerated, unwarranted, promissory"),
    ("finra_2210", "2210(d)(6)(B)(ii)", "no guarantee of future performance"),
    ("sec_marketing", "206(4)-1(a)(5)", "specific investment advice"),
    ("sec_marketing", "206(4)-1(d)(1)", "gross performance"),
    ("can_spam", "316.2(p)", "Valid physical postal address"),
])
def test_known_citations_have_the_right_text(reg_id, citation, words):
    path = load_manifest()[reg_id]["file"]
    if reg_id == "finra_2210" and not (load_provisions.__globals__["FOLDER"] / path).exists():
        pytest.skip("the FINRA PDF is not shared with the project")
    provisions = load_provisions(path)
    assert len({p.citation for p in provisions}) == len(provisions)
    assert words in next(p.text for p in provisions if p.citation == citation)


@pytest.mark.parametrize("name", ["can_spam_16cfr316", "sec_206_4_1"])
def test_the_pdf_gives_the_same_paragraphs_as_the_xml(name):
    """The XML labels every paragraph, so it is the answer key for the PDF reader."""
    if not (FOLDER / f"{name}.pdf").exists():
        pytest.skip("PDF files are not shared with the project")
    from_xml, from_pdf = load_provisions(f"{name}.xml"), load_provisions(f"{name}.pdf")
    assert [(p.citation, p.text, p.context) for p in from_pdf] == [(p.citation, p.text, p.context) for p in from_xml]
    assert all(p.page for p in from_pdf)
