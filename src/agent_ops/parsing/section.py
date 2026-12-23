"""The common result of all parsers."""

import re
from dataclasses import dataclass


class ParseError(ValueError):
    """A document does not have the expected structure."""


@dataclass(frozen=True)
class Section:
    anchor: str
    label: str
    heading: str
    path: tuple[str, ...]
    url: str
    text: str


def squeeze(text: str) -> str:
    """Collapse white space, including the non-breaking and thin spaces of French typography."""
    return re.sub(r"\s+", " ", text).strip()
