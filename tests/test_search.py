import math
from typing import Any

import psycopg
import pytest

from agent_ops.ingest import ingest
from agent_ops.search import (
    BM25_B,
    BM25_K1,
    MODES,
    Mode,
    Passage,
    Searcher,
    drop_translations,
    fuse,
    keyword_search,
    vector_search,
)
from tests.conftest import LAW, FakeEmbedder, FakeReranker, make_download, make_source


def test_fusion_prefers_what_both_methods_find() -> None:
    fused = fuse([[1, 2, 3], [3, 4]], k=60)
    assert [item for item, _ in fused] == [3, 1, 2, 4]
    assert fused[0][1] == pytest.approx(1 / 63 + 1 / 61)
    assert fuse([]) == []


def test_only_one_language_of_a_section_is_kept() -> None:
    def passage(chunk: int, lang: str, anchor: str) -> Passage:
        return Passage(chunk, chunk, "w", lang, anchor, "", "", "")

    ranked = [
        passage(1, "de", "a"),
        passage(2, "fr", "a"),
        passage(3, "de", "a"),
        passage(4, "fr", "b"),
    ]
    assert [p.chunk_id for p in drop_translations(ranked)] == [1, 3, 4]


@pytest.mark.postgres
class TestWithDatabase:
    @pytest.fixture(autouse=True)
    def _documents(self, conn: psycopg.Connection[Any]) -> None:
        french = make_source(lang="fr")
        text = LAW.replace("beträgt neunzig Tage", "est de nonante jours")
        ingest(conn, [make_download(), make_download(french, text)], FakeEmbedder())

    def test_bm25_equals_the_formula(self, conn: psycopg.Connection[Any]) -> None:
        """Recompute the scores in Python from the stored word stems."""
        rows = conn.execute(
            "SELECT id, (SELECT json_object_agg(lexeme, cardinality(positions)) FROM unnest(tsv)) "
            "FROM chunks WHERE lang = 'de'"
        ).fetchall()
        counts: dict[int, dict[str, int]] = dict(rows)
        mean = sum(sum(c.values()) for c in counts.values()) / len(counts)
        expected = {}
        for chunk, words in counts.items():
            score = 0.0
            for stem in ("frist", "zahl"):
                n = sum(stem in c for c in counts.values())
                assert n > 0
                tf = words.get(stem, 0)
                norm = tf + BM25_K1 * (1 - BM25_B + BM25_B * sum(words.values()) / mean)
                score += math.log(1 + (len(counts) - n + 0.5) / (n + 0.5)) * tf * 2.2 / norm
            if score:
                expected[chunk] = score
        found = dict(keyword_search(conn, "Frist Zähler", 50))
        german = {chunk: score for chunk, score in found.items() if chunk in counts}
        assert german == pytest.approx(expected)

    @pytest.mark.parametrize("query", ["", "?!", "' | \\ & :* <-> \0 it''s"])
    def test_odd_queries_do_not_fail(self, conn: psycopg.Connection[Any], query: str) -> None:
        assert keyword_search(conn, query, 5) == []

    def test_vector_search_sorts_by_similarity(self, conn: psycopg.Connection[Any]) -> None:
        vector = FakeEmbedder().embed(["Frist für den Einbau beträgt neunzig Tage"])[0]
        found = vector_search(conn, vector, 3)
        scores = [score for _, score in found]
        assert len(found) == 3
        assert scores == sorted(scores, reverse=True)

    @pytest.mark.parametrize("mode", MODES)
    def test_every_mode_finds_the_article(self, conn: psycopg.Connection[Any], mode: Mode) -> None:
        searcher = Searcher(FakeEmbedder(), FakeReranker())
        passages = searcher.search(conn, "Welche Frist beträgt neunzig Tage?", 2, mode)
        assert passages[0].key == "testgesetz#art_1_a_bis"
        assert passages[0].lang == "de"
        assert passages[0].context == "TestG, Art. 1abis: Frist (1. Kapitel: Zähler)"
        # The French version of the same article is left out.
        assert [p.key for p in passages].count("testgesetz#art_1_a_bis") == 1
