from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import MagicMock

import psycopg
import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind
from prometheus_client import REGISTRY

from agent_ops.api import Services, create_app
from agent_ops.remote import ModelServerError, RemoteEmbedder
from agent_ops.telemetry import add_traces, request_sampler

SECRET = "MeineAdresse"


@pytest.fixture
def services() -> Services:
    return Services(pool=MagicMock(), searcher=MagicMock(), assistant=MagicMock())


@pytest.fixture
def client(services: Services) -> Iterator[TestClient]:
    @contextmanager
    def open_services() -> Iterator[Services]:
        yield services

    with TestClient(create_app(open_services), raise_server_exceptions=False) as client:
        yield client


def count(route: str, status: int, method: str = "GET") -> float:
    labels = {"method": method, "route": route, "status": str(status)}
    return REGISTRY.get_sample_value("agent_ops_http_requests_total", labels) or 0


def test_requests_are_counted_by_pattern_and_status(client: TestClient, services: Any) -> None:
    services.searcher.search_from.return_value = []
    before = count("/search", 200), count("/search", 422), count("unknown", 404)
    client.get("/search", params={"q": SECRET})
    client.get("/search")
    client.get(f"/{SECRET}")
    after = count("/search", 200), count("/search", 422), count("unknown", 404)
    assert [b - a for a, b in zip(before, after, strict=True)] == [1, 1, 1]
    assert SECRET not in str(list(REGISTRY.collect()))


def test_a_crash_counts_as_an_error(client: TestClient, services: Any) -> None:
    services.searcher.search_from.side_effect = ZeroDivisionError
    before = count("/search", 500)
    assert client.get("/search", params={"q": "Frage"}).status_code == 500
    assert count("/search", 500) == before + 1


def test_model_server_missing(client: TestClient, services: Any) -> None:
    services.searcher.search_from.side_effect = ModelServerError("gone")
    response = client.get("/search", params={"q": "Frage"})
    assert (response.status_code, response.json()["detail"]) == (
        503,
        "The search is not available.",
    )


def test_probes(client: TestClient, services: Any) -> None:
    assert client.get("/livez").status_code == 200
    assert client.get("/readyz").status_code == 200
    services.pool.connection.side_effect = psycopg.OperationalError
    # Without a database a restart does not help, so only one of the two may fail.
    assert client.get("/readyz").status_code == 503
    assert client.get("/livez").status_code == 200
    assert count("/livez", 200) == count("/readyz", 200) == 0


def test_no_traces_without_a_receiver(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    app = MagicMock()
    add_traces(app)
    assert app.mock_calls == []


def test_traces_join_the_calls_and_hide_the_question(services: Any, model_server: str) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider(sampler=request_sampler())
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    @contextmanager
    def open_services() -> Iterator[Services]:
        yield services

    app = create_app(open_services)
    add_traces(app, provider)
    try:
        embedder = RemoteEmbedder(model_server, "right")

        def search(*_: object) -> list[object]:
            embedder.embed([SECRET])
            return []

        services.searcher.search_from.side_effect = search
        with TestClient(app) as client:
            assert client.get("/search", params={"q": SECRET}).status_code == 200
            client.get("/readyz")
        # As the SQL of a probe: a call that does not belong to any request.
        with provider.get_tracer("test").start_as_current_span("SELECT", kind=SpanKind.CLIENT):
            pass
    finally:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor

        FastAPIInstrumentor.uninstrument_app(app)
        HTTPXClientInstrumentor().uninstrument()
        PsycopgInstrumentor().uninstrument()
    spans = exporter.get_finished_spans()
    assert SECRET not in "".join(span.to_json() for span in spans)
    assert {span.name for span in spans} == {"GET /search", "POST"}
    server = next(s for s in spans if s.name == "GET /search")
    call = next(s for s in spans if s.name == "POST")
    assert call.context is not None
    assert server.context is not None
    assert call.context.trace_id == server.context.trace_id
