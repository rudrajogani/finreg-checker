"""Steps 3a and 8: turn a file into clean blocks of text that remember their page.

PyMuPDF reads the text. pdfplumber reads the tables, because plain text extraction turns
a table into loose words and loses which number belongs to which column. Scanned pages and
large pictures are not read, but always reported. Word files are read in app/word.py.
"""

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import pdfplumber
import pymupdf

from app.tables import Table, Word, aligned_tables

# pdfminer (inside pdfplumber) warns about harmless font details in browser-made PDFs.
logging.getLogger("pdfminer").setLevel(logging.ERROR)

MIN_CHARS_PER_PAGE = 20  # fewer than this usually means the page is a scan
MARGIN = 0.07            # headers and footers live in the top and bottom 7% of a page
MIN_PICTURE = 0.05       # pictures covering less than 5% of a page are logos and icons

Kind = Literal["heading", "text", "table_row"]


class DocumentError(Exception):
    """The file itself is the problem. The message is safe to show to the user."""


@dataclass
class Block:
    kind: Kind
    text: str
    page: int  # starts at 1. In a Word file: the paragraph number


@dataclass
class Document:
    source: str
    page_count: int
    blocks: list[Block]
    # Header and footer lines, kept once. We must not throw them away: a firm may put
    # its risk warning in the footer, and we would wrongly report it as missing.
    repeated: list[str] = field(default_factory=list)
    unit: Literal["page", "paragraph"] = "page"
    unread: list[str] = field(default_factory=list)      # parts we could not read: never a silent pass


def read_document(path: str | Path) -> Document:
    """Look at the content, not at the file name: a name proves nothing."""
    with open(path, "rb") as file:
        start = file.read(5)
    if start == b"%PDF-":
        return parse_pdf(path)
    if start[:2] == b"PK":
        from app.word import parse_word
        return parse_word(path)
    raise DocumentError("Only PDF and Word (.docx) files are supported.")


@dataclass
class _RawBlock:
    text: str
    page: int
    box: tuple[float, float, float, float]  # left, top, right, bottom
    in_margin: bool
    fonts: set[tuple[str, float]]
    size: float


def parse_pdf(path: str | Path) -> Document:
    path = Path(path)
    raw: list[_RawBlock] = []
    unread: list[str] = []
    font_use: Counter = Counter()
    loose_tables: dict[int, list[Table]] = {}

    with pymupdf.open(path) as pdf:
        page_count = len(pdf)
        for number, page in enumerate(pdf, start=1):
            blocks = _read_blocks(page, number, font_use)
            loose_tables[number] = _tables_without_lines(page, blocks)
            raw += blocks
            if _has_unread_picture(page, blocks):
                unread.append(f"Page {number} has a scan or picture that was not read")

    body_font = font_use.most_common(1)[0][0] if font_use else ("", 0.0)
    repeated_keys = _find_repeated(raw, page_count)
    tables = _read_tables(path)
    for number, loose in loose_tables.items():
        ruled = tables.setdefault(number, [])
        ruled += [t for t in loose if not any(_overlap(t.box, r.box) for r in ruled)]
        ruled.sort(key=lambda t: t.box[1])
    _join_continued_tables(tables, [b for b in raw if not b.in_margin])

    result: list[Block] = []
    repeated: dict[str, str] = {}
    added_tables: set[tuple[int, int]] = set()
    for block in raw:
        key = _ignore_numbers(block.text)
        if block.in_margin and key in repeated_keys:
            repeated.setdefault(key, block.text)
            continue
        table_index = _table_containing(block, tables.get(block.page, []))
        if table_index is not None:
            # Replace all the loose words of a table with its rows, once.
            if (block.page, table_index) not in added_tables:
                added_tables.add((block.page, table_index))
                result += [Block("table_row", line, block.page) for line in tables[block.page][table_index].lines()]
            continue
        kind = "heading" if _is_heading(block, body_font) else "text"
        result.append(Block(kind, block.text, block.page))

    return Document(path.name, page_count, result, list(repeated.values()), unread=unread)


def _has_unread_picture(page: pymupdf.Page, blocks: list[_RawBlock]) -> bool:
    """We do not read text inside pictures, so a person must look at them."""
    if sum(len(b.text) for b in blocks) < MIN_CHARS_PER_PAGE:
        return not page.get_pixmap(dpi=40).is_unicolor  # an empty page has nothing to read
    # A normal page can still contain a scan or a screenshot. Scans may be cut in strips, so join them.
    area = pymupdf.Rect()
    for picture in page.get_image_info():
        area |= pymupdf.Rect(picture["bbox"]) & page.rect
    return not area.is_empty and area.get_area() >= MIN_PICTURE * page.rect.get_area()


