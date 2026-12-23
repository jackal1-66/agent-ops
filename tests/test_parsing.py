import pytest

from agent_ops.parsing import ParseError, parse
from agent_ops.parsing.html import join_broken_words, slug
from agent_ops.parsing.pdf import Line, Number, follows, join_lines, split_lines
from tests.conftest import LAW, make_source


def test_articles_of_a_law() -> None:
    first, frist, annex = parse(make_source(), LAW.encode())
    assert (first.anchor, first.label, first.heading) == ("art_1", "Art. 1", "Einbau")
    assert first.path == ("1. Kapitel: Zähler",)
    assert first.url == "https://example.org/testgesetz/de#art_1"
    assert first.text.split("\n") == [
        "1 Der Netzbetreiber baut einen intelligenten Zähler ein.",
        "2 Der Zähler misst:",
        "a. den Bezug;",
        "b. die Einspeisung.",
    ]
    assert frist.label == "Art. 1abis"
    assert (annex.anchor, annex.label, annex.heading) == ("annex_1", "Anhang 1", "(Art. 1) Preise")
    assert annex.text == "Preise\nZähler | Franken\nEinphasig | 120"


@pytest.mark.parametrize(
    ("form", "content", "message"),
    [
        ("akn", b"<broken", "not valid XML"),
        ("akn", b"<html/>", "no <body>"),
        ("html", b"<html><body>Hello</body></html>", "no <main>"),
        ("html", b"<html><body><main><h1>Title</h1></main></body></html>", "no text found"),
        ("pdf", b"not a PDF", "not a readable PDF"),
    ],
)
def test_unexpected_files_are_refused(form: str, content: bytes, message: str) -> None:
    with pytest.raises(ParseError, match=message):
        parse(make_source(format=form), content)


def test_web_page_sections() -> None:
    page = """<main><h1>Fragen</h1><ul>
      <li><h3>Was kostet es?</h3><div><p>Es kostet 5&nbsp;Franken.</p><ul><li>Pro Monat</li></ul>
      </div></li><li><h3>Was kostet es?</h3><p>Nichts.</p></li></ul>
      <a href="x.pdf"><p>PDF 1 MB</p></a></main>"""
    first, second = parse(make_source(format="html"), page.encode())
    assert (first.heading, first.text) == ("Was kostet es?", "Es kostet 5 Franken.\nPro Monat")
    assert (first.anchor, second.anchor) == ("was-kostet-es", "was-kostet-es-2")


def test_line_breaks_that_were_copied_into_a_web_page_are_undone() -> None:
    assert join_broken_words("l’approvisionne- ment de base") == "l’approvisionnement de base"
    assert join_broken_words("Netz- und Energiekosten - 5 kWh") == "Netz- und Energiekosten - 5 kWh"


def test_slug() -> None:
    assert slug("Qu’est-ce que l’électricité ?") == "quest-ce-que-lelectricite"
    assert slug("???") == ""


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ((), (1,), True),
        ((), (7,), False),
        ((2, 3), (2, 4), True),
        ((2, 3), (2, 6), True),
        ((2, 3), (2, 7), False),
        ((2, 3), (2, 3), False),
        ((2, 3), (3,), True),
        ((2, 3), (3, 1), False),
        ((2, 3), (2, 3, 1), True),
        ((2,), (2, 1, 1), False),
        ((2, 3, 4), (3,), True),
    ],
)
def test_numbers_that_can_follow(old: Number, new: Number, expected: bool) -> None:
    assert follows(new, old) is expected


def line(text: str, *, bold: bool = False, new: bool = False, page: int = 1) -> Line:
    return Line(page, text, 10.0, bold, new)


def test_hyphens_at_the_end_of_a_line() -> None:
    lines = ["Die Strom-", "versorgung mit PV-", "Anlagen, Netz-", "und Energiekosten -", "hoch"]
    assert join_lines([line(t) for t in lines]) == (
        "Die Stromversorgung mit PV-Anlagen, Netz- und Energiekosten - hoch"
    )


