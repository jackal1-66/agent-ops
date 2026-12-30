"""Store parsed documents with their passages and embeddings."""

from dataclasses import dataclass
from typing import Any

import numpy as np
from psycopg import Connection

from agent_ops.chunking import split_text
from agent_ops.models import EMBEDDING_SIZE, Embedder, Vectors
from agent_ops.parsing import Section, parse
from agent_ops.passages import passage_context, passage_input
from agent_ops.sources import Download, Source


@dataclass(frozen=True)
class Report:
    documents: int = 0
    unchanged: int = 0
    sections: int = 0
    chunks: int = 0


@dataclass(frozen=True)
class _Chunk:
    section: int
    ordinal: int
    context: str
    text: str


def vector_literal(vector: Vectors) -> str:
    """The text format of pgvector: [0.1,0.2,...]"""
    return "[" + ",".join(map(repr, vector.astype(np.float32).tolist())) + "]"


def ingest(
    conn: Connection[Any], items: list[Download], embedder: Embedder, *, force: bool = False
) -> Report:
    """Bring the database in line with the given downloads.

    Documents that did not change are skipped (unless force is set, needed after a change of the
    parser). Documents that are no longer listed are deleted. Every change happens in one
    transaction, so a search never sees half of a document.
    """
    changed = [item for item in items if force or not _is_stored(conn, item)]
    report = Report(unchanged=len(items) - len(changed))
    prepared = []
    for item in changed:
        sections = parse(item.source, item.content)
        prepared.append((item, sections, _cut(item.source, sections)))
    # The slow part, minutes without a GPU. All documents at once, so that several model servers
    # can share the work, and before the transaction, so that it stays short.
    texts = [passage_input(c.context, c.text) for _, _, chunks in prepared for c in chunks]
    vectors = embedder.embed(texts)
    if vectors.shape != (len(texts), EMBEDDING_SIZE):
        raise ValueError(f"embeddings have shape {vectors.shape}")
    with conn.transaction():
        keep = [f"{item.source.work}/{item.source.lang}" for item in items]
        conn.execute("DELETE FROM documents WHERE work || '/' || lang <> ALL (%s)", (keep,))
        start = 0
        for item, sections, chunks in prepared:
            end = start + len(chunks)
            _store(conn, item, sections, chunks, vectors[start:end])
            start = end
            report = _add(report, documents=1, sections=len(sections), chunks=len(chunks))
    # Fresh statistics for the query planner.
    conn.execute("ANALYZE documents, sections, chunks")
    return report


def _add(report: Report, **counts: int) -> Report:
    return Report(**{name: value + counts.get(name, 0) for name, value in vars(report).items()})


def _is_stored(conn: Connection[Any], item: Download) -> bool:
    row = conn.execute(
        "SELECT sha256 FROM documents WHERE work = %s AND lang = %s",
        (item.source.work, item.source.lang),
    ).fetchone()
    return row is not None and row[0] == item.sha256


def _cut(source: Source, sections: list[Section]) -> list[_Chunk]:
    return [
        _Chunk(
            section=index,
            ordinal=ordinal,
            context=passage_context(
                source.short_title, section.label, section.heading, section.path
            ),
            text=text,
        )
        for index, section in enumerate(sections)
        for ordinal, text in enumerate(split_text(section.text))
    ]


def _store(
    conn: Connection[Any],
    item: Download,
    sections: list[Section],
    chunks: list[_Chunk],
    vectors: Vectors,
) -> None:
    source = item.source
    # Deletes sections and chunks too (ON DELETE CASCADE).
    conn.execute("DELETE FROM documents WHERE work = %s AND lang = %s", (source.work, source.lang))
    row = conn.execute(
        """
        INSERT INTO documents (work, lang, kind, title, short_title, publisher, source_url,
                               licence, version_date, retrieved_at, sha256)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            source.work,
            source.lang,
            source.kind,
            source.title,
            source.short_title,
            source.publisher,
            source.page_url,
            source.licence,
            source.version_date,
            item.retrieved_at,
            item.sha256,
        ),
    ).fetchone()
    assert row is not None  # noqa: S101 - INSERT ... RETURNING always returns the row
    section_ids: list[int] = []
    for ordinal, section in enumerate(sections):
        inserted = conn.execute(
            """
            INSERT INTO sections (document_id, lang, ordinal, anchor, label, heading, path,
                                  url, text)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                row[0],
                source.lang,
                ordinal,
                section.anchor,
                section.label,
                section.heading,
                list(section.path),
                section.url,
                section.text,
            ),
        ).fetchone()
        assert inserted is not None  # noqa: S101
        section_ids.append(inserted[0])
    with conn.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO chunks (section_id, lang, ordinal, context, text, embedding)
            VALUES (%s, %s, %s, %s, %s, %s::vector)
            """,
            [
                (
                    section_ids[chunk.section],
                    source.lang,
                    chunk.ordinal,
                    chunk.context,
                    chunk.text,
                    vector_literal(vector),
                )
                for chunk, vector in zip(chunks, vectors, strict=True)
            ],
        )
