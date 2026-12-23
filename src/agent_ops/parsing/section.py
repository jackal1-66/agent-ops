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


# Words that follow a hyphen which is not a line break: "Netz- und Energiekosten".
AFTER_HYPHEN = {"und", "oder", "bzw", "beziehungsweise", "sowie", "et", "ou"}


def glue(left: str, right: str) -> str:
    """Join two lines and undo the hyphenation between them."""
    if not left.endswith("-") or left.endswith(" -"):
        return f"{left} {right}"
    if right.split()[0].strip(",.;") in AFTER_HYPHEN:
        return f"{left} {right}"
    if right[0].islower():  # "Strom-" + "versorgung"
        return left[:-1] + right
    return left + right  # "PV-" + "Anlagen"


def squeeze(text: str) -> str:
    """Collapse white space, including the non-breaking and thin spaces of French typography."""
    return re.sub(r"\s+", " ", text).strip()
