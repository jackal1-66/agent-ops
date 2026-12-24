"""A second language model judges the answers.

It should come from another family than the model that wrote them, as models tend to like their own
style. Its verdicts are only an estimate; `controls` measures how well it notices planted errors.
"""

import re
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel

from agent_ops.evaluation.questions import Question
from agent_ops.evaluation.runs import AnswerResult, StatementResult
from agent_ops.llm import LanguageModel

SUPPORT_PROMPT = """\
You check citations. You get a statement and the quotes that are meant to prove it, each with the \
title of the source. Statement and quotes can be in different languages.

Decide only from the quotes and titles, not from your own knowledge:
- "full": the quotes prove everything the statement says.
- "partial": the quotes prove a part, but the statement says more than they do.
- "none": the quotes do not prove the statement or contradict it.
Compare numbers, dates, units and conditions exactly. First give a reason in one sentence.\
"""

CORRECT_PROMPT = """\
You grade answers to questions about Swiss electricity supply. You get the question, the expected \
answer in short and the given answer. They can be in different languages.

- "correct": the given answer contains the essential content of the expected answer. Additional \
details are fine if they do not contradict it.
- "incomplete": nothing is wrong, but an essential part of the expected answer is missing.
- "wrong": it contradicts the expected answer or does not answer the question.
Compare numbers, dates and units exactly. First give a reason in one sentence.\
"""

type Support = Literal["full", "partial", "none"]
type Correctness = Literal["correct", "incomplete", "wrong"]


class SupportVerdict(BaseModel):
    reason: str
    verdict: Support


class CorrectnessVerdict(BaseModel):
    reason: str
    verdict: Correctness


class Judgement(BaseModel):
    question: str
    support: list[SupportVerdict]
    # None for unanswerable questions: there every answer is wrong.
    correctness: CorrectnessVerdict | None


class Control(BaseModel):
    """A statement with a planted error, which the judge should notice."""

    question: str
    statement: str
    verdict: SupportVerdict


class JudgeRun(BaseModel):
    reviewed: bool
    judge_model: str
    # Of the AnswerRun that was judged.
    answers_sha256: str
    judgements: list[Judgement]
    controls: list[Control]


def judge_support(model: LanguageModel, statement: StatementResult) -> SupportVerdict:
    quotes = "\n\n".join(f"{c.context}\n«{c.quote}»" for c in statement.citations)
    return model.generate(
        SUPPORT_PROMPT, f"Statement: {statement.text}\n\nQuotes:\n\n{quotes}", SupportVerdict
    )


def judge_answers(
    model: LanguageModel, questions: Sequence[Question], answers: Sequence[AnswerResult]
) -> list[Judgement]:
    by_id = {q.id: q for q in questions}
    judgements = []
    for answer in answers:
        if answer.refusal_reason is not None:
            continue
        question = by_id[answer.question]
        correctness = None
        if question.answerable:
            text = " ".join(s.text for s in answer.statements)
            correctness = model.generate(
                CORRECT_PROMPT,
                f"Question: {question.question}\n\nExpected answer: {question.reference}\n\n"
                f"Given answer: {text}",
                CorrectnessVerdict,
            )
        judgements.append(
            Judgement(
                question=question.id,
                support=[judge_support(model, s) for s in answer.statements],
                correctness=correctness,
            )
        )
    return judgements


def plant_error(statement: str) -> str | None:
    """Change the first number of the statement; None if it has none."""
    changed, count = re.subn(r"\d+", lambda m: str(int(m[0]) + 7), statement, count=1)
    return changed if count else None


def run_controls(
    model: LanguageModel, answers: Sequence[AnswerResult], judgements: Sequence[Judgement]
) -> list[Control]:
    """Judge statements again with a wrong number, but only those that passed before."""
    support = {j.question: j.support for j in judgements}
    controls = []
    for answer in answers:
        verdicts = support.get(answer.question, [])
        for statement, before in zip(answer.statements, verdicts, strict=True):
            text = plant_error(statement.text)
            if text is not None and before.verdict == "full":
                wrong = statement.model_copy(update={"text": text})
                verdict = judge_support(model, wrong)
                controls.append(Control(question=answer.question, statement=text, verdict=verdict))
    return controls
