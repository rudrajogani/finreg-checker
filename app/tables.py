"""Tables, for every kind of file. A row becomes 'Year: 2027 | Value: $12,800', so a number
never loses its column name."""

import re
from dataclasses import dataclass

Box = tuple[float, float, float, float]  # left, top, right, bottom
# Only a value, such as $5m, 7.1% or 1,000. Not a year, and not a name like "Value of $10,000".
VALUE = re.compile(r"(?=.*([$€£%]|\d[.,]\d))[^A-Za-z]*\d[^A-Za-z]*[A-Za-z]{0,2}")


@dataclass(frozen=True)
class Word:
    text: str
    left: float
    top: float
    right: float
    bottom: float

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def middle(self) -> float:
        return (self.top + self.bottom) / 2


@dataclass
class Table:
    box: Box
    rows: list[list[str]]
    header: list[str] | None = None

    def __post_init__(self) -> None:
        if self.header is None and has_header(self.rows):
            self.header, self.rows = self.rows[0], self.rows[1:]

    def lines(self) -> list[str]:
        names = self.header or [""] * max(map(len, self.rows), default=0)
        lines = [" | ".join(f"{n}: {c}" if n else c for n, c in zip(names, row) if c) for row in self.rows]
        return [line for line in lines if line]


def has_header(rows: list[list[str]]) -> bool:
    """The first row names the columns, unless it already holds values."""
    return len(rows) > 1 and not any(VALUE.fullmatch(cell) for cell in rows[0][1:])


def aligned_tables(words: list[Word]) -> list[tuple[Table, set[Word]]]:
    """Find tables without lines from the position of the words.

    Strict on purpose: at least 3 rows with the same columns, short cells, and a column of
    numbers. Otherwise a page of text in two columns would be mistaken for a table.
    """
    rows = [(line, _cells(line)) for line in _visual_lines(words)]
    found, start = [], 0
    while start < len(rows):
        end = start + 1
        while end < len(rows) and _same_columns(rows[end - 1], rows[end]):
            end += 1
        run = rows[start:end]
        if len(run) >= 3 and _looks_like_data([cells for _, cells in run]):
            used = [w for line, _ in run for w in line]
            box = (min(w.left for w in used), min(w.top for w in used), max(w.right for w in used), max(w.bottom for w in used))
            found.append((Table(box, [[" ".join(w.text for w in c) for c in cells] for _, cells in run]), set(used)))
        start = end
    return found


def _visual_lines(words: list[Word]) -> list[list[Word]]:
    """Going left to right, compare with the last word only."""
    lines: list[list[Word]] = []
    for word in sorted(words, key=lambda w: w.left):
        near = [line for line in lines if abs(line[-1].middle - word.middle) < 0.5 * max(word.height, line[-1].height)]
        if near:
            min(near, key=lambda line: abs(line[-1].middle - word.middle)).append(word)
        else:
            lines.append([word])
    return sorted(lines, key=lambda line: line[0].middle)


def _cells(line: list[Word]) -> list[list[Word]]:
    cells = [[line[0]]]
    for before, word in zip(line, line[1:]):
        if word.left - before.right > 1.5 * max(before.height, word.height):
            cells.append([])
        cells[-1].append(word)
    return cells


def _same_columns(above: tuple, below: tuple) -> bool:
    (line_a, a), (line_b, b) = above, below
    if len(a) != len(b) or len(a) < 2 or line_b[0].top - line_a[0].bottom > 4 * line_a[0].height:
        return False
    return all(x[0].left < y[-1].right and y[0].left < x[-1].right for x, y in zip(a, b))


def _looks_like_data(rows: list[list[list[Word]]]) -> bool:
    if any(len(cell) > 8 for row in rows for cell in row):
        return False
    body = rows[1:]
    return any(sum(any(ch.isdigit() for w in row[i] for ch in w.text) for row in body) > len(body) / 2
               for i in range(1, len(rows[0])))
