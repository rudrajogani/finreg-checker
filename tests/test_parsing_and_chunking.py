from pathlib import Path

import pymupdf
import pytest
import yaml

from app.chunking import chunk_document
from app.parsing import Block, Document, parse_pdf

FOLDER = Path(__file__).resolve().parent.parent / "data" / "brochures"
ANSWERS = yaml.safe_load((FOLDER / "answers.yaml").read_text(encoding="utf-8"))["brochures"]


def make_pdf(path: Path, pages: list[list[tuple[float, str]]]) -> Path:
    """A small PDF from (height on page, text) pairs."""
    with pymupdf.open() as pdf:
        for lines in pages:
            page = pdf.new_page()
            for y, text in lines:
                page.insert_text((60, y), text)
        pdf.save(path)
    return path


@pytest.mark.parametrize("filename", ANSWERS)
def test_every_known_quote_survives_with_its_page(filename):
    """If parsing or chunking loses a quote, the AI can never find it."""
    chunks = chunk_document(parse_pdf(FOLDER / filename))
    for item in ANSWERS[filename]["violations"] + ANSWERS[filename]["must_not_flag"]:
        assert any(item["quote"] in c.text and c.page_start <= item["page"] <= c.page_end for c in chunks), item["quote"]


def test_table_rows_keep_their_column_names():
    rows = [b.text for b in parse_pdf(FOLDER / "harborstone.pdf").blocks if b.kind == "table_row"]
    assert rows[0] == "Period: 1 year | Gross return: 7.1% | Net return: 6.4%"
    assert len(rows) == 3


def test_repeated_footer_is_removed_from_pages_but_kept_once(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [
        [(200, f"Body text number {n}."), (820, f"Investing involves risk. Page {n}")] for n in range(1, 5)
    ])
    doc = parse_pdf(pdf)
    assert all("involves risk" not in b.text for b in doc.blocks)
    assert doc.repeated == ["Investing involves risk. Page 1"]
    assert sum("involves risk" in c.text for c in chunk_document(doc)) == 1


def test_margin_text_on_one_page_is_not_treated_as_a_footer(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [[(200, "Body."), (820, "Profits are certain.")], [(200, "More.")], [(200, "End.")]])
    assert any(b.text == "Profits are certain." for b in parse_pdf(pdf).blocks)


def doc(*blocks: Block) -> Document:
    return Document("test", 9, list(blocks))


def test_long_section_is_split_with_overlap_between_sentences():
    sentences = [f"Sentence number {n} has six words." for n in range(20)]
    chunks = chunk_document(doc(Block("text", " ".join(sentences), 1)), max_words=30, overlap_words=6)
    assert len(chunks) > 1
    assert all(len(c.text.split()) <= 30 for c in chunks)
    for before, after in zip(chunks, chunks[1:]):
        assert before.sentences[-1] == after.sentences[0]
    assert {s.text for c in chunks for s in c.sentences} == set(sentences)  # nothing lost


def test_sentence_split_across_pages_is_joined():
    chunks = chunk_document(doc(Block("text", "We promise that you", 1), Block("text", "will never lose money.", 2)))
    assert chunks[0].text == "We promise that you will never lose money."


def test_heading_starts_a_new_chunk_and_is_kept():
    chunks = chunk_document(doc(
        Block("heading", "Guaranteed profits", 1), Block("heading", "Fees", 2), Block("text", "Fees are low.", 2)))
    assert [(c.text, c.page_start) for c in chunks] == [("Guaranteed profits", 1), ("Fees\nFees are low.", 2)]


def test_overlap_must_be_smaller_than_chunk():
    with pytest.raises(ValueError):
        chunk_document(doc(Block("text", "Hello.", 1)), max_words=10, overlap_words=10)
