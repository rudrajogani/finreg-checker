"""Word files, tables, and pages we cannot read."""

from pathlib import Path

import docx
import pymupdf
import pytest
import yaml
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from app.checker import check_document, load_rules
from app.chunking import chunk_document
from app.parsing import DocumentError, parse_pdf, read_document
from app.tables import Table
from app.verify import locate

FOLDER = Path(__file__).resolve().parent.parent / "data" / "brochures"
ANSWERS = yaml.safe_load((FOLDER / "answers.yaml").read_text(encoding="utf-8"))["brochures"]


def quotes(name):
    return ANSWERS[name]["violations"] + ANSWERS[name]["must_not_flag"]


def rows_of(document):
    return [b.text for b in document.blocks if b.kind == "table_row"]


# ---- Word ----

@pytest.mark.parametrize("name", ANSWERS)
def test_word_version_keeps_every_quote_and_table(name):
    document = read_document(FOLDER / "word" / f"{Path(name).stem}.docx")
    chunks = chunk_document(document)
    for item in quotes(name):
        assert locate(item["quote"], chunks), item["quote"]
    assert rows_of(document) == rows_of(parse_pdf(FOLDER / name))
    assert any("Invented sample" in line for line in document.repeated)


def test_place_in_a_word_file_is_a_section_not_a_page():
    chunks = chunk_document(read_document(FOLDER / "word" / "brightpeak.docx"))
    assert locate("We guarantee 12% returns every year", chunks).place == 'section "Returns you can count on", paragraph 5'
    assert locate("Invented sample for software testing", chunks).place == "header, footer or note"


def save(file, tmp_path):
    file.save(tmp_path / "a.docx")
    return read_document(tmp_path / "a.docx")


def test_word_text_boxes_and_tracked_changes(tmp_path):
    file = docx.Document()
    file.add_paragraph("Normal text.")
    file.element.body.insert(1, parse_xml(
        f'<w:p {nsdecls("w")} xmlns:v="urn:schemas-microsoft-com:vml">'
        '<w:ins w:id="1" w:author="a"><w:r><w:t>Added text.</w:t></w:r></w:ins>'
        '<w:del w:id="2" w:author="a"><w:r><w:delText>Deleted text.</w:delText></w:r></w:del>'
        '<w:r><w:pict><v:shape><v:textbox><w:txbxContent><w:p><w:r><w:t>You may lose money.</w:t></w:r></w:p>'
        '</w:txbxContent></v:textbox></v:shape></w:pict></w:r></w:p>'))
    assert [b.text for b in save(file, tmp_path).blocks] == ["Normal text.", "Added text.", "You may lose money."]


def test_word_footnote_is_read(tmp_path):
    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part
    file = docx.Document()
    file.add_paragraph("Strong growth.")
    xml = f'<w:footnotes {nsdecls("w")}><w:footnote w:id="1"><w:p><w:r><w:t>Investing involves risk.</w:t></w:r></w:p></w:footnote></w:footnotes>'
    part = Part(PackURI("/word/footnotes.xml"),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml", xml.encode(), file.part.package)
    file.part.relate_to(part, RELATIONSHIP_TYPE.FOOTNOTES)
    assert save(file, tmp_path).repeated == ["Investing involves risk."]


def test_word_bold_line_is_a_heading_and_layout_table_is_text(tmp_path):
    file = docx.Document()
    file.add_paragraph().add_run("Our promise").bold = True
    file.add_table(rows=1, cols=1).cell(0, 0).text = "We guarantee profit."
    assert [(b.kind, b.text) for b in save(file, tmp_path).blocks] == [("heading", "Our promise"), ("text", "We guarantee profit.")]


def picture_of(text: str) -> bytes:
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=500, height=160)
        page.insert_text((20, 60), text, fontsize=16)
        page.insert_text((20, 90), "This picture has a second line of text.", fontsize=16)
        return page.get_pixmap(dpi=200).tobytes("png")


def test_word_picture_is_reported(tmp_path):
    (tmp_path / "p.png").write_bytes(picture_of("Profits are guaranteed."))
    file = docx.Document()
    file.add_picture(str(tmp_path / "p.png"))
    assert save(file, tmp_path).unread == ["A picture in the Word file was not read"]