def _read_blocks(page: pymupdf.Page, number: int, font_use: Counter) -> list[_RawBlock]:
    height = page.rect.height
    found = []
    for block in page.get_text("dict")["blocks"]:
        spans = [s for line in block.get("lines", []) for s in line["spans"] if s["text"].strip()]
        text = " ".join(" ".join(s["text"] for s in line["spans"]) for line in block.get("lines", []))
        text = " ".join(text.split())
        if not text:
            continue
        for s in spans:
            font_use[(s["font"], round(s["size"], 1))] += len(s["text"])
        _, top, _, bottom = block["bbox"]
        found.append(_RawBlock(
            text=text, page=number, box=tuple(block["bbox"]),
            in_margin=bottom < height * MARGIN or top > height * (1 - MARGIN),
            fonts={(s["font"], round(s["size"], 1)) for s in spans},
            size=max(s["size"] for s in spans),
        ))
    return found


def _ignore_numbers(text: str) -> str:
    """'Page 1' and 'Page 2' are the same footer."""
    return re.sub(r"\d+", "#", text)


def _find_repeated(raw: list[_RawBlock], page_count: int) -> set[str]:
    """Margin text that appears on at least half of the pages (and on 3 or more)."""
    pages: dict[str, set[int]] = {}
    for block in raw:
        if block.in_margin:
            pages.setdefault(_ignore_numbers(block.text), set()).add(block.page)
    return {text for text, on in pages.items() if len(on) >= max(3, page_count / 2)}


def _is_heading(block: _RawBlock, body_font: tuple[str, float]) -> bool:
    """Short text, in a different font from the body, that does not end like a sentence."""
    return (
        body_font not in block.fonts
        and block.size >= body_font[1]
        and len(block.text.split()) <= 20
        and block.text[-1] not in ".,;:"
    )


def _read_tables(path: Path) -> dict[int, list[Table]]:
    """Tables with lines, per page."""
    tables: dict[int, list[Table]] = {}
    with pdfplumber.open(path) as pdf:
        for number, page in enumerate(pdf.pages, start=1):
            for table in page.find_tables():
                rows = [[" ".join((cell or "").split()) for cell in row] for row in table.extract()]
                if len(rows) < 2 or len(rows[0]) < 2:
                    continue  # a box or an underline, not a real table
                tables.setdefault(number, []).append(Table(table.bbox, rows))
    return tables


def _tables_without_lines(page: pymupdf.Page, blocks: list[_RawBlock]) -> list[Table]:
    words = [Word(w[4], *w[:4]) for w in page.get_text("words")]
    # Only when each block is fully inside or fully outside: otherwise we could lose a sentence.
    return [t for t, _ in aligned_tables(words)
            if all(_inside(b.box, t.box) or not _overlap(b.box, t.box) for b in blocks)]


def _join_continued_tables(tables: dict[int, list[Table]], blocks: list[_RawBlock]) -> None:
    """A table that goes on on the next page keeps the column names of its first page."""
    for number in sorted(tables):
        above, here = tables.get(number - 1), tables[number]
        if not above or not here:
            continue
        last, first = above[-1], here[0]
        same_shape = (last.header and len(last.header) == len(first.header or first.rows[0])
                      and abs(last.box[0] - first.box[0]) < 5 and abs(last.box[2] - first.box[2]) < 5)
        between = any((b.page == number - 1 and b.box[1] >= last.box[3] - 2)
                      or (b.page == number and b.box[3] <= first.box[1] + 2) for b in blocks)
        if same_shape and not between:
            if first.header and first.header != last.header:
                first.rows.insert(0, first.header)  # it was a normal row, not a header
            first.header = last.header


def _overlap(a: tuple, b: tuple) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _inside(inner: tuple, outer: tuple, slack: float = 4) -> bool:
    return (inner[0] >= outer[0] - slack and inner[1] >= outer[1] - slack
            and inner[2] <= outer[2] + slack and inner[3] <= outer[3] + slack)


def _table_containing(block: _RawBlock, tables: list[Table]) -> int | None:
    x = (block.box[0] + block.box[2]) / 2
    y = (block.box[1] + block.box[3]) / 2
    for index, table in enumerate(tables):
        left, top, right, bottom = table.box
        if left <= x <= right and top <= y <= bottom:
            return index
    return None
