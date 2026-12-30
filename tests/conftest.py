"""Shared fixtures: a fake embedding model, a fake language model and a real test database."""

import os
import re
import threading
import uuid
import zlib
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime
from typing import Any

import numpy as np
import psycopg
import pytest
from pydantic import BaseModel

from agent_ops.answer import Support, SupportCheck
from agent_ops.db import migrate
from agent_ops.models import EMBEDDING_SIZE, Vectors
from agent_ops.sources import Download, Source
from tests.fake_model_server import make_server

DATABASE_VARIABLE = "AGENT_OPS_TEST_DATABASE_URL"

LAW = """<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act><body>
<chapter eId="chap_1"><num>1. Kapitel:</num><heading>Zähler<authorialNote><p>Fussnote</p>
</authorialNote></heading>
<article eId="art_1"><num><b>Art. 1</b></num><heading>Einbau</heading>
<paragraph><num>1</num><content><p>Der Netzbetreiber baut einen intelligenten Zähler ein.
<authorialNote><p>Fassung vom 1. Januar</p></authorialNote></p></content></paragraph>
<paragraph><num>2</num><content><blockList><listIntroduction>Der Zähler misst:</listIntroduction>
<item><num>a. </num><p>den Bezug;</p></item><item><num>b. </num><p>die Einspeisung.</p></item>
</blockList></content></paragraph></article>
<article eId="art_1_a_bis"><num><b>Art. 1</b><i>a</i><sup>bis</sup></num><heading>Frist</heading>
<paragraph><content><p>Die Frist für den Einbau beträgt neunzig Tage.</p></content></paragraph>
</article>
<article eId="art_2"><num><b>Art. 2</b><authorialNote><p>Aufgehoben</p></authorialNote></num>
</article></chapter></body>
<components><component><doc><preface><p>Anhang 1</p><p>(Art. 1)</p></preface><mainBody>
<level eId="annex_1/lvl_u1"><heading>Preise</heading><content><table>
<tr><th>Zähler</th><th>Franken</th></tr><tr><td>Einphasig</td><td>120</td></tr></table></content>
</level></mainBody></doc></component></components></act></akomaNtoso>
"""


def make_source(work: str = "testgesetz", lang: str = "de", **changes: Any) -> Source:
    fields: dict[str, Any] = {
        "work": work,
        "lang": lang,
        "kind": "law",
        "format": "akn",
        "title": "Testgesetz über Zähler",
        "short_title": "TestG",
        "publisher": "Test",
        "url": f"https://example.org/{work}/{lang}.xml",
        "page_url": f"https://example.org/{work}/{lang}",
        "version_date": date(2026, 1, 1),
        "licence": "written for the tests",
    }
    return Source(**(fields | changes))


def make_download(source: Source | None = None, text: str = LAW) -> Download:
    return Download(source or make_source(), text.encode(), datetime(2026, 1, 2, tzinfo=UTC))


class FakeEmbedder:
    """Counts words: texts with common words get similar vectors."""

    def __init__(self) -> None:
        self.embedded: list[str] = []

    def embed(self, texts: Sequence[str]) -> Vectors:
        self.embedded += texts
        vectors = np.zeros((len(texts), EMBEDDING_SIZE), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in re.findall(r"\w+", text.lower()):
                vectors[row, zlib.crc32(word.encode()) % EMBEDDING_SIZE] += 1
            vectors[row] /= np.linalg.norm(vectors[row]) or 1
        return vectors


class FakeReranker:
    """Scores a passage by the share of the words of the query that it contains."""

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        words = set(re.findall(r"\w+", query.lower()))
        return [
            len(words & set(re.findall(r"\w+", p.lower()))) / max(1, len(words)) for p in passages
        ]


class FakeLanguageModel:
    """Returns a prepared object, and prepared verdicts on quotes, and remembers the prompts."""

    name = "fake"

    def __init__(self, reply: BaseModel | Exception, *verdicts: Support) -> None:
        self.reply = reply
        self.verdicts = list(verdicts)
        self.prompts: list[tuple[str, str]] = []

    def generate[T: BaseModel](self, system: str, user: str, output: type[T]) -> T:
        self.prompts.append((system, user))
        if isinstance(self.reply, Exception):
            raise self.reply
        if output is SupportCheck:
            verdict = self.verdicts.pop(0) if self.verdicts else "full"
            return output.model_validate({"verdict": verdict})
        assert isinstance(self.reply, output)
        return self.reply


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get(DATABASE_VARIABLE)
    if not url:
        pytest.skip(f"{DATABASE_VARIABLE} is not set: tests with PostgreSQL did not run")
    name = psycopg.conninfo.conninfo_to_dict(url).get("dbname")
    if not str(name).endswith("_test"):
        pytest.fail(f"refusing to use database {name!r}: its name must end with _test")
    return url


@pytest.fixture
def schema_url(database_url: str) -> Iterator[str]:
    """Connection string for an empty schema of its own, deleted after the test."""
    schema = f"test_{uuid.uuid4().hex}"
    with psycopg.connect(database_url, autocommit=True) as admin:
        admin.execute("CREATE EXTENSION IF NOT EXISTS vector SCHEMA public")
        admin.execute(f"CREATE SCHEMA {schema}".encode())
        try:
            yield psycopg.conninfo.make_conninfo(
                database_url, options=f"-c search_path={schema},public"
            )
        finally:
            admin.execute(f"DROP SCHEMA {schema} CASCADE".encode())


@pytest.fixture
def conn(schema_url: str) -> Iterator[psycopg.Connection[Any]]:
    with psycopg.connect(schema_url, autocommit=True) as connection:
        migrate(connection)
        yield connection


@pytest.fixture
def model_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Address of a stand-in for the llama.cpp servers. Its key is 'right'."""
    monkeypatch.setenv("LLAMA_API_KEY", "right")
    server = make_server(0)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join()
    server.server_close()
