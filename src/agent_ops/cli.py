"""Answer questions about Swiss electricity supply from the official documents."""

import argparse
import logging
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

import httpx
import psycopg
from prometheus_client import start_http_server

from agent_ops.answer import Assistant, record
from agent_ops.config import Settings, load_settings
from agent_ops.db import MigrationError, migrate, open_pool
from agent_ops.evaluation.comparison import outcomes, write_comparison, write_outcomes
from agent_ops.evaluation.judge import JudgeRun, judge_answers, run_controls
from agent_ops.evaluation.questions import load_questions, unknown_sections
from agent_ops.evaluation.report import MismatchError, write_public_table, write_report, write_sheet
from agent_ops.evaluation.runs import AnswerRun, SearchRun, read, run_answers, save
from agent_ops.evaluation.runs import run_search as run_search_questions
from agent_ops.ingest import ingest
from agent_ops.llm import QWEN_OPTIONS, ChatModel, LanguageModelError
from agent_ops.models import (
    BgeEmbedder,
    BgeReranker,
    Embedder,
    ModelNotFoundError,
    Reranker,
    download_model,
)
from agent_ops.parsing import ParseError
from agent_ops.remote import ModelServerError, RemoteEmbedder, RemoteReranker
from agent_ops.search import MODES, Searcher
from agent_ops.sources import DownloadError, fetch_all, load, load_sources
from agent_ops.telemetry import add_traces


class EvaluationError(RuntimeError):
    """The evaluation cannot run with these settings or questions."""


def server_key(settings: Settings) -> str | None:
    return settings.llm_api_key.get_secret_value() if settings.llm_api_key else None


def make_embedder(settings: Settings) -> Embedder:
    if settings.embedder_url:
        return RemoteEmbedder(settings.embedder_url, server_key(settings), settings.llm_timeout_s)
    return BgeEmbedder(settings.embedding_model, settings.embedding_revision, settings.device)


def make_reranker(settings: Settings) -> Reranker:
    if settings.reranker_url:
        return RemoteReranker(settings.reranker_url, server_key(settings), settings.llm_timeout_s)
    return BgeReranker(settings.reranker_model, settings.reranker_revision, settings.device)


def make_searcher(settings: Settings) -> Searcher:
    return Searcher(
        make_embedder(settings),
        make_reranker(settings),
        settings.candidates,
        settings.rerank_depth,
    )


def make_language_model(settings: Settings) -> ChatModel:
    return ChatModel(
        settings.llm_url,
        settings.llm_model,
        api_key=server_key(settings),
        timeout_s=settings.llm_timeout_s,
        extra=QWEN_OPTIONS if "qwen3" in settings.llm_model.lower() else None,
    )


def make_judge(settings: Settings) -> ChatModel:
    if settings.judge_url is None or settings.judge_model is None:
        raise EvaluationError("set AGENT_OPS_JUDGE_URL and AGENT_OPS_JUDGE_MODEL")
    return ChatModel(
        settings.judge_url,
        settings.judge_model,
        api_key=server_key(settings),
        timeout_s=settings.llm_timeout_s,
    )


def connect(settings: Settings) -> psycopg.Connection[psycopg.rows.TupleRow]:
    return psycopg.connect(
        settings.database_url.get_secret_value(), connect_timeout=10, autocommit=True
    )


def run_migrate(settings: Settings, _: argparse.Namespace) -> None:
    with connect(settings) as conn:
        print("applied:", ", ".join(migrate(conn)) or "nothing, the schema is up to date")


def run_fetch(settings: Settings, args: argparse.Namespace) -> None:
    # No contact details in the User-Agent: they would be sent to every site.
    client = httpx.Client(
        headers={"User-Agent": "agent-ops-fetch/0.1"}, timeout=60, follow_redirects=True
    )
    with client:
        items = fetch_all(load_sources(), settings.documents_dir, client, refresh=args.refresh)
    size = sum(len(item.content) for item in items)
    print(f"{len(items)} documents, {size / 1e6:.1f} MB in {settings.documents_dir}")


