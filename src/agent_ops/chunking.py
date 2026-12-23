"""Cut sections into passages that are short enough to embed, re-rank and show to the model."""

import re
from collections.abc import Iterator

# About 400 tokens of German. Most articles fit into one passage.
MAX_CHARS = 1600

SENTENCE_END = re.compile(r"(?<=[.!?;:])\s+(?=[A-ZÄÖÜÉÈÀ«„(\d])")


def split_text(text: str, max_chars: int = MAX_CHARS) -> list[str]:
    """Fill passages with whole lines. Lines that are too long are cut at sentence ends."""
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    chunks: list[str] = []
    current = ""
    for piece, separator in _pieces(text, max_chars):
        joined = f"{current}{separator}{piece}" if current else piece
        if len(joined) <= max_chars:
            current = joined
        else:
            chunks.append(current)
            current = piece
    return [*chunks, current] if current else chunks


def _pieces(text: str, max_chars: int) -> Iterator[tuple[str, str]]:
    """Units that must stay together, each with the separator that stood in front of it."""
    for line in filter(None, text.split("\n")):
        separator = "\n"
        for sentence in SENTENCE_END.split(line) if len(line) > max_chars else [line]:
            for part in _by_words(sentence, max_chars):
                yield part, separator
                separator = " "


def _by_words(sentence: str, max_chars: int) -> Iterator[str]:
    while len(sentence) > max_chars:
        cut = sentence.rfind(" ", 1, max_chars + 1)
        cut = cut if cut > 0 else max_chars
        yield sentence[:cut]
        sentence = sentence[cut:].lstrip()
    if sentence:
        yield sentence
