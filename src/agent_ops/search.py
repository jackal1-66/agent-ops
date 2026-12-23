"""Find passages: keyword search (BM25), vector search, fusion and re-ranking."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal, LiteralString

from psycopg import Connection

from agent_ops.ingest import vector_literal
from agent_ops.models import Embedder, Reranker, Vectors
from agent_ops.passages import passage_input

type Mode = Literal["keyword", "vector", "vector_rerank", "hybrid", "hybrid_rerank"]
MODES: tuple[Mode, ...] = ("keyword", "vector", "vector_rerank", "hybrid", "hybrid_rerank")

# Usual constants of BM25 and of reciprocal rank fusion, not tuned on our questions.
BM25_K1 = 1.2
BM25_B = 0.75
RRF_K = 60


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
    score: float = 0.0

    @property
    def key(self) -> str:
        """Identifies the section in all languages: 'stromvg#art_6'."""
        return f"{self.work}#{self.anchor}"


# Every language has its own word stems, so the question is stemmed once per language and
# compared with the passages of that language only. A passage needs one common stem ("|"),
# not all: questions contain many words that the law does not use.
KEYWORD_SQL: LiteralString = """
WITH query_terms AS (
    SELECT DISTINCT q.lang, t.lexeme
    FROM (VALUES
        ('de', to_tsvector('german', %(query)s)),
        ('fr', to_tsvector('french', %(query)s)),
        ('en', to_tsvector('english', %(query)s))
    ) AS q (lang, tsv)
    CROSS JOIN LATERAL unnest(q.tsv) AS t
),
queries AS (
    SELECT lang, string_agg(quote_literal(lexeme), ' | ')::tsquery AS query
    FROM query_terms
    GROUP BY lang
),
matches AS (
    SELECT c.id, c.lang, c.tsv
    FROM chunks AS c
    JOIN queries AS q ON q.lang = c.lang AND c.tsv @@ q.query
),
term_counts AS (
    SELECT
        m.id,
        m.lang,
        t.lexeme,
        cardinality(t.positions) AS occurrences,
        sum(cardinality(t.positions)) OVER (PARTITION BY m.id) AS length
    FROM matches AS m
    CROSS JOIN LATERAL unnest(m.tsv) AS t
)
SELECT
    tc.id,
    sum(
        ln(1 + (ls.chunk_count - ts.chunk_count + 0.5) / (ts.chunk_count + 0.5))
        * tc.occurrences * (%(k1)s + 1)
        / (tc.occurrences + %(k1)s * (1 - %(b)s + %(b)s * tc.length / ls.mean_length))
    )::double precision AS score
FROM term_counts AS tc
JOIN query_terms AS qt ON qt.lang = tc.lang AND qt.lexeme = tc.lexeme
JOIN lexeme_stats AS ts ON ts.lang = tc.lang AND ts.lexeme = tc.lexeme
JOIN lang_stats AS ls ON ls.lang = tc.lang
GROUP BY tc.id
ORDER BY score DESC, tc.id
LIMIT %(limit)s
"""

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
SELECT c.id, s.id, d.work, d.lang, s.anchor, c.context, s.url, c.text
FROM chunks AS c
JOIN sections AS s ON s.id = c.section_id
JOIN documents AS d ON d.id = s.document_id
WHERE c.id = ANY (%s)
"""


def keyword_search(conn: Connection[Any], query: str, limit: int) -> list[tuple[int, float]]:
    # PostgreSQL text cannot contain the character NUL.
    parameters = {"query": query.replace("\0", " "), "k1": BM25_K1, "b": BM25_B, "limit": limit}
    return conn.execute(KEYWORD_SQL, parameters).fetchall()


def vector_search(conn: Connection[Any], vector: Vectors, limit: int) -> list[tuple[int, float]]:
    with conn.transaction():
        # The index returns at most ef_search rows, 40 by default, whatever LIMIT says.
        conn.execute("SELECT set_config('hnsw.ef_search', %s, true)", (str(max(100, 2 * limit)),))
        return conn.execute(
            VECTOR_SQL, {"vector": vector_literal(vector), "limit": limit}
        ).fetchall()


def fuse(rankings: Iterable[Sequence[int]], k: int = RRF_K) -> list[tuple[int, float]]:
    """Reciprocal rank fusion: add 1 / (k + rank). Uses ranks, as the scores are not comparable."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, 1):
            scores[item] = scores.get(item, 0.0) + 1 / (k + rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))


def load_passages(conn: Connection[Any], ranked: Sequence[tuple[int, float]]) -> list[Passage]:
    rows = conn.execute(PASSAGE_SQL, ([chunk_id for chunk_id, _ in ranked],)).fetchall()
    found = {row[0]: Passage(*row) for row in rows}
    return [replace(found[i], score=score) for i, score in ranked if i in found]


def drop_translations(passages: Iterable[Passage]) -> list[Passage]:
    """Keep only the best language version of each section: a translation adds no information."""
    chosen: dict[str, str] = {}
    return [p for p in passages if chosen.setdefault(p.key, p.lang) == p.lang]


class Searcher:
    def __init__(
        self, embedder: Embedder, reranker: Reranker, candidates: int = 50, rerank_depth: int = 40
    ) -> None:
        self._embedder = embedder
        self._reranker = reranker
        self._candidates = candidates
        self._rerank_depth = rerank_depth

    def search(
        self, conn: Connection[Any], query: str, limit: int, mode: Mode = "hybrid_rerank"
    ) -> list[Passage]:
        """The best passages, best first. Fewer than limit if little was found."""
        rankings: list[list[tuple[int, float]]] = []
        if mode in ("keyword", "hybrid", "hybrid_rerank"):
            rankings.append(keyword_search(conn, query, self._candidates))
        if mode != "keyword":
            vector = self._embedder.embed([query])[0]
            rankings.append(vector_search(conn, vector, self._candidates))
        if len(rankings) == 1:
            ranked = rankings[0]
        else:
            ranked = fuse([[chunk_id for chunk_id, _ in ranking] for ranking in rankings])
        passages = load_passages(conn, ranked)
        if mode in ("vector_rerank", "hybrid_rerank"):
            passages = self._rerank(query, passages[: self._rerank_depth])
        return drop_translations(passages)[:limit]

    def _rerank(self, query: str, passages: list[Passage]) -> list[Passage]:
        scores = self._reranker.score(query, [passage_input(p.context, p.text) for p in passages])
        scored = [replace(p, score=s) for p, s in zip(passages, scores, strict=True)]
        return sorted(scored, key=lambda p: -p.score)
