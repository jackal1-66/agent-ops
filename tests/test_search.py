from typing import Any

import psycopg
import pytest

from agent_ops.ingest import ingest
from agent_ops.search import (
    MODES,
    Mode,
    Passage,
    Searcher,
    drop_translations,
    vector_search,
)
from tests.conftest import LAW, FakeEmbedder, FakeReranker, make_download, make_source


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


def test_translations_of_web_pages_are_recognised_by_their_place() -> None:
    def passage(chunk: int, lang: str, ordinal: int, count: int) -> Passage:
        anchor = f"heading-{lang}-{ordinal}"
        return Passage(
            chunk, chunk, "w", lang, anchor, "", "", "", ordinal=ordinal, section_count=count
        )

    same = [passage(1, "fr", 3, 9), passage(2, "de", 3, 9), passage(3, "de", 4, 9)]
    assert [p.chunk_id for p in drop_translations(same)] == [1, 3]
    # With different numbers of sections the place says nothing.
    different = [passage(1, "fr", 3, 9), passage(2, "de", 3, 10)]
    assert [p.chunk_id for p in drop_translations(different)] == [1, 2]


@pytest.mark.postgres
class TestWithDatabase:
    @pytest.fixture(autouse=True)
    def _documents(self, conn: psycopg.Connection[Any]) -> None:
        french = make_source(lang="fr")
        text = LAW.replace("beträgt neunzig Tage", "est de nonante jours")
        ingest(conn, [make_download(), make_download(french, text)], FakeEmbedder())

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
