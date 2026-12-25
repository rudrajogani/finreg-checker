"""Step 8: read a Word file (.docx).

We walk through the XML ourselves instead of using python-docx's list of paragraphs, because
that list leaves out text boxes, footnotes and tracked insertions. In a brochure, the risk
warning is often exactly there.
"""

import zipfile
from pathlib import Path

import docx
import pymupdf
from docx.oxml import parse_xml
from docx.oxml.ns import qn

from app.parsing import Block, Document, DocumentError
from app.tables import Table

MAX_UNPACKED = 200 * 1024 * 1024  # a small zip file can unpack to something enormous
MIN_PICTURE_PIXELS = 40_000       # smaller pictures are icons
SKIP = {qn("w:del"), qn("w:moveFrom"), qn("w:pPr"), qn("w:rPr"),  # deleted or moved-away text, settings
        "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"}  # a second copy of a text box
W_P, W_TBL, W_T, W_BOX = qn("w:p"), qn("w:tbl"), qn("w:t"), qn("w:txbxContent")
SPACES = {qn("w:tab"), qn("w:br"), qn("w:cr")}
BLIP, EMBED, GRAPHIC = qn("a:blip"), qn("r:embed"), qn("a:graphicData")


def parse_word(path: str | Path) -> Document:
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED:
                raise DocumentError("This Word file is too large when unpacked.")
        file = docx.Document(str(path))
    except DocumentError:
        raise
    except Exception as exc:
        raise DocumentError("This Word file is damaged and cannot be read.") from exc

    styles = {s.style_id: (s.name or "").lower() for s in file.styles}
    body = _Reader(file.part, styles)
    body.read(file.element.body)

    # Headers, footers and notes have no place in the main text, so they are kept separately.
    extra: list[str] = []
    for rel in file.part.rels.values():
        if rel.is_external or rel.reltype.rsplit("/", 1)[-1] not in ("header", "footer", "footnotes", "endnotes"):
            continue
        part = _Reader(rel.target_part, styles)
        part.read(parse_xml(rel.target_part.blob))
        extra += [b.text for b in part.blocks]
        body.unread += part.unread
    return Document(path.name, 0, body.blocks, list(dict.fromkeys(extra)), unit="paragraph",
                    unread=list(dict.fromkeys(body.unread)))


class _Reader:
    def __init__(self, part, styles: dict[str, str]):
        self.part, self.styles = part, styles
        self.blocks: list[Block] = []
        self.unread: list[str] = []
        self.number = 0  # Word has no fixed pages, so we count paragraphs

    def read(self, element) -> None:
        for child in element:
            if child.tag == W_P:
                self._paragraph(child)
            elif child.tag == W_TBL:
                self._table(child)
            elif child.tag not in SKIP:
                self.read(child)

    def _paragraph(self, p) -> None:
        text = _text(p)
        if text:
            self.number += 1
            self.blocks.append(Block("heading" if self._is_heading(p, text) else "text", text, self.number))
        self._inside(p)

    def _inside(self, element) -> None:
        """Text boxes, pictures and charts live inside a paragraph."""
        for child in element:
            if child.tag in SKIP:
                continue
            if child.tag == W_BOX:
                self.read(child)
                continue
            if child.tag == BLIP and child.get(EMBED):
                self._picture(child.get(EMBED))
            elif child.tag == GRAPHIC and child.get("uri", "").endswith(("/chart", "/diagram", "/chartex")):
                self.unread.append("A chart or diagram in the Word file could not be read")
            self._inside(child)

    def _table(self, table) -> None:
        rows = []
        for row in _own(table, qn("w:tr")):
            cells = []
            for cell in _own(row, qn("w:tc")):
                cells.append(" ".join(filter(None, (_text(p) for p in cell.iter(W_P) if not _in_box(p)))))
                span = cell.find(f"{qn('w:tcPr')}/{qn('w:gridSpan')}")
                cells += [""] * (int(span.get(qn("w:val"))) - 1 if span is not None else 0)  # a merged cell
            rows.append(cells)
        if rows and max(map(len, rows)) > 1:
            for line in Table((0, 0, 0, 0), rows).lines():
                self.number += 1
                self.blocks.append(Block("table_row", line, self.number))
            for cell in table.iter(qn("w:tc")):
                self._inside(cell)
        else:  # one column is a box around normal text, not a table
            for row in _own(table, qn("w:tr")):
                for cell in _own(row, qn("w:tc")):
                    self.read(cell)

    def _picture(self, rel_id: str) -> None:
        """We do not read text inside pictures, so a person must look at them."""
        try:
            picture = pymupdf.Pixmap(self.part.related_parts[rel_id].blob)
            if picture.width * picture.height < MIN_PICTURE_PIXELS:
                return
        except Exception:  # a missing picture or a format we cannot open
            pass
        self.unread.append("A picture in the Word file was not read")

    def _is_heading(self, p, text: str) -> bool:
        style = p.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
        name = self.styles.get(style.get(qn("w:val")), "") if style is not None else ""
        if name.startswith("heading") or name in ("title", "subtitle"):
            return True
        # Many people make a heading by hand: a short line, all in bold.
        runs = [r for r in p.iter(qn("w:r")) if any(t.text and t.text.strip() for t in r.iter(W_T))]
        bold = [r.find(f"{qn('w:rPr')}/{qn('w:b')}") for r in runs]
        return (bool(runs) and all(b is not None and b.get(qn("w:val")) not in ("0", "false") for b in bold)
                and len(text.split()) <= 20 and text[-1] not in ".,;:")


def _own(element, tag: str):
    """Rows of this table (or cells of this row), also inside a content control, but not of a nested table."""
    for child in element:
        if child.tag == tag:
            yield child
        elif child.tag in (qn("w:sdt"), qn("w:sdtContent"), qn("w:ins"), qn("w:customXml")):
            yield from _own(child, tag)


def _text(p) -> str:
    parts: list[str] = []

    def walk(element) -> None:
        for child in element:
            if child.tag == W_T:
                parts.append(child.text or "")
            elif child.tag in SPACES:
                parts.append(" ")
            elif child.tag == qn("w:noBreakHyphen"):
                parts.append("-")
            elif child.tag not in SKIP and child.tag != W_BOX:
                walk(child)

    walk(p)
    return " ".join("".join(parts).split())


def _in_box(p) -> bool:
    return any(parent.tag == W_BOX or parent.tag in SKIP for parent in p.iterancestors())