def test_numbered_headings_split_a_document() -> None:
    lines = [
        line("Weisung vom 1. Mai", new=True),
        line("1 Grundlagen", bold=True, new=True),
        line("1.1 Darf der Netz-", bold=True, new=True),
        line("betreiber das?", bold=True),
        line("Ja, gemäss Artikel", new=True),
        line("2 Absatz 1.", page=2),
        line("17 Fettes ohne passende Nummer", bold=True, page=2),
        line("2 Platzhalter", bold=True, new=True, page=2),
        line("[…]", new=True, page=2),
    ]
    (section,) = split_lines(lines, "https://example.org/a.pdf")
    assert (section.anchor, section.label) == ("n1.1", "1.1")
    assert section.heading == "Darf der Netzbetreiber das?"
    assert section.path == ("1 Grundlagen",)
    assert section.url == "https://example.org/a.pdf#page=1"
    assert section.text == "Ja, gemäss Artikel 2 Absatz 1. 17 Fettes ohne passende Nummer"


def test_a_document_without_headings_is_one_section() -> None:
    (section,) = split_lines([line("Kurze Mitteilung", new=True)], "https://example.org/a.pdf")
    assert (section.anchor, section.text) == ("text", "Kurze Mitteilung")


def make_pdf(items: list[tuple[str, int, int, str]], extra: str = "") -> bytes:
    """A one-page PDF with (font, size, height on the page, text) and further drawing commands."""
    draw = " ".join(
        f"BT /{font} {size} Tf 72 {y} Td ({text}) Tj ET" for font, size, y, text in items
    )
    draw += f" {extra}"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources "
        "<< /Font << /R 5 0 R /B 6 0 R >> >> >>",
        f"<< /Length {len(draw)} >>\nstream\n{draw}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
    ]
    body = "%PDF-1.4\n"
    offsets = []
    for number, content in enumerate(objects, 1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{content}\nendobj\n"
    table = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    size = len(objects) + 1
    return (
        f"{body}xref\n0 {size}\n0000000000 65535 f \n{table}"
        f"trailer << /Size {size} /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF"
    ).encode()


def test_real_pdf_without_letterhead_contents_and_footnotes() -> None:
    content = make_pdf(
        [
            ("R", 7, 800, "Letterhead"),
            ("B", 12, 760, "1 Costs"),
            ("R", 10, 735, "The meter costs"),
            ("R", 5, 740, "1"),
            ("R", 10, 723, "ninety francs."),
            ("R", 10, 690, "Second paragraph."),
            ("R", 10, 660, "2 Contents ............ 7"),
            ("R", 5, 103, "1"),
            ("R", 8, 100, "   A footnote"),
            ("R", 8, 90, "that has two lines"),
        ]
    )
    (section,) = parse(make_source(format="pdf", url="https://example.org/a.pdf"), content)
    assert section.heading == "Costs"
    assert section.text == "The meter costs ninety francs.\nSecond paragraph."


def draw_table(rows: list[list[str]], top: int = 700, width: int = 150, height: int = 30) -> str:
    """Ruled lines and one text per cell; "/" starts a new line inside a cell."""
    columns = len(rows[0])
    bottom, right = top - height * len(rows), 72 + width * columns
    lines = [
        f"72 {top - height * i} m {right} {top - height * i} l S" for i in range(len(rows) + 1)
    ]
    lines += [f"{72 + width * i} {top} m {72 + width * i} {bottom} l S" for i in range(columns + 1)]
    texts = [
        f"BT /R 10 Tf {76 + width * x} {top - height * y - 12 * (part + 1)} Td ({text}) Tj ET"
        for y, row in enumerate(rows)
        for x, cell in enumerate(row)
        for part, text in enumerate(cell.split("/"))
    ]
    return " ".join(lines + texts)


def test_columns_of_a_table_are_not_mixed() -> None:
    title = [("B", 12, 760, "1 Models"), ("R", 10, 735, "Before."), ("R", 10, 500, "After.")]
    rows = [
        ["", "Group", "Sale"],
        ["Basis", "Contract bet-/ween all", "Contract bet-/ween two"],
        ["Smart meter", "Yes", "No"],
        ["Law", "Art. 17", "Art. 16"],
    ]
    source = make_source(format="pdf")
    (section,) = parse(source, make_pdf(title, draw_table(rows)))
    assert section.text.split("\n") == [
        "Before.",
        "Group | Sale",
        "Basis | Contract between all | Contract between two",
        "Smart meter | Yes | No",
        "Law | Art. 17 | Art. 16",
        "After.",
    ]


def test_a_frame_around_text_is_not_a_table() -> None:
    title = [("B", 12, 760, "1 Models"), ("R", 10, 735, "Before.")]
    (section,) = parse(make_source(format="pdf"), make_pdf(title, draw_table([["In a/frame"]])))
    assert section.text == "Before.\nIn a frame"