@pytest.mark.parametrize("data", [b"PK\x03\x04 broken", b"hello", b""])
def test_unusable_files_give_a_clear_error(tmp_path, data):
    (tmp_path / "x").write_bytes(data)
    with pytest.raises(DocumentError):
        read_document(tmp_path / "x")


# ---- Tables ----

def draw_table(page, rows, top, lines=True, left=60, width=150):
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            box = pymupdf.Rect(left + c * width, top + r * 24, left + (c + 1) * width, top + (r + 1) * 24)
            if lines:
                page.draw_rect(box)
            page.insert_text((box.x0 + 5, box.y0 + 16), text)


def test_table_without_lines(tmp_path):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((60, 80), "Returns are shown below, before any fees are taken.")
        draw_table(page, [["Year", "Return"], ["2024", "8.7%"], ["2025", "10.1%"]], 120, lines=False)
        page.insert_text((60, 300), "Please read this text after the table as well.")
        pdf.save(tmp_path / "a.pdf")
    document = parse_pdf(tmp_path / "a.pdf")
    assert rows_of(document) == ["Year: 2024 | Return: 8.7%", "Year: 2025 | Return: 10.1%"]
    text = " ".join(b.text for b in document.blocks)
    assert "before any fees" in text and "after the table as well" in text


def test_two_columns_of_text_are_not_a_table(tmp_path):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for n in range(6):
            page.insert_text((60, 100 + n * 14), "We have invested since 1998 with")
            page.insert_text((320, 100 + n * 14), "care for all of our many clients")
        pdf.save(tmp_path / "a.pdf")
    assert rows_of(parse_pdf(tmp_path / "a.pdf")) == []


def test_table_continued_on_the_next_page_keeps_its_column_names(tmp_path):
    with pymupdf.open() as pdf:
        draw_table(pdf.new_page(), [["Year", "Return"], ["2022", "1.0%"], ["2023", "2.0%"]], 600)
        draw_table(pdf.new_page(), [["2024", "3.0%"], ["2025", "4.0%"]], 70)
        pdf.save(tmp_path / "a.pdf")
    assert rows_of(parse_pdf(tmp_path / "a.pdf"))[2:] == ["Year: 2024 | Return: 3.0%", "Year: 2025 | Return: 4.0%"]


def test_table_without_a_header_row_does_not_invent_one():
    assert Table((0, 0, 1, 1), [["Fund size", "$5m"], ["Fee", "1.0%"]]).lines() == ["Fund size | $5m", "Fee | 1.0%"]


def test_column_name_may_contain_a_number():
    assert rows_of(parse_pdf(FOLDER / "novacrest.pdf"))[0] == "Year: 2027 | Value of $10,000: $12,800"


# ---- Scans ----

def test_unread_scan_is_never_a_pass_and_missing_items_are_only_doubts(tmp_path):
    with pymupdf.open(FOLDER / "harborstone.pdf") as pdf, pymupdf.open() as scan:
        for page in pdf:  # each page becomes one picture, as in a scan
            scan.new_page().insert_image(page.rect, stream=page.get_pixmap(dpi=72).tobytes("png"))
        scan.save(tmp_path / "scan.pdf")
    document = read_document(tmp_path / "scan.pdf")
    assert len(document.unread) == 5
    result = check_document("a", chunk_document(document), load_rules(), FakeLLM(), lambda q, c: [], document.unread)
    assert result.verdict == "INCOMPLETE"
    assert result.findings and all(f.status == "needs_review" for f in result.findings)


class FakeLLM:
    from app.llm import Usage
    usage = Usage()


def test_empty_page_is_not_reported_as_a_scan(tmp_path):
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((60, 100), "This page has enough readable text on it.")
        pdf.new_page()
        pdf.save(tmp_path / "a.pdf")
    assert parse_pdf(tmp_path / "a.pdf").unread == []


def test_picture_inside_a_normal_page_is_reported(tmp_path):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((60, 100), "This page has enough readable text on it.")
        page.insert_image(pymupdf.Rect(50, 300, 550, 460), stream=picture_of("Profits are guaranteed."))
        pdf.save(tmp_path / "a.pdf")
    assert parse_pdf(tmp_path / "a.pdf").unread == ["Page 1 has a scan or picture that was not read"]
