"""Run the questions through search and assistant and keep what came out."""

import hashlib
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from psycopg import Connection
from pydantic import BaseModel

from agent_ops.answer import Answer, Assistant, RefusalReason
from agent_ops.evaluation.questions import Question
from agent_ops.search import MODES, Mode, Searcher

SEARCH_DEPTH = 10

logger = logging.getLogger(__name__)


class SearchResult(BaseModel):
    question: str
    # For every mode the place of the first correct passage among the first ten; None: not found.
    ranks: dict[Mode, int | None]


class SearchRun(BaseModel):
    reviewed: bool
    embedding_model: str
    reranker_model: str
    results: list[SearchResult]


class CitedPassage(BaseModel):
    section: str
    context: str
    url: str
    quote: str


class StatementResult(BaseModel):
    text: str
    citations: list[CitedPassage]
    fully_proven: bool = True


class AnswerResult(BaseModel):
    question: str
    refusal_reason: RefusalReason | None
    statements: list[StatementResult]
    removed: list[str]
    unsupported: list[str] = []
    # Whether a correct passage was among those that the language model saw.
    passage_found: bool
    retrieval_ms: int
    generation_ms: int


class AnswerRun(BaseModel):
    reviewed: bool
    language_model: str
    results: list[AnswerResult]

    @property
    def sha256(self) -> str:
        """Identifies these answers, so that verdicts on others are not mixed with them."""
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


def first_rank(found: Sequence[str], correct: Sequence[str]) -> int | None:
    return next((rank for rank, key in enumerate(found, 1) if key in correct), None)


def run_search(
    conn: Connection[Any], searcher: Searcher, questions: Sequence[Question]
) -> list[SearchResult]:
    results = []
    for question in questions:
        if not question.answerable:
            continue
        ranks = {
            mode: first_rank(
                [p.key for p in searcher.search(conn, question.question, SEARCH_DEPTH, mode)],
                question.sections,
            )
            for mode in MODES
        }
        results.append(SearchResult(question=question.id, ranks=ranks))
    return results


def run_answers(
    conn: Connection[Any], assistant: Assistant, questions: Sequence[Question]
) -> list[AnswerResult]:
    results = []
    for question in questions:
        answer = assistant.answer(conn, question.question)
        results.append(summarise(question, answer))
        logger.info("%s: %s", question.id, answer.refusal_reason or "answered")
    return results


def summarise(question: Question, answer: Answer) -> AnswerResult:
    return AnswerResult(
        question=question.id,
        refusal_reason=answer.refusal_reason,
        statements=[
            StatementResult(
                text=s.text,
                citations=[
                    CitedPassage(
                        section=c.passage.key,
                        context=c.passage.context,
                        url=c.passage.url,
                        quote=c.quote,
                    )
                    for c in s.citations
                ],
                fully_proven=s.fully_proven,
            )
            for s in answer.statements
        ],
        removed=list(answer.removed),
        unsupported=list(answer.unsupported),
        passage_found=first_rank([p.key for p in answer.passages], question.sections) is not None,
        retrieval_ms=answer.retrieval_ms,
        generation_ms=answer.generation_ms,
    )


def save(path: Path, run: BaseModel) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(run.model_dump_json(indent=1) + "\n", encoding="utf-8")


def read[T: BaseModel](path: Path, kind: type[T]) -> T:
    return kind.model_validate_json(path.read_text(encoding="utf-8"))
