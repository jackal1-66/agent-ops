"""Metrics for Prometheus and traces for any OpenTelemetry receiver.

Neither contains the text of a question: customers may write personal data into it.
"""

import os
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from fastapi import FastAPI, Request, Response
from prometheus_client import Counter, Histogram

type Next = Callable[[Request], Awaitable[Response]]

# From a fast search to a slow answer on a CPU.
BUCKETS = (0.025, 0.05, 0.1, 0.25, 0.5, 0.75, 1, 1.5, 2.5, 5, 10, 30, 60, 120, 180, 300)
# Kubernetes asks for these every few seconds. They would hide the requests of the users.
PROBES = frozenset({"/livez", "/readyz"})

REQUESTS = Counter(
    "agent_ops_http_requests_total", "Finished requests", ["method", "route", "status"]
)
DURATION = Histogram(
    "agent_ops_http_request_duration_seconds",
    "Time until the response was ready",
    ["method", "route"],
    buckets=BUCKETS,
)
ANSWERS = Counter("agent_ops_answers_total", "Answers and refusals", ["outcome"])


def add_metrics(app: FastAPI) -> None:
    @app.middleware("http")
    async def measure(request: Request, call_next: Next) -> Response:
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            # The pattern (/sections/{section_id}), not the path: every new label value is a new
            # time series, and a visitor could create any number of them.
            route = getattr(request.scope.get("route"), "path", "unknown")
            if route not in PROBES:
                REQUESTS.labels(request.method, route, str(status)).inc()
                DURATION.labels(request.method, route).observe(time.perf_counter() - start)


def _hide_question(span: Any, _scope: dict[str, Any]) -> None:  # noqa: ANN401
    """GET /search has the question in its address."""
    if span and span.is_recording():
        path = _scope.get("path", "")
        for name, value in (
            ("http.url", path),
            ("http.target", path),
            ("url.full", path),
            ("url.query", ""),
        ):
            if name in (span.attributes or {}):
                span.set_attribute(name, value)


def request_sampler() -> Any:  # noqa: ANN401
    """Keep only traces that begin with a request. The SQL of the probes has none: the probes are
    excluded, and their statements would become traces of their own, one every few seconds."""
    from opentelemetry.context import Context
    from opentelemetry.sdk.trace.sampling import Decision, ParentBased, Sampler
    from opentelemetry.sdk.trace.sampling import SamplingResult as Sampled
    from opentelemetry.trace import Link, SpanKind, TraceState
    from opentelemetry.util.types import Attributes

    class OnlyRequests(Sampler):
        def should_sample(
            self,
            parent_context: Context | None,
            trace_id: int,
            name: str,
            kind: SpanKind | None = None,
            attributes: Attributes = None,
            links: Sequence[Link] | None = None,
            trace_state: TraceState | None = None,
        ) -> Sampled:
            keep = kind == SpanKind.SERVER
            return Sampled(Decision.RECORD_AND_SAMPLE if keep else Decision.DROP, attributes)

        def get_description(self) -> str:
            return "OnlyRequests"

    return ParentBased(root=OnlyRequests())


def add_traces(app: FastAPI, provider: Any = None) -> None:  # noqa: ANN401
    """Send traces if OTEL_EXPORTER_OTLP_ENDPOINT says where. Without it nothing is loaded.

    One request gives one trace: the request itself, its SQL statements, its calls to the models.
    """
    if provider is None and not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor

    if provider is None:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        # The name of the service comes from the standard variable OTEL_SERVICE_NAME.
        provider = TracerProvider(sampler=request_sampler())
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=provider,
        excluded_urls="livez,readyz",
        server_request_hook=_hide_question,
        exclude_spans=["receive", "send"],
    )
    # Both record the statement and the address, but no parameters and no bodies.
    HTTPXClientInstrumentor().instrument(tracer_provider=provider)
    PsycopgInstrumentor().instrument(tracer_provider=provider)
