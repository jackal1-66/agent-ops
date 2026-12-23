"""Parser for the web pages of ElCom: every heading starts a section."""

import re
import unicodedata

from bs4 import BeautifulSoup, Tag

from agent_ops.parsing.section import ParseError, Section, squeeze

HEADINGS = ("h1", "h2", "h3", "h4")
TEXT = ("p", "li")


def parse_html(content: bytes, page_url: str) -> list[Section]:
    main = BeautifulSoup(content, "lxml").find("main")
    if not isinstance(main, Tag):
        raise ParseError("no <main> element")
    heading = ""
    blocks: list[str] = []
    found: list[tuple[str, list[str]]] = []
    for tag in main.find_all([*HEADINGS, *TEXT]):
        text = squeeze(tag.get_text(" "))
        if tag.name in HEADINGS:
            found.append((heading, blocks))
            heading, blocks = text, []
        # Elements that wrap headings or paragraphs would repeat them. Links lead to other files.
        elif text and not tag.find([*HEADINGS, *TEXT]) and tag.find_parent("a") is None:
            blocks.append(text)
    found.append((heading, blocks))

    sections: list[Section] = []
    used: dict[str, int] = {}
    for name, lines in found:
        # Text above the first heading is a caption or a publication date.
        if not lines or not name:
            continue
        anchor = slug(name) or "section"
        used[anchor] = used.get(anchor, 0) + 1
        if used[anchor] > 1:
            anchor = f"{anchor}-{used[anchor]}"
        sections.append(Section(anchor, "", name, (), page_url, "\n".join(lines)))
    return sections


def slug(text: str) -> str:
    """'Was ist ein Stromtarif?' -> 'was-ist-ein-stromtarif'"""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")[:80].rstrip("-")
