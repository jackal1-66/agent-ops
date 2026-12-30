"""Find passages: vector search, then re-ranking."""

from collections.abc import Callable, Iterable, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from typing import Any, Literal, LiteralString

from psycopg import Connection

from agent_ops.ingest import vector_literal
from agent_ops.models import Embedder, Reranker, Vectors
from agent_ops.passages import passage_input

# Lends a connection for a "with" block, as pool.connection does.
type Connect = Callable[[], AbstractContextManager[Connection[Any]]]

# "vector" exists to measure what re-ranking adds.
type Mode = Literal["vector", "vector_rerank"]
MODES: tuple[Mode, ...] = ("vector", "vector_rerank")


@dataclass(frozen=True)
class Passage:
    chunk_id: int
    section_id: int
    work: str
    lang: str
    anchor: str
    context: str
    url: str
    text: str
    # Place in the document, and how many sections the document has; 0 if not known.
    ordinal: int = 0
    section_count: int = 0
    score: float = 0.0

    @property
    def key(self) -> str:
        """Identifies the section in all languages: 'stromvg#art_6'."""
        return f"{self.work}#{self.anchor}"


# <=> is the cosine distance, 0 for the same direction. The index can only be used if the
# query sorts by exactly this expression. With about 1200 chunks PostgreSQL still prefers to read
# them all (12 ms, exact result); the index takes over when there are many more.
VECTOR_SQL: LiteralString = """
SELECT id, 1 - (embedding <=> %(vector)s::vector) AS score
FROM chunks
ORDER BY embedding <=> %(vector)s::vector
LIMIT %(limit)s
"""

PASSAGE_SQL: LiteralString = """
SELECT
    c.id, s.id, d.work, d.lang, s.anchor, c.context, s.url, c.text,
    s.ordinal,
    (SELECT count(*) FROM sections AS others WHERE others.document_id = d.id)
FROM chunks AS c
JOIN sections AS s ON s.id = c.section_id
JOIN documents AS d ON d.id = s.document_id
WHERE c.id = ANY (%s)
"""


def vector_search(conn: Connection[Any], vector: Vectors, limit: int) -> list[tuple[int, float]]:
    with conn.transaction():
        # The index returns at most ef_search rows, 40 by default, whatever LIMIT says.
        conn.execute("SELECT set_config('hnsw.ef_search', %s, true)", (str(max(100, 2 * limit)),))
        return conn.execute(
            VECTOR_SQL, {"vector": vector_literal(vector), "limit": limit}
        ).fetchall()


def load_passages(conn: Connection[Any], ranked: Sequence[tuple[int, float]]) -> list[Passage]:
    rows = conn.execute(PASSAGE_SQL, ([chunk_id for chunk_id, _ in ranked],)).fetchall()
    found = {row[0]: Passage(*row) for row in rows}
    return [replace(found[i], score=score) for i, score in ranked if i in found]


def drop_translations(passages: Iterable[Passage]) -> list[Passage]:
    """Keep only the best language version of each section: a translation adds no information."""
    chosen: dict[tuple[str, str | int, int], str] = {}
    kept = []
    for p in passages:
        names: tuple[tuple[str, str | int, int], ...] = ((p.work, p.anchor, 0),)
        if p.section_count:
            # Web pages have no numbers, and their anchors come from translated headings. If both
            # versions have equally many sections, those at the same place belong together.
            names += ((p.work, p.ordinal, p.section_count),)
        if all(chosen.setdefault(name, p.lang) == p.lang for name in names):
            kept.append(p)
    return kept


class Searcher:
    def __init__(
        self, embedder: Embedder, reranker: Reranker, candidates: int = 50, rerank_depth: int = 40
    ) -> None:
        self._embedder = embedder
        self._reranker = reranker
        self._candidates = candidates
        self._rerank_depth = rerank_depth

    def search(
        self, conn: Connection[Any], query: str, limit: int, mode: Mode = "vector_rerank"
    ) -> list[Passage]:
        """The best passages, best first. Fewer than limit if little was found."""
        return self.search_from(lambda: nullcontext(conn), query, limit, mode)

    def search_from(
        self, connect: Connect, query: str, limit: int, mode: Mode = "vector_rerank"
    ) -> list[Passage]:
        """For servers: borrows a connection only for the SQL, milliseconds, and not while the
        models work. Otherwise a few slow searches would hold all connections."""
        vector = self._embedder.embed([query])[0]
        with connect() as conn:
            passages = load_passages(conn, vector_search(conn, vector, self._candidates))
        if mode == "vector_rerank":
            passages = self._rerank(query, passages[: self._rerank_depth])
        return drop_translations(passages)[:limit]

    def _rerank(self, query: str, passages: list[Passage]) -> list[Passage]:
        scores = self._reranker.score(query, [passage_input(p.context, p.text) for p in passages])
        scored = [replace(p, score=s) for p, s in zip(passages, scores, strict=True)]
        return sorted(scored, key=lambda p: -p.score)