def run_fetch_models(settings: Settings, _: argparse.Namespace) -> None:
    print(download_model(settings.embedding_model, settings.embedding_revision))
    print(download_model(settings.reranker_model, settings.reranker_revision))


def run_ingest(settings: Settings, args: argparse.Namespace) -> None:
    items = [load(source, settings.documents_dir) for source in load_sources()]
    embedder = make_embedder(settings)
    with connect(settings) as conn:
        print(ingest(conn, items, embedder, force=args.force))


def run_search(settings: Settings, args: argparse.Namespace) -> None:
    searcher = make_searcher(settings)
    with connect(settings) as conn:
        for passage in searcher.search(conn, args.query, args.limit, args.mode):
            print(f"{passage.score:.4f}  [{passage.lang}] {passage.context}\n        {passage.url}")


def run_ask(settings: Settings, args: argparse.Namespace) -> None:
    assistant = Assistant(
        make_searcher(settings), make_language_model(settings), settings.context_passages
    )
    with connect(settings) as conn:
        answer = assistant.answer(conn, args.question)
        record(conn, answer)
    print(answer.text)
    for citation in answer.citations:
        print(f"\n[{citation.number}] {citation.passage.context}")
        print(f"    «{citation.quote}»\n    {citation.passage.url}")


def run_serve(settings: Settings, args: argparse.Namespace) -> None:
    import uvicorn

    from agent_ops.api import Services, create_app

    @contextmanager
    def open_services() -> Iterator[Services]:
        pool = open_pool(settings.database_url.get_secret_value())
        model = make_language_model(settings)
        try:
            searcher = make_searcher(settings)
            yield Services(pool, searcher, Assistant(searcher, model, settings.context_passages))
        finally:
            model.close()
            pool.close()

    app = create_app(open_services)
    add_traces(app)
    if args.metrics_port:
        # A port of its own: the metrics are for Prometheus, not for the users.
        start_http_server(args.metrics_port, addr=args.host)
    # No access log: it would contain the questions of GET /search.
    uvicorn.run(app, host=args.host, port=args.port, access_log=False)


