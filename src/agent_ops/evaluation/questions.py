"""The test questions."""

from pathlib import Path
from typing import Any, Literal, Self

import yaml
from psycopg import Connection
from pydantic import BaseModel, ConfigDict, model_validator

from agent_ops.sources import Lang


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    lang: Lang
    question: str
    answerable: bool
    # Sections that answer the question, as work#anchor. One of them is enough.
    sections: tuple[str, ...] = ()
    # The expected answer in short; for unanswerable questions, why there is none.
    reference: str
    distance: Literal["near", "far"] | None = None

    @model_validator(mode="after")
    def check_kind(self) -> Self:
        if self.answerable != bool(self.sections):
            raise ValueError(f"{self.id}: answerable questions, and only those, need sections")
        if self.answerable == (self.distance is not None):
            raise ValueError(f"{self.id}: unanswerable questions, and only those, need a distance")
        return self


class QuestionSet(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reviewed: bool
    questions: tuple[Question, ...]

    @model_validator(mode="after")
    def check_ids(self) -> Self:
        if len({q.id for q in self.questions}) != len(self.questions):
            raise ValueError("two questions have the same id")
        return self


def load_questions(path: Path) -> QuestionSet:
    return QuestionSet.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def unknown_sections(conn: Connection[Any], questions: QuestionSet) -> set[str]:
    """Sections named in the questions that the database does not contain."""
    rows = conn.execute(
        "SELECT d.work || '#' || s.anchor FROM sections AS s JOIN documents AS d "
        "ON d.id = s.document_id"
    )
    known = {row[0] for row in rows}
    return {key for q in questions.questions for key in q.sections if key not in known}
