"""Compare two versions of the assistant that answered the same questions."""

import csv
import io
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from agent_ops.evaluation.judge import JudgeRun
from agent_ops.evaluation.questions import QuestionSet
from agent_ops.evaluation.report import (
    CONTEXT_PASSAGES,
    UNREVIEWED,
    MismatchError,
    percent,
    points,
    table,
)
from agent_ops.evaluation.runs import AnswerRun
from agent_ops.evaluation.statistics import bootstrap, paired_difference


@dataclass(frozen=True)
class Outcome:
    question: str
    answerable: bool
    # "refused", a verdict of the judge or, for unanswerable questions, "answered".
    result: str
    passage_found: bool
    statements: tuple[str, ...] = ()


def outcomes(questions: QuestionSet, answers: AnswerRun, judged: JudgeRun) -> list[Outcome]:
    if judged.answers_sha256 != answers.sha256:
        raise MismatchError("the judgements belong to other answers: run 'evaluate judge' again")
    by_id = {r.question: r for r in answers.results}
    if by_id.keys() != {q.id for q in questions.questions}:
        raise MismatchError("the answers belong to other questions: run 'evaluate answers' again")
    verdicts = {j.question: j.correctness for j in judged.judgements}
    found = []
    for q in questions.questions:
        answer = by_id[q.id]
        if answer.refusal_reason is not None:
            result = "refused"
        elif not q.answerable:
            result = "answered"
        elif verdict := verdicts.get(q.id):
            result = verdict.verdict
        else:
            raise MismatchError(f"no verdict on the answer to {q.id}: run 'evaluate judge' again")
        texts = tuple(s.text for s in answer.statements)
        found.append(Outcome(q.id, q.answerable, result, answer.passage_found, texts))
    return found


def sign_test(wins: int, losses: int) -> float:
    """Two-sided p-value: how often a fair coin gives a split at least this uneven."""
    count = wins + losses
    tail = sum(math.comb(count, k) for k in range(min(wins, losses) + 1)) / 2**count
    return min(1.0, 2 * tail)


def write_comparison(
    questions: QuestionSet, old: Sequence[Outcome], new: Sequence[Outcome], judge: str
) -> str:
    def row(label: str, answerable: bool, test: Callable[[Outcome], bool]) -> list[str]:
        before = [float(test(o)) for o in old if o.answerable == answerable]
        after = [float(test(o)) for o in new if o.answerable == answerable]
        return [
            label,
            f"{sum(before):.0f} of {len(before)}, {percent(bootstrap(before))}",
            f"{sum(after):.0f} of {len(after)}, {percent(bootstrap(after))}",
            points(paired_difference(after, before)),
        ]

    pairs = [(b, a) for b, a in zip(old, new, strict=True) if b.answerable]
    wins = sum(a.result == "correct" != b.result for b, a in pairs)
    losses = sum(b.result == "correct" != a.result for b, a in pairs)
    # The judge should give the same answer the same verdict; if not, that is its noise.
    same = [(b, a) for b, a in pairs if b.statements and b.statements == a.statements]
    noise = sum(b.result != a.result for b, a in same)
    parts = ["# Comparison of two versions"]
    if not questions.reviewed:
        parts.append(UNREVIEWED)
    parts += [
        f"Written by `agent-ops evaluate compare`. Judged by {judge}. Square brackets: 95 % "
        "interval from 10 000 bootstrap resamples of the questions (\\* Wilson interval). The "
        "last column is the change in percentage points on the same questions.",
        table(
            ["", "before", "after", "change"],
            [
                row("**answerable, answered correctly**", True, lambda o: o.result == "correct"),
                row("answerable, incomplete", True, lambda o: o.result == "incomplete"),
                row("answerable, wrong", True, lambda o: o.result == "wrong"),
                row("answerable, refused", True, lambda o: o.result == "refused"),
                row(
                    f"right passage among the first {CONTEXT_PASSAGES}",
                    True,
                    lambda o: o.passage_found,
                ),
                row("unanswerable, but answered", False, lambda o: o.result == "answered"),
            ],
        ),
        f"Only the version after is correct: {wins} questions. Only the version before: {losses}. "
        f"Two-sided sign test: p = {sign_test(wins, losses):.2f}.",
        f"Both versions gave {len(same)} answerable questions exactly the same answer. The judge "
        f"contradicted itself on {noise} of them.",
    ]
    return "\n\n".join(parts) + "\n"


def write_outcomes(old: Sequence[Outcome], new: Sequence[Outcome]) -> str:
    """The outcome of each question, enough to recompute the comparison, without any texts."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(
        ["id", "answerable", "before", "after", "passage_found_before", "passage_found_after"]
    )
    for b, a in zip(old, new, strict=True):
        writer.writerow(
            [b.question, b.answerable, b.result, a.result, b.passage_found, a.passage_found]
        )
    return out.getvalue()
