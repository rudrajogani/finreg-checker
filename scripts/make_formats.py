"""Step 8: the same invented brochures as Word files.

The text is the same, so data/brochures/answers.yaml is still correct for them.
Run from the project folder:  .venv\\Scripts\\python scripts\\make_formats.py
"""

import sys
from pathlib import Path

import docx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_brochures import BROCHURES, FOOTER, OUT


def make_word(name: str, title: str, pages: list) -> Path:
    file = docx.Document()
    file.sections[0].footer.paragraphs[0].text = FOOTER
    for heading, items in pages:
        file.add_heading(heading, level=1)
        for item in items:
            if isinstance(item, str):
                file.add_paragraph(item)
                continue
            table = file.add_table(rows=0, cols=len(item[0]), style="Table Grid")
            for row in item:
                for cell, text in zip(table.add_row().cells, row):
                    cell.text = text
    out = OUT / "word" / f"{Path(name).stem}.docx"
    out.parent.mkdir(exist_ok=True)
    file.save(out)
    return out


if __name__ == "__main__":
    for name, (title, _, pages) in BROCHURES.items():
        print("created", make_word(name, title, pages))
