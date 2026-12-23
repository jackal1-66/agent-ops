"""Parser for ElCom PDFs: bold numbered headings ("2.22 Besteht die ...") start a section.

A PDF has no structure, only characters with a position, a size and a font. That is enough here:
headings are bold and numbered, footnotes are small and begin with a tiny digit.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import reduce
from io import BytesIO
from statistics import median
from typing import Any

import pdfplumber
from pdfminer.pdfexceptions import PDFException
from pdfplumber.page import Page
from pdfplumber.utils.exceptions import PdfminerException

from agent_ops.parsing.section import ParseError, Section, glue, squeeze

type Number = tuple[int, ...]
type Box = tuple[float, float, float, float]

HEADING = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,2})\.?\s+(\D.*)$")
LEADER = re.compile(r"\.{5,}")  # the dotted lines of a table of contents
# Sizes in points. Running text has 10, footnotes 8, letterhead and page numbers less.
SMALLEST_TEXT = 7.8
FOOTNOTE = 8.5
FOOTNOTE_MARK = 6.6
# Distance between lines, relative to the font size, from which a new paragraph starts.
PARAGRAPH_GAP = 1.7
# Text in front of the first heading that is no longer than this is only a title and a date.
SHORT_INTRO = 250
# Frames around a sentence or a heading are found as tables too, but have fewer rows or columns.
TABLE_ROWS = 4
TABLE_COLUMNS = 3


@dataclass(frozen=True)
class Line:
    page: int
    text: str
    size: float
    bold: bool
    starts_paragraph: bool


def parse_pdf(content: bytes, file_url: str) -> list[Section]:
    try:
        with pdfplumber.open(BytesIO(content)) as pdf:
            lines = [line for page in pdf.pages for line in read_lines(page)]
    except (PDFException, PdfminerException) as error:
        raise ParseError(f"not a readable PDF: {error}") from error
    return split_lines(lines, file_url)


def read_lines(page: Page) -> Iterator[Line]:
    """Lines of running text and headings, without letterhead, page numbers and footnotes."""
    if not page.chars:
        return
    body_size = median(char["size"] for char in page.chars)
    footnotes_top = min(
        (line["top"] for line in _raw_lines(page) if _is_footnote(line)), default=page.height
    )

    def is_mark(item: dict[str, Any]) -> bool:
        """The small number in the text that points to a footnote."""
        if item["object_type"] != "char":
            return False
        small = min(FOOTNOTE_MARK, 0.75 * body_size)
        return bool(item["text"].isdigit() and item["size"] <= small)

    tables = read_tables(page.filter(lambda item: not is_mark(item)))

    def keep(item: dict[str, Any]) -> bool:
        return (
            item["object_type"] == "char"
            and item["top"] < footnotes_top
            and not is_mark(item)
            and not any(_inside(item, box) for box, _ in tables)
        )

    found: list[tuple[float, Line]] = [
        (box[1], Line(page.page_number, row, round(body_size, 1), False, True))
        for box, rows in tables
        for row in rows
    ]
    bottom = 0.0
    for raw in _raw_lines(page.filter(keep)):
        chars = [char for char in raw["chars"] if char["text"].strip()]
        # Rounded, because sizes come from a multiplication and differ in the last digits.
        size = round(max(char["size"] for char in chars), 1)
        text = squeeze(raw["text"])
        if size < SMALLEST_TEXT or LEADER.search(text):
            continue
        gap = raw["bottom"] - bottom
        bottom = raw["bottom"]
        line = Line(
            page=page.page_number,
            text=text,
            size=size,
            bold=all("Bold" in char["fontname"] for char in chars),
            # A paragraph that runs over a page break is cut there. That does no harm.
            starts_paragraph=not 0 < gap < PARAGRAPH_GAP * size,
        )
        found.append((raw["top"], line))
    # Sorting keeps the order of rows of the same table, which all have the same position.
    yield from (line for _, line in sorted(found, key=lambda pair: pair[0]))


def read_tables(page: Page) -> list[tuple[Box, list[str]]]:
    """Tables with their rows as "cell | cell". Read as plain lines, columns would be mixed."""
    tables = []
    for table in page.find_tables():
        cells = [[cell for cell in row if cell and cell.strip()] for row in table.extract()]
        rows = [
            " | ".join(reduce(glue, map(squeeze, _lines(cell))) for cell in row) for row in cells
        ]
        inside = sum(_inside(c, table.bbox) for c in page.chars if c["text"].strip())
        read = sum(len(re.sub(r"\s", "", cell)) for row in cells for cell in row)
        is_table = len(cells) >= TABLE_ROWS and max(map(len, table.extract())) >= TABLE_COLUMNS
        # If cells were missed, plain lines are better than losing text.
        if is_table and read >= 0.95 * inside:
            tables.append((table.bbox, [row for row in rows if row]))
    return tables


def _lines(cell: str) -> list[str]:
    return [line for line in cell.split("\n") if line.strip()]


def _inside(char: dict[str, Any], box: Box) -> bool:
    x, y = (char["x0"] + char["x1"]) / 2, (char["top"] + char["bottom"]) / 2
    return bool(box[0] <= x <= box[2] and box[1] <= y <= box[3])


def _raw_lines(page: Page) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = page.extract_text_lines(return_chars=True)
    return [line for line in lines if line["text"].strip()]


def _is_footnote(line: dict[str, Any]) -> bool:
    chars = [char for char in line["chars"] if char["text"].strip()]
    return (
        chars[0]["text"].isdigit()
        and chars[0]["size"] <= FOOTNOTE_MARK
        and all(char["size"] <= FOOTNOTE for char in chars)
    )


def split_lines(lines: list[Line], file_url: str) -> list[Section]:
    sections: list[Section] = []
    titles: dict[Number, str] = {}
    number: Number = ()
    heading: list[Line] = []
    body: list[Line] = []

    def close() -> None:
        text = join_lines(body)
        if not any(char.isalpha() for char in text):  # "[...]" stands for "to be written"
            return
        label = ".".join(map(str, number))
        parents = [number[:depth] for depth in range(1, len(number))]
        sections.append(
            Section(
                anchor=f"n{label}" if label else "text",
                label=label,
                heading=titles.get(number, ""),
                path=tuple(
                    f"{'.'.join(map(str, parent))} {titles[parent]}"
                    for parent in parents
                    if parent in titles
                ),
                url=f"{file_url}#page={(heading or body)[0].page}",
                text=text,
            )
        )

    for line in lines:
        match = HEADING.match(line.text) if line.bold else None
        new = tuple(map(int, match[1].split("."))) if match else ()
        if match and follows(new, number):
            close()
            number, heading, body = new, [line], []
            titles[number] = match[2]
        elif heading and not body and _continues(heading[-1], line):
            heading.append(line)
            titles[number] = join_lines(heading).split(" ", 1)[1]
        else:
            body.append(line)
    close()
    if len(sections) > 1 and not sections[0].label and len(sections[0].text) <= SHORT_INTRO:
        return sections[1:]
    return sections


def _continues(previous: Line, line: Line) -> bool:
    return line.bold and line.size == previous.size and not line.starts_paragraph


def follows(new: Number, old: Number) -> bool:
    """Whether new can be the next heading after old: 2.3 -> 2.4, 3 or 2.3.1.

    Up to two numbers may be missing, because sources skip some.
    """
    if not old:
        return new in {(0,), (1,), (1, 1)}
    if len(new) == len(old) + 1:
        return new[:-1] == old and new[-1] <= 3
    if len(new) > len(old):
        return False
    depth = len(new)
    return new[:-1] == old[: depth - 1] and 1 <= new[-1] - old[depth - 1] <= 3


def join_lines(lines: list[Line]) -> str:
    """Undo line breaks and hyphenation. One line of the result is one paragraph."""
    paragraphs: list[str] = []
    for line in lines:
        if not paragraphs or line.starts_paragraph:
            paragraphs.append(line.text)
        else:
            paragraphs[-1] = glue(paragraphs[-1], line.text)
    return "\n".join(paragraphs)
