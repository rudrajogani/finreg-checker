"""Checks, in plain code, that a quote from the AI really is in the document."""

import re
import unicodedata
from dataclasses import dataclass

from app.chunking import Chunk

_SAME = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-", "\u2011": "-", "\u00ad": None})
MIN_WORDS = 2  # a one-word "quote" would match almost anywhere


@dataclass(frozen=True)
class Located:
    chunk: Chunk
    first: int  # position of the first and last sentence of the quote
    last: int

    @property
    def text(self) -> str:
        """The FULL sentences. Without this, "guarantee returns" could be cut out of
        "We do not guarantee returns" and look like a violation."""
        return " ".join(s.text for s in self.chunk.sentences[self.first:self.last + 1])

    @property
    def page(self) -> int:
        return self.chunk.sentences[self.first].page

    @property
    def place(self) -> str:
        return self.chunk.place(self.chunk.sentences[self.first])

    def overlaps(self, other: "Located") -> bool:
        return self.chunk is other.chunk and self.first <= other.last and other.first <= self.last


def normalise(text: str) -> str:
    """Ignore differences that do not matter: case, spacing and the style of quote marks."""
    text = unicodedata.normalize("NFKC", text).translate(_SAME)
    return re.sub(r"\s+", " ", text).strip().casefold()


def locate(quote: str, chunks: list[Chunk]) -> Located | None:
    wanted = normalise(quote).strip("\"' ")
    if len(wanted.split()) < MIN_WORDS:
        return None
    for chunk in chunks:
        sentences = [normalise(s.text) for s in chunk.sentences]
        start = " ".join(sentences).find(wanted)
        if start < 0:
            continue
        end, position, inside = start + len(wanted), 0, []
        for index, sentence in enumerate(sentences):
            if position < end and position + len(sentence) > start:
                inside.append(index)
            position += len(sentence) + 1
        return Located(chunk, inside[0], inside[-1])
    return None
