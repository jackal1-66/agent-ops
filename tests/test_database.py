from typing import Any

import psycopg
import pytest
from psycopg import errors

from agent_ops.answer import Answer, Citation, Statement, record
from agent_ops.db import Migration, MigrationError, load_migrations, migrate, open_pool
from agent_ops.ingest import Report, ingest
from agent_ops.search import Searcher
from tests.conftest import LAW, FakeEmbedder, FakeReranker, make_download, make_source

pytestmark = pytest.mark.postgres
type Conn = psycopg.Connection[Any]


def count(conn: Conn, table: str) -> int:
    row = conn.execute(f"SELECT count(*) FROM {table}".encode()).fetchone()
    assert row is not None
    return int(row[0])


def test_migrations_run_once(conn: Conn) -> None:
    assert count(conn, "schema_migrations") == len(load_migrations())
    assert migrate(conn) == []


def test_changed_and_unknown_migrations_are_refused(conn: Conn) -> None:
    first, *others = load_migrations()
    with pytest.raises(MigrationError, match="was changed"):
        migrate(conn, [Migration(first.name, first.sql + "\n"), *others])
    with pytest.raises(MigrationError, match="unknown migrations"):
        migrate(conn, [first])


def test_a_failing_migration_leaves_nothing_behind(conn: Conn) -> None:
    broken = Migration("9999_broken.sql", "CREATE TABLE half (id int); SELECT 1/0;")
    with pytest.raises(errors.DivisionByZero):
        migrate(conn, [*load_migrations(), broken])
    assert conn.execute("SELECT to_regclass('half')").fetchone() == (None,)


def test_ingestion_only_repeats_what_changed(conn: Conn) -> None:
    embedder = FakeEmbedder()
    assert ingest(conn, [make_download()], embedder) == Report(1, 0, 3, 3)
    embedded = len(embedder.embedded)
    assert ingest(conn, [make_download()], embedder) == Report(0, 1, 0, 0)
    assert len(embedder.embedded) == embedded
    assert ingest(conn, [make_download()], embedder, force=True) == Report(1, 0, 3, 3)
    changed = make_download(text=LAW.replace("neunzig", "dreissig"))
    assert ingest(conn, [changed], embedder).documents == 1
    assert (count(conn, "sections"), count(conn, "chunks")) == (3, 3)


def test_documents_that_are_no_longer_listed_disappear(conn: Conn) -> None:
    other = make_download(make_source("andere"))
    ingest(conn, [make_download(), other], FakeEmbedder())
    ingest(conn, [other], FakeEmbedder())
    assert conn.execute("SELECT work FROM documents").fetchall() == [("andere",)]
    assert (count(conn, "sections"), count(conn, "chunks")) == (3, 3)


def test_a_failed_ingestion_changes_nothing(conn: Conn) -> None:
    ingest(conn, [make_download()], FakeEmbedder())
    with pytest.raises(ValueError, match="not valid XML"):
        ingest(conn, [make_download(make_source("neu")), make_download(text="<x")], FakeEmbedder())
    assert conn.execute("SELECT work FROM documents").fetchall() == [("testgesetz",)]


@pytest.mark.parametrize(
    ("sql", "error"),
    [
        ("UPDATE documents SET lang = 'it'", errors.CheckViolation),
        ("UPDATE documents SET sha256 = 'x'", errors.CheckViolation),
        # The composite foreign key keeps the languages of a section and its document equal.
        ("UPDATE sections SET lang = 'fr'", errors.ForeignKeyViolation),
        ("UPDATE sections SET ordinal = 0", errors.UniqueViolation),
        ("UPDATE chunks SET embedding = '[1,2]'", errors.DataException),
        ("UPDATE chunks SET tsv = ''", errors.GeneratedAlways),
        (
            "INSERT INTO requests (question, lang, outcome, answer, model, retrieval_ms, "
            "generation_ms) VALUES ('q', 'de', 'refused', 'a', 'm', 0, 0)",
            errors.CheckViolation,
        ),
    ],
)
def test_the_database_refuses_wrong_rows(conn: Conn, sql: str, error: type[psycopg.Error]) -> None:
    ingest(conn, [make_download()], FakeEmbedder())
    with pytest.raises(error):
        conn.execute(sql.encode())


def test_citations_survive_a_new_ingestion(conn: Conn) -> None:
    ingest(conn, [make_download()], FakeEmbedder())
    passages = Searcher(FakeEmbedder(), FakeReranker()).search(conn, "Frist Tage", 1)
    citation = Citation(1, passages[0], "Die Frist für den Einbau beträgt neunzig Tage")
    answer = Answer(
        question="Wie lange?",
        lang="de",
        statements=(Statement("Neunzig Tage.", (citation,)),),
        refusal_reason=None,
        removed=(),
        unsupported=(),
        passages=tuple(passages),
        model="fake",
        retrieval_ms=1,
        generation_ms=2,
    )
    request_id = record(conn, answer)
    query = "SELECT request_id, section_id, quote FROM citations"
    assert conn.execute(query).fetchall() == [(request_id, passages[0].section_id, citation.quote)]
    ingest(conn, [make_download()], FakeEmbedder(), force=True)
    assert conn.execute(query).fetchall() == [(request_id, None, citation.quote)]


def test_a_pool_fails_at_once_without_database(database_url: str) -> None:
    from psycopg_pool import PoolTimeout

    wrong = psycopg.conninfo.make_conninfo(database_url, dbname="does_not_exist")
    with pytest.raises(PoolTimeout):
        open_pool(wrong, timeout=0.5)
