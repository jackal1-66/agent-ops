"""HTTP interface. Start it with 'agent-ops serve'; the documentation is at /docs."""

import logging
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any

import psycopg
from anyio import CapacityLimiter, to_thread
from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from psycopg import Connection
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel, StringConstraints

from agent_ops.answer import Answer, Assistant, RefusalReason, record
from agent_ops.llm import LanguageModelError
from agent_ops.remote import ModelServerError
from agent_ops.search import Mode, Passage, Searcher
from agent_ops.sources import Lang
from agent_ops.telemetry import ANSWERS, add_metrics

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Services:
    """What a request needs. Built once at the start, replaced by fakes in the tests."""

    pool: ConnectionPool[Connection[Any]]
    searcher: Searcher
    assistant: Assistant


type Question = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)
]


class AskRequest(BaseModel):
    question: Question
    lang: Lang | None = None


class CitationOut(BaseModel):
    number: int
    source: str
    url: str
    quote: str
    section_id: int


class AskResponse(BaseModel):
    request_id: int
    lang: Lang
    answered: bool
    refusal_reason: RefusalReason | None
    answer: str
    citations: list[CitationOut]
    # Without a literal quote, or with one that does not prove the statement.
    removed_statements: int
    partly_proven_statements: int
    model: str
    retrieval_ms: int
    generation_ms: int


class PassageOut(BaseModel):
    section_id: int
    source: str
    lang: str
    url: str
    text: str
    score: float


class SectionOut(BaseModel):
    id: int
    document: str
    label: str
    heading: str
    lang: str
    url: str
    version_date: date | None
    text: str


# Async, because FastAPI runs plain functions in the shared threads, and the probe needs this too.
async def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


type Injected = Annotated[Services, Depends(get_services)]


def get_connection(services: Injected) -> Iterator[Connection[Any]]:
    """Lend a connection for the duration of one request."""
    with services.pool.connection() as conn:
        yield conn


type Database = Annotated[Connection[Any], Depends(get_connection)]


def to_response(request_id: int, answer: Answer) -> AskResponse:
    return AskResponse(
        request_id=request_id,
        lang=answer.lang,
        answered=answer.refusal_reason is None,
        refusal_reason=answer.refusal_reason,
        answer=answer.text,
        citations=[
            CitationOut(
                number=c.number,
                source=c.passage.context,
                url=c.passage.url,
                quote=c.quote,
                section_id=c.passage.section_id,
            )
            for c in answer.citations
        ],
        removed_statements=len(answer.removed) + len(answer.unsupported),
        partly_proven_statements=sum(not s.fully_proven for s in answer.statements),
        model=answer.model,
        retrieval_ms=answer.retrieval_ms,
        generation_ms=answer.generation_ms,
    )


def to_passage(passage: Passage) -> PassageOut:
    return PassageOut(
        section_id=passage.section_id,
        source=passage.context,
        lang=passage.lang,
        url=passage.url,
        text=passage.text,
        score=passage.score,
    )


def create_app(open_services: Callable[[], AbstractContextManager[Services]]) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        manager = open_services()
        # Loading the models takes seconds and must not block the event loop.
        app.state.services = await run_in_threadpool(manager.__enter__)
        try:
            yield
        finally:
            await run_in_threadpool(manager.__exit__, None, None, None)

    app = FastAPI(title="agent-ops", version="0.1.0", lifespan=lifespan)
    add_metrics(app)

    @app.exception_handler(LanguageModelError)
    async def language_model_failed(_: Request, error: LanguageModelError) -> JSONResponse:
        log.error("language model: %s", error)
        return JSONResponse({"detail": "The language model is not available."}, status_code=503)

    @app.exception_handler(ModelServerError)
    async def search_model_failed(_: Request, error: ModelServerError) -> JSONResponse:
        log.error("search model: %s", error)
        return JSONResponse({"detail": "The search is not available."}, status_code=503)

    @app.exception_handler(psycopg.OperationalError)
    @app.exception_handler(PoolTimeout)
    async def database_failed(_: Request, error: Exception) -> JSONResponse:
        log.error("database: %s", error)
        return JSONResponse({"detail": "The database is not available."}, status_code=503)

    # Async and without a thread, so it answers even if all threads are busy.
    @app.get("/livez", include_in_schema=False)
    async def alive() -> dict[str, str]:
        """Whether the process still reacts. If not, a restart helps."""
        return {"status": "ok"}

    # A thread only for this. If it waited for one of the shared threads, a busy pod would count as
    # not ready, its requests would go to the others, and soon no pod would be ready.
    own_thread = CapacityLimiter(1)

    @app.get("/readyz", include_in_schema=False)
    async def ready(services: Injected) -> dict[str, str]:
        """Whether requests can be sent here. A restart would not help: the database is missing."""

        def ask_database() -> None:
            with services.pool.connection(timeout=2) as conn:
                conn.execute("SELECT 1")

        await to_thread.run_sync(ask_database, limiter=own_thread)
        return {"status": "ok"}

    # Plain functions, not async: FastAPI runs them in threads, so slow calls to the database
    # and the models do not stop other requests.
    @app.get("/health")
    def health(conn: Database) -> dict[str, int]:
        """Whether the service works, and how many passages it can search."""
        row = conn.execute("SELECT count(*) FROM chunks").fetchone()
        return {"chunks": row[0] if row else 0}

    @app.post("/ask")
    def ask(body: AskRequest, services: Injected) -> AskResponse:
        """Answer a question with citations, or say that the documents do not answer it."""
        # Not `Database`: the models need seconds, and slow questions would hold all connections.
        found = services.assistant.find(services.pool.connection, body.question)
        answer = services.assistant.write(body.question, body.lang, found)
        ANSWERS.labels(answer.refusal_reason or "answered").inc()
        with services.pool.connection() as conn:
            return to_response(record(conn, answer), answer)

    @app.get("/search")
    def search(
        services: Injected,
        q: Annotated[Question, Query()],
        limit: Annotated[int, Query(ge=1, le=50)] = 10,
        mode: Mode = "vector_rerank",
    ) -> list[PassageOut]:
        """Only find passages, without an answer."""
        return [
            to_passage(p)
            for p in services.searcher.search_from(services.pool.connection, q, limit, mode)
        ]

    @app.get("/sections/{section_id}")
    def section(section_id: Annotated[int, Path(ge=1, lt=2**63)], conn: Database) -> SectionOut:
        """The full text behind a citation."""
        row = conn.execute(
            """
            SELECT s.id, d.title, s.label, s.heading, s.lang, s.url, d.version_date, s.text
            FROM sections AS s
            JOIN documents AS d ON d.id = s.document_id
            WHERE s.id = %s
            """,
            (section_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="No such section.")
        return SectionOut(**dict(zip(SectionOut.model_fields, row, strict=True)))

    return app
