"""The text of a passage as the models see it."""


def passage_context(short_title: str, label: str, heading: str, path: tuple[str, ...]) -> str:
    """'StromVG, Art. 6: Lieferpflicht (2. Kapitel ...)': where a passage comes from."""
    place = f"{short_title}, {label}" if label else short_title
    title = f"{place}: {heading}" if heading else place
    return f"{title} ({' > '.join(path)})" if path else title


def passage_input(context: str, text: str) -> str:
    """What is embedded and re-ranked. Both must see the same text at ingestion and at search."""
    return f"{context}\n{text}"
