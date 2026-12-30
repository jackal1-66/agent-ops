import threading
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from agent_ops.answer import Assistant, Draft, DraftCitation, DraftStatement
from agent_ops.api import Services, create_app
from agent_ops.db import migrate, open_pool
from agent_ops.ingest import ingest
from agent_ops.llm import LanguageModelError
from agent_ops.models import Vectors
from agent_ops.search import Searcher
from tests.conftest import FakeEmbedder, FakeLanguageModel, FakeReranker, make_download

QUESTION = "Welche Frist gilt für den Einbau?"
GOOD = Draft(
    found=True,
    statements=[
        DraftStatement(
            text="Neunzig Tage.",
            citations=[
                DraftCitation(passage=1, quote="Die Frist für den Einbau beträgt neunzig Tage.")
            ],
        )
    ],
)


def make_client(
    pool: ConnectionPool[Any],
    model: FakeLanguageModel,
    embedder: FakeEmbedder | None = None,
    reranker: FakeReranker | None = None,
) -> TestClient:
    @contextmanager
    def services() -> Iterator[Services]:
        searcher = Searcher(embedder or FakeEmbedder(), reranker or FakeReranker())
        yield Services(pool, searcher, Assistant(searcher, model))

    return TestClient(create_app(services))


@pytest.mark.postgres
class TestWithDatabase:
    @pytest.fixture
    def pool(self, schema_url: str) -> Iterator[ConnectionPool[Any]]:
        pool = open_pool(schema_url, max_size=2)
        with pool.connection() as conn:
            migrate(conn)
            ingest(conn, [make_download()], FakeEmbedder())
        yield pool
        pool.close()

    @pytest.fixture
    def client(self, pool: ConnectionPool[Any]) -> Iterator[TestClient]:
        with make_client(pool, FakeLanguageModel(GOOD)) as client:
            yield client

    def test_health(self, client: TestClient) -> None:
        assert client.get("/health").json() == {"chunks": 3}

    def test_ask_answers_and_stores_the_request(
        self, client: TestClient, pool: ConnectionPool[Any]
    ) -> None:
        body = client.post("/ask", json={"question": QUESTION}).json()
        assert body["answered"] is True
        assert body["answer"] == "Neunzig Tage. [1]"
        assert body["lang"] == "de"
        (citation,) = body["citations"]
        assert citation["url"] == "https://example.org/testgesetz/de#art_1_a_bis"
        section = client.get(f"/sections/{citation['section_id']}").json()
        assert section["label"] == "Art. 1abis"
        assert citation["quote"] in section["text"]
        with pool.connection() as conn:
            stored = conn.execute("SELECT id, question, outcome FROM requests").fetchall()
        assert stored == [(body["request_id"], QUESTION, "answered")]

    def test_ask_refuses(self, pool: ConnectionPool[Any]) -> None:
        with make_client(pool, FakeLanguageModel(Draft(found=False, statements=[]))) as client:
            body = client.post("/ask", json={"question": QUESTION, "lang": "fr"}).json()
        assert (body["answered"], body["refusal_reason"]) == (False, "not_in_documents")
        assert body["answer"].startswith("Les documents disponibles")

    def test_no_connection_is_held_while_the_model_writes(self, pool: ConnectionPool[Any]) -> None:
        class Watching(FakeLanguageModel):
            free: tuple[int, ...] = ()

            def generate[T: BaseModel](self, system: str, user: str, output: type[T]) -> T:
                stats = pool.get_stats()
                self.free += (stats["pool_size"] - stats["pool_available"],)
                # A new version of the document arrives meanwhile: all sections get new numbers.
                with pool.connection() as conn:
                    ingest(conn, [make_download()], FakeEmbedder(), force=True)
                return super().generate(system, user, output)

        model = Watching(GOOD)
        with make_client(pool, model) as client:
            response = client.post("/ask", json={"question": QUESTION})
        assert response.status_code == 200
        assert model.free == (0, 0)
        with pool.connection() as conn:
            assert conn.execute("SELECT section_id FROM citations").fetchall() == [(None,)]

    @pytest.mark.parametrize("path", ["/search?q=Frist", "/ask"])
    def test_no_connection_is_held_while_the_search_models_work(
        self, pool: ConnectionPool[Any], path: str
    ) -> None:
        lent: list[int] = []

        def count() -> None:
            stats = pool.get_stats()
            lent.append(stats["pool_size"] - stats["pool_available"])

        class Embedder(FakeEmbedder):
            def embed(self, texts: Sequence[str]) -> Vectors:
                count()
                return super().embed(texts)

        class Reranker(FakeReranker):
            def score(self, query: str, passages: Sequence[str]) -> list[float]:
                count()
                return super().score(query, passages)

        with make_client(pool, FakeLanguageModel(GOOD), Embedder(), Reranker()) as client:
            body = {"question": QUESTION}
            response = client.post(path, json=body) if path == "/ask" else client.get(path)
        assert response.status_code == 200
        assert lent == [0, 0]

    def test_a_busy_server_stays_ready(self, pool: ConnectionPool[Any]) -> None:
        """All 40 threads wait for a model. The probes must not wait with them."""
        waiting, go_on = threading.Semaphore(0), threading.Event()

        class Slow(FakeEmbedder):
            def embed(self, texts: Sequence[str]) -> Vectors:
                waiting.release()
                go_on.wait(20)
                return super().embed(texts)

        with (
            make_client(pool, FakeLanguageModel(GOOD), Slow()) as client,
            ThreadPoolExecutor(60) as users,
        ):
            try:
                searches = [users.submit(client.get, "/search?q=Frist") for _ in range(50)]
                assert all(waiting.acquire(timeout=10) for _ in range(40))
                for probe in ("/readyz", "/livez"):
                    assert users.submit(client.get, probe).result(5).status_code == 200
            finally:
                go_on.set()
            assert {s.result().status_code for s in searches} == {200}

    def test_search(self, client: TestClient) -> None:
        passages = client.get("/search", params={"q": "Frist Tage", "limit": 1}).json()
        assert [p["source"] for p in passages] == ["TestG, Art. 1abis: Frist (1. Kapitel: Zähler)"]

    @pytest.mark.parametrize(
        ("path", "status"),
        [
            ("/sections/999999", 404),
            ("/sections/0", 422),
            ("/sections/99999999999999999999", 422),
            ("/search?q=ab", 422),
            ("/search?q=Frist&mode=magic", 422),
            ("/search?q=Frist&limit=51", 422),
        ],
    )
    def test_wrong_requests(self, client: TestClient, path: str, status: int) -> None:
        assert client.get(path).status_code == status

    @pytest.mark.parametrize(
        "body",
        [{}, {"question": "  a  "}, {"question": "x" * 1001}, {"question": QUESTION, "lang": "it"}],
    )
    def test_wrong_questions(self, client: TestClient, body: dict[str, str]) -> None:
        assert client.post("/ask", json=body).status_code == 422

    def test_a_missing_language_model_is_a_503_without_details(
        self, pool: ConnectionPool[Any]
    ) -> None:
        model = FakeLanguageModel(LanguageModelError("http://internal:1 refused"))
        with make_client(pool, model) as client:
            response = client.post("/ask", json={"question": QUESTION})
        assert response.status_code == 503
        assert response.json() == {"detail": "The language model is not available."}


def test_a_lost_database_is_a_503() -> None:
    class BrokenPool:
        def connection(self) -> None:
            raise psycopg.OperationalError("password authentication failed for user x")

    pool: Any = BrokenPool()
    with make_client(pool, FakeLanguageModel(GOOD)) as client:
        response = client.get("/health")
    assert response.status_code == 503
    assert "password" not in response.text
