"""Step 4a: split a regulation into its numbered paragraphs, each with an exact citation.

A brochure is split by headings and size. A regulation already has a better structure:
(a) -> (1) -> (A) -> (i). We use it, so a finding can cite "2210(d)(1)(B)" exactly.

Each paragraph also keeps its parents' text as `context`, because "(1) Include any untrue
statement" means nothing without its parent, "An advertisement may not:".
"""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.config import ROOT
from app.parsing import parse_pdf

FOLDER = ROOT / "data" / "regulations"
ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv", "xv"]
MARKER = re.compile(r"\(([A-Za-z]{1,5}|\d{1,2})\)\s*")
TITLE_THEN_MARKER = re.compile(r"([A-Z][\w\- ]{2,60}\.)\s+(?=\((?:i|1|A)\)\s)")  # "(4) Exemptions. (i) A ..."
SECTION_HEAD = re.compile(r"§\s*(\d+\.\S+)\s+(.*)")         # "§ 316.2 Definitions."
HISTORY_NOTE = re.compile(r"\[\d+ FR ")                      # "[86 FR 13024, Mar. 5, 2021 ...]"
# Reading a PDF adds spaces at line ends and where the font changes: "CAN- SPAM", "( 1 )", "that ,"
EXTRA_SPACE = re.compile(r"(?<=\w-) (?=\w)|(?<=\() | (?=[),;:.])")

# The order in which each regulation nests its numbering.
FINRA_LEVELS = ["a", "1", "A", "i"]
CFR_LEVELS = ["a", "1", "i", "A", "1", "i"]


@dataclass
class Provision:
    citation: str
    text: str
    context: str
    page: int | None = None  # XML files have no pages


@dataclass
class _Node:
    path: list[str]
    lines: list[str] = field(default_factory=list)
    page: int | None = None


def load_manifest() -> dict[str, dict]:
    return yaml.safe_load((FOLDER / "regulations.yaml").read_text(encoding="utf-8"))


def load_provisions(filename: str) -> list[Provision]:
    path = FOLDER / filename
    if path.suffix == ".xml":
        return _build_sections(_read_cfr_xml(path))
    if path.name.startswith("finra"):
        return _load_finra(path)
    return _build_sections(_read_cfr_pdf(path))


def _load_finra(path: Path) -> list[Provision]:
    paragraphs, started = [], False
    for block in parse_pdf(path).blocks:
        started = started or block.text.startswith("(a) Definitions")
        if block.text.startswith("Amended by SR-"):
            break  # history and website links follow, not rule text
        if started:
            paragraphs.append((block.text, block.page))
    return build_provisions("2210", paragraphs, FINRA_LEVELS)


# SEC and CAN-SPAM rules are both in the CFR (the US government's rule book). We can read
# them as XML or as PDF. Both give the same thing: a list of (section heading, paragraphs).
Section = tuple[str, list[tuple[str, int | None]]]


def _read_cfr_xml(path: Path) -> list[Section]:
    return [
        (_clean("".join(section.find("HEAD").itertext())),
         [(_clean("".join(p.itertext())), None) for p in section.iter("P")])
        for section in ET.parse(path).getroot().iter("DIV8")
    ]


def _read_cfr_pdf(path: Path) -> list[Section]:
    sections: list[Section] = []
    for block in parse_pdf(path).blocks:
        text = EXTRA_SPACE.sub("", block.text)
        if SECTION_HEAD.match(text):
            sections.append((text, []))
        elif sections and not HISTORY_NOTE.match(text):  # skip the lines above the first section
            sections[-1][1].append((text, block.page))
    return sections


def _build_sections(sections: list[Section]) -> list[Provision]:
    provisions: list[Provision] = []
    for head, paragraphs in sections:
        number, title = SECTION_HEAD.match(head).groups()
        provisions += build_provisions(number.removeprefix("275."), paragraphs, CFR_LEVELS, title)
    return provisions


def _clean(text: str) -> str:
    return " ".join(text.split())


def build_provisions(
    root: str, paragraphs: list[tuple[str, int | None]], levels: list[str], title: str = ""
) -> list[Provision]:
    nodes = [_Node(path=[])]
    for text, page in paragraphs:
        rest = text
        while match := MARKER.match(rest):
            path = next_path(nodes[-1].path, match.group(1), levels)
            if path is None:
                break  # just a bracket in the text, not numbering
            nodes.append(_Node(path, page=page))
            rest = rest[match.end():]
            if inline := TITLE_THEN_MARKER.match(rest):
                nodes[-1].lines.append(inline.group(1))
                rest = rest[inline.end():]
        if rest:
            nodes[-1].lines.append(rest)
            nodes[-1].page = nodes[-1].page or page  # opening text has no number of its own

    text_of = {tuple(n.path): " ".join(n.lines) for n in nodes}
    result = []
    for node in nodes:
        own = " ".join(node.lines)
        if not own:
            continue
        parents = [text_of.get(tuple(node.path[:depth]), "") for depth in range(len(node.path))]
        context = " > ".join(_shorten(p) for p in [title, *parents] if p)
        result.append(Provision(root + "".join(f"({m})" for m in node.path), own, context, node.page))
    return result


def next_path(current: list[str], marker: str, levels: list[str]) -> list[str] | None:
    """Where does this marker belong, given where we are?

    First see if it continues a list we are inside, deepest first: after (h), "(i)" is the
    next letter. Otherwise see if it starts a new list below: after (F), "(i)" is roman one.
    """
    for depth in range(len(current) - 1, -1, -1):
        if marker == _successor(current[depth], levels[depth]):
            return current[:depth] + [marker]
    if len(current) < len(levels) and marker == levels[len(current)]:
        return current + [marker]
    return None


def _successor(value: str, style: str) -> str | None:
    if style == "1":
        return str(int(value) + 1)
    if style == "i":
        position = ROMAN.index(value) + 1
        return ROMAN[position] if position < len(ROMAN) else None
    return chr(ord(value) + 1) if value not in "zZ" else None


def _shorten(text: str, limit: int = 40) -> str:
    words = text.split()
    return text if len(words) <= limit else " ".join(words[:limit]) + " ..."