def run_evaluate(settings: Settings, args: argparse.Namespace) -> None:
    questions = load_questions(args.questions)
    # Complete runs contain quotes that may not be published, so they stay out of the repository.
    runs: Path = args.runs or settings.storage_dir / "evaluation"
    if args.step == "search":
        searcher = make_searcher(settings)
        with connect(settings) as conn:
            if missing := unknown_sections(conn, questions):
                raise EvaluationError(f"unknown sections in the questions: {sorted(missing)}")
            found = run_search_questions(conn, searcher, questions.questions)
        save(
            runs / "search.json",
            SearchRun(
                reviewed=questions.reviewed,
                embedding_model=settings.embedding_model,
                reranker_model=settings.reranker_model,
                results=found,
            ),
        )
    elif args.step == "answers":
        model = make_language_model(settings)
        assistant = Assistant(make_searcher(settings), model, settings.context_passages)
        with connect(settings) as conn:
            answers = run_answers(conn, assistant, questions.questions)
        save(
            runs / "answers.json",
            AnswerRun(reviewed=questions.reviewed, language_model=model.name, results=answers),
        )
    elif args.step == "judge":
        judge = make_judge(settings)
        judged_run = read(runs / "answers.json", AnswerRun)
        answers = judged_run.results
        judgements = judge_answers(judge, questions.questions, answers)
        save(
            runs / "judgements.json",
            JudgeRun(
                reviewed=questions.reviewed,
                judge_model=judge.name,
                answers_sha256=judged_run.sha256,
                judgements=judgements,
                controls=run_controls(judge, answers, judgements),
            ),
        )
    elif args.step == "compare":
        if args.before is None:
            raise EvaluationError("'compare' needs --before, the runs of the other version")
        verdicts = [read(path / "judgements.json", JudgeRun) for path in (args.before, runs)]
        if verdicts[0].judge_model != verdicts[1].judge_model:
            raise EvaluationError("two different judges graded the versions")
        old, new = (
            outcomes(questions, read(path / "answers.json", AnswerRun), verdict)
            for path, verdict in zip((args.before, runs), verdicts, strict=True)
        )
        comparison = write_comparison(questions, old, new, verdicts[0].judge_model)
        args.results.mkdir(parents=True, exist_ok=True)
        (args.results / "comparison.md").write_text(comparison, encoding="utf-8")
        (args.results / "comparison.csv").write_text(write_outcomes(old, new), encoding="utf-8")
        print(comparison)
    else:
        judged_path = runs / "judgements.json"
        judged = read(judged_path, JudgeRun) if judged_path.exists() else None
        answer_run = read(runs / "answers.json", AnswerRun)
        search_run = read(runs / "search.json", SearchRun)
        report = write_report(questions, search_run, answer_run, judged)
        sheet = write_sheet(questions, answer_run, judged)
        (runs / "review_sheet.csv").write_text(sheet, encoding="utf-8")
        published: Path = args.results
        published.mkdir(parents=True, exist_ok=True)
        (published / "evaluation.md").write_text(report, encoding="utf-8")
        numbers = write_public_table(questions, search_run, answer_run, judged)
        (published / "questions.csv").write_text(numbers, encoding="utf-8")
        print(report)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent-ops", description=__doc__)
    commands = parser.add_subparsers(required=True, metavar="command")

    command = commands.add_parser("migrate", help="create or update the database schema")
    command.set_defaults(run=run_migrate)

    command = commands.add_parser("fetch", help="download the source documents")
    command.add_argument("--refresh", action="store_true", help="download everything again")
    command.set_defaults(run=run_fetch)

    command = commands.add_parser("fetch-models", help="download embedding model and re-ranker")
    command.set_defaults(run=run_fetch_models)

    command = commands.add_parser("ingest", help="parse, embed and store the documents")
    command.add_argument("--force", action="store_true", help="also documents that did not change")
    command.set_defaults(run=run_ingest)

    command = commands.add_parser("search", help="find passages")
    command.add_argument("query")
    command.add_argument("--limit", type=int, default=10)
    command.add_argument("--mode", choices=MODES, default="vector_rerank")
    command.set_defaults(run=run_search)

    command = commands.add_parser("ask", help="answer a question")
    command.add_argument("question")
    command.set_defaults(run=run_ask)

    command = commands.add_parser("serve", help="start the HTTP service")
    # There is no login, so by default only this machine may connect.
    command.add_argument("--host", default="127.0.0.1")
    command.add_argument("--metrics-port", type=int, help="serve metrics for Prometheus here")
    command.add_argument("--port", type=int, default=58000)
    command.set_defaults(run=run_serve)

    command = commands.add_parser("evaluate", help="measure the quality with test questions")
    command.add_argument("step", choices=["search", "answers", "judge", "report", "compare"])
    command.add_argument("--questions", type=Path, default=Path("eval/questions.yaml"))
    command.add_argument(
        "--runs",
        type=Path,
        help="complete runs, not for publication (default: <storage>/evaluation)",
    )
    command.add_argument(
        "--before", type=Path, help="for 'compare': runs of the other version, same questions"
    )
    command.add_argument(
        "--results", type=Path, default=Path("results"), help="tables, for publication"
    )
    command.set_defaults(run=run_evaluate)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    args = build_parser().parse_args(argv)
    try:
        args.run(load_settings(), args)
    except (
        DownloadError,
        EvaluationError,
        LanguageModelError,
        MigrationError,
        MismatchError,
        ModelNotFoundError,
        ModelServerError,
        ParseError,
        psycopg.OperationalError,
    ) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
