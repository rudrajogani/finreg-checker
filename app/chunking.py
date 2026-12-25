"""Step 3b: group blocks into chunks small enough to search and to show the AI.

Rules we follow:
1. A heading always starts a new chunk, so one chunk covers one topic.
2. We only cut between sentences, never inside one.
3. A long section is cut into several chunks that share a little text (the overlap),
   so an idea on the border is complete in at least one of them.
"""

import re
from dataclasses import dataclass

from app.parsing import Block, Document

MAX_WORDS = 180
OVERLAP_WORDS = 40
EXTRA = "Header and footer"
SENTENCE_END = re.compile(r'(?<=[.!?])\s+|(?<=[.!?]["”’])\s+')


@dataclass(frozen=True)
class Sentence:
    text: str
    page: int


@dataclass
class Chunk:
    source: str
    index: int
    section: str
    sentences: list[Sentence]
    unit: str = "page"

    def place(self, sentence: Sentence) -> str:
        """Where a person can find this sentence. Word files have no fixed pages."""
        if self.unit == "page":
            return f"page {sentence.page}"
        if self.section == EXTRA:
            return "header, footer or note"
        return f'section "{self.section}", paragraph {sentence.page}' if self.section else f"paragraph {sentence.page}"

    @property
    def text(self) -> str:
        # One sentence per line, so headings and table rows do not run together.
        return "\n".join(s.text for s in self.sentences)

    @property
    def page_start(self) -> int:
        return self.sentences[0].page

    @property
    def page_end(self) -> int:
        return self.sentences[-1].page


def chunk_document(
    doc: Document,
    max_words: int = MAX_WORDS,
    overlap_words: int = OVERLAP_WORDS,
    include_repeated: bool = True,
) -> list[Chunk]:
    if overlap_words >= max_words:
        raise ValueError("overlap_words must be smaller than max_words")

    chunks: list[Chunk] = []
    for section, sentences in _sections(doc.blocks, join=doc.unit == "page"):
        for group in _windows(sentences, max_words, overlap_words):
            chunks.append(Chunk(doc.source, len(chunks), section, group, doc.unit))
    if include_repeated and doc.repeated:
        lines = [Sentence(line, 1) for line in doc.repeated]
        chunks.append(Chunk(doc.source, len(chunks), EXTRA, lines, doc.unit))
    return chunks


def _sections(blocks: list[Block], join: bool) -> list[tuple[str, list[Sentence]]]:
    sections: list[tuple[str, list[Sentence]]] = []
    title, sentences = "", []
    for block in _join_split_paragraphs(blocks) if join else blocks:
        if block.kind == "heading":
            if title or sentences:
                sections.append((title, sentences))
            title, sentences = block.text, []
        elif block.kind == "table_row":
            sentences.append(Sentence(block.text, block.page))  # a row is never cut
        else:
            sentences += [Sentence(t, block.page) for t in SENTENCE_END.split(block.text) if t]
    if title or sentences:
        sections.append((title, sentences))
    # A heading is text too ("Guaranteed profits!" could break a rule), so a heading with
    # nothing under it still becomes a chunk. Its page comes from the block itself.
    pages = [b.page for b in blocks if b.kind == "heading"]
    result, heading_number = [], 0
    for title, sentences in sections:
        if title:
            sentences = [Sentence(title, pages[heading_number])] + sentences
            heading_number += 1
        result.append((title, sentences))
    return result


def _join_split_paragraphs(blocks: list[Block]) -> list[Block]:
    """Join a sentence that starts at the bottom of one page and ends on the next."""
    joined: list[Block] = []
    for block in blocks:
        last = joined[-1] if joined else None
        if (
            last and last.kind == block.kind == "text"
            and block.page == last.page + 1
            and last.text[-1] not in ".!?:;"
            and block.text[0].islower()
        ):
            joined[-1] = Block("text", f"{last.text} {block.text}", last.page)
        else:
            joined.append(block)
    return joined


def _windows(sentences: list[Sentence], max_words: int, overlap_words: int) -> list[list[Sentence]]:
    windows: list[list[Sentence]] = []
    current: list[Sentence] = []
    for sentence in sentences:
        if current and _words(current) + _words([sentence]) > max_words:
            windows.append(current)
            current = _tail(current, min(overlap_words, max_words - _words([sentence])))
        current = current + [sentence]
    if current:
        windows.append(current)
    return windows


def _tail(sentences: list[Sentence], limit: int) -> list[Sentence]:
    """The last whole sentences that fit within `limit` words."""
    tail: list[Sentence] = []
    for sentence in reversed(sentences):
        if _words(tail) + _words([sentence]) > limit:
            break
        tail.insert(0, sentence)
    return tail


def _words(sentences: list[Sentence]) -> int:
    return sum(len(s.text.split()) for s in sentences)
