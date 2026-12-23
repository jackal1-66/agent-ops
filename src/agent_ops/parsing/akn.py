"""Parser for Fedlex enactments in Akoma Ntoso, the XML standard for legal texts."""

from collections.abc import Iterator

from lxml import etree

from agent_ops.parsing.section import ParseError, Section, squeeze

NS = "{http://docs.oasis-open.org/legaldocml/ns/akn/3.0}"
GROUPS = {f"{NS}chapter", f"{NS}section"}
# Footnotes with the amendment history. They would drown the text of the article.
NOTE = f"{NS}authorialNote"


def parse_akn(content: bytes, page_url: str) -> list[Section]:
    # The files come from the network, so do not resolve entities or load anything else.
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    try:
        root = etree.fromstring(content, parser)
    except etree.XMLSyntaxError as error:
        raise ParseError(f"not valid XML: {error}") from error
    body = root.find(f".//{NS}body")
    if body is None:
        raise ParseError("no <body>: not an Akoma Ntoso act")
    sections = [_section(article, page_url) for article in body.iter(f"{NS}article")]
    sections += [_annex(doc, page_url) for doc in root.iterfind(f".//{NS}component/{NS}doc")]
    # Repealed articles keep their number but have no text left.
    return [section for section in sections if section.text]


def _section(article: etree._Element, page_url: str) -> Section:
    anchor = article.get("eId")
    if not anchor:
        raise ParseError("article without eId")
    path = [_title(a) for a in article.iterancestors() if a.tag in GROUPS]
    skip = (f"{NS}num", f"{NS}heading")
    blocks = [line for child in article if child.tag not in skip for line in _lines(child)]
    return Section(
        anchor=anchor,
        label=_child_text(article, "num"),
        heading=_child_text(article, "heading"),
        path=tuple(reversed(path)),
        url=f"{page_url}#{anchor}",
        text="\n".join(blocks),
    )


def _annex(doc: etree._Element, page_url: str) -> Section:
    level = doc.find(f".//{NS}level")
    if level is None:
        raise ParseError("annex without <level>")
    anchor = level.get("eId", "").split("/")[0]
    preface = doc.find(f"{NS}preface")
    title = [] if preface is None else [squeeze(_text(p)) for p in preface.iter(f"{NS}p")]
    return Section(
        anchor=anchor,
        label=title[0] if title else anchor,
        heading=" ".join(filter(None, [*title[1:], _child_text(level, "heading")])),
        path=(),
        url=f"{page_url}#{anchor}",
        text="\n".join(line for child in level for line in _lines(child)),
    )


def _title(group: etree._Element) -> str:
    return squeeze(f"{_child_text(group, 'num')} {_child_text(group, 'heading')}")


def _child_text(element: etree._Element, name: str) -> str:
    child = element.find(f"{NS}{name}")
    return "" if child is None else squeeze(_text(child))


def _text(element: etree._Element) -> str:
    """All text inside an element except footnotes."""
    parts = [element.text or ""]
    for child in element:
        if child.tag != NOTE and isinstance(child.tag, str):
            parts.append(_text(child))
        parts.append(child.tail or "")
    return "".join(parts)


def _lines(element: etree._Element) -> Iterator[str]:
    """One line per paragraph, list item or table row, with its number in front."""
    match element.tag:
        case str() as tag if tag in {f"{NS}p", f"{NS}listIntroduction", f"{NS}heading", f"{NS}num"}:
            lines = iter([squeeze(_text(element))])
        case str() as tag if tag == f"{NS}tr":
            lines = iter([" | ".join(squeeze(_text(cell)) for cell in element)])
        case str() as tag if tag in {f"{NS}paragraph", f"{NS}item", f"{NS}level"}:
            lines = _numbered(element)
        case str() as tag if tag == NOTE:
            lines = iter([])
        case _:
            lines = (line for child in element for line in _lines(child))
    return (line for line in lines if line)


def _numbered(element: etree._Element) -> Iterator[str]:
    number = _child_text(element, "num")
    inner = [line for child in element if child.tag != f"{NS}num" for line in _lines(child)]
    if inner:
        yield squeeze(f"{number} {inner[0]}")
        yield from inner[1:]
