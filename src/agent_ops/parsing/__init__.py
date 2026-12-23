"""Turn a downloaded file into sections: articles, numbered chapters, or questions of an FAQ."""

from agent_ops.parsing.akn import parse_akn
from agent_ops.parsing.html import parse_html
from agent_ops.parsing.pdf import parse_pdf
from agent_ops.parsing.section import ParseError, Section
from agent_ops.sources import Source

__all__ = ["ParseError", "Section", "parse"]


def parse(source: Source, content: bytes) -> list[Section]:
    match source.format:
        case "akn":
            sections = parse_akn(content, source.page_url)
        case "pdf":
            sections = parse_pdf(content, source.url)
        case "html":
            sections = parse_html(content, source.page_url)
    if not sections:
        raise ParseError(f"{source.file_name}: no text found")
    anchors = [s.anchor for s in sections]
    if len(set(anchors)) != len(anchors):
        raise ParseError(f"{source.file_name}: two sections have the same anchor")
    return sections
