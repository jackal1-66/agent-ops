"""Turn the stored runs into tables."""

import csv
import io
import math
import statistics
from collections.abc import Callable, Sequence

from agent_ops.answer import Support
from agent_ops.evaluation.judge import Correctness, JudgeRun
from agent_ops.evaluation.questions import Question, QuestionSet
from agent_ops.evaluation.runs import AnswerRun, SearchRun
from agent_ops.evaluation.statistics import (
    Estimate,
    bootstrap,
    bootstrap_groups,
    paired_difference,
)
from agent_ops.search import MODES, Mode

UNREVIEWED = (
    "> **Checked by language models only.** Several models have checked the test questions, their "
    "expected answers and the lists of correct passages. No person has. Models overlook errors, "
    "so these numbers are estimates."
)
CONTEXT_PASSAGES = 6


class MismatchError(ValueError):
    """The stored results do not belong together."""


type Metric = Callable[[int | None], float]

METRICS: dict[str, Metric] = {
    "hit@1": lambda rank: float(rank == 1),
    f"hit@{CONTEXT_PASSAGES}": lambda rank: float(rank is not None and rank <= CONTEXT_PASSAGES),
    "hit@10": lambda rank: float(rank is not None),
    "MRR@10": lambda rank: 1 / rank if rank else 0.0,
}

# What each step adds: (label, with the step, without it).
STEPS: tuple[tuple[str, Mode, Mode], ...] = (
    ("vector search added to keyword search", "hybrid", "keyword"),
    ("keyword search added to vector search", "hybrid", "vector"),
    ("re-ranking added to vector search", "vector_rerank", "vector"),
    ("re-ranking added to both", "hybrid_rerank", "hybrid"),
    ("keyword search added to vector search with re-ranking", "hybrid_rerank", "vector_rerank"),
    ("everything compared with vector search", "hybrid_rerank", "vector"),
)


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(line) + " |" for line in lines)


def percent(e: Estimate) -> str:
    star = "\\*" if e.method == "wilson" else ""
    return f"{e.value:.0%} [{e.low:.0%}, {e.high:.0%}]{star}"


def points(e: Estimate) -> str:
    if math.isnan(e.low):
        return f"{100 * e.value:+.0f} (no question changed)"
    # Rounded to integers first: a tiny negative number would be printed as "-0".
    value, low, high = (round(100 * number) for number in (e.value, e.low, e.high))
    return f"{value:+d} [{low:+d}, {high:+d}]"


def share(label: str, groups: Sequence[Sequence[bool]]) -> list[str]:
    """A row with the share of true values; a group holds the values of one question."""
    values = [value for group in groups for value in group]
    if not values:
        return [label, "–", "0 of 0"]
    estimate = bootstrap_groups([[float(value) for value in group] for group in groups])
    return [label, percent(estimate), f"{sum(values)} of {len(values)}"]


def search_tables(run: SearchRun, questions: Sequence[Question]) -> str:
    lang = {q.id: q.lang for q in questions}

    def values(mode: Mode, metric: Metric, only: str | None = None) -> list[float]:
        return [
            metric(r.ranks[mode]) for r in run.results if only is None or lang[r.question] == only
        ]

    overall = [
        [mode, *(percent(bootstrap(values(mode, m))) for m in METRICS.values())] for mode in MODES
    ]
    steps = [
        [
            label,
            *(points(paired_difference(values(new, m), values(old, m))) for m in METRICS.values()),
        ]
        for label, new, old in STEPS
    ]
    languages = sorted({lang[r.question] for r in run.results})
    context_hit = METRICS[f"hit@{CONTEXT_PASSAGES}"]
    by_language = [
        [mode, *(percent(bootstrap(values(mode, context_hit, code))) for code in languages)]
        for mode in MODES
    ]
    counts = {code: len(values("keyword", context_hit, code)) for code in languages}
    return "\n\n".join(
        [
            f"## Finding the right passage\n\n{len(run.results)} answerable questions. "
            f"hit@k: a correct passage is among the first k. The language model sees the first "
            f"{CONTEXT_PASSAGES}. Embeddings: {run.embedding_model}, re-ranker: "
            f"{run.reranker_model}.",
            table(["mode", *METRICS], overall),
            "What each step adds, in percentage points, on the same questions:",
            table(["step", *METRICS], steps),
            f"hit@{CONTEXT_PASSAGES} by the language of the question:",
            table(["mode", *(f"{c} (n={counts[c]})" for c in languages)], by_language),
        ]
    )


def answer_tables(run: AnswerRun, questions: Sequence[Question]) -> str:
    by_id = {q.id: q for q in questions}
    refused = [(by_id[r.question], r, r.refusal_reason is not None) for r in run.results]
    answerable = [(r, no) for q, r, no in refused if q.answerable]
    rows = [
        share("wrong refusals: answerable, but refused", [[no] for _, no in answerable]),
        share(
            "… although the right passage was there",
            [[no] for r, no in answerable if r.passage_found],
        ),
        share(
            "… when the right passage was missing",
            [[no] for r, no in answerable if not r.passage_found],
        ),
        share("unanswerable, but answered", [[not no] for q, _, no in refused if not q.answerable]),
        share(
            "… question near the topic", [[not no] for q, _, no in refused if q.distance == "near"]
        ),
        share(
            "… question on another topic", [[not no] for q, _, no in refused if q.distance == "far"]
        ),
        share(
            "statements removed because no quote was verbatim",
            [
                [False] * (len(r.statements) + len(r.unsupported)) + [True] * len(r.removed)
                for r in run.results
            ],
        ),
        share(
            "statements removed because the quote does not prove them",
            [[False] * len(r.statements) + [True] * len(r.unsupported) for r in run.results],
        ),
        share(
            "statements marked as only partly proven",
            [[not s.fully_proven for s in r.statements] for r in run.results],
        ),
    ]
    search_ms = [r.retrieval_ms / 1000 for r in run.results]
    model_ms = [r.generation_ms / 1000 for r in run.results]
    return "\n\n".join(
        [
            f"## Answering or refusing\n\nLanguage model: {run.language_model}. "
            f"{len(run.results)} questions. These numbers need no judge.",
            table(["", "share", "count"], rows),
            f"Median time per question: {statistics.median(search_ms):.2f} s for search, "
            f"{statistics.median(model_ms):.1f} s for the language model; slowest "
            f"{max(search_ms):.2f} s and {max(model_ms):.1f} s. One question at a time. The times "
            f"depend on the machine that ran 'evaluate answers'.",
        ]
    )


def judge_tables(run: JudgeRun) -> str:
    def support(verdict: Support) -> list[list[bool]]:
        return [[v.verdict == verdict for v in j.support] for j in run.judgements]

    def correct(verdict: Correctness) -> list[list[bool]]:
        return [
            [j.correctness.verdict == verdict] for j in run.judgements if j.correctness is not None
        ]

    noticed: dict[str, list[bool]] = {}
    for control in run.controls:
        noticed.setdefault(control.question, []).append(control.verdict.verdict != "full")
    rows = [
        share("statements fully supported by their quotes", support("full")),
        share("statements partly supported", support("partial")),
        share("statements not supported", support("none")),
        share("answers correct", correct("correct")),
        share("answers incomplete", correct("incomplete")),
        share("answers wrong", correct("wrong")),
        share("planted errors noticed by the judge", list(noticed.values())),
    ]
    return "\n\n".join(
        [
            f"## Quality of the answers\n\nJudged by another language model, {run.judge_model}, "
            "not by a person. Correctness only covers answerable questions that were answered. "
            "The planted errors are the same statements with one number changed; they show how "
            "far the judge can be trusted with numbers, not with subtler mistakes.",
            table(["", "share", "count"], rows),
        ]
    )


def write_report(
    questions: QuestionSet, search: SearchRun, answers: AnswerRun, judged: JudgeRun | None
) -> str:
    if judged is not None and judged.answers_sha256 != answers.sha256:
        raise MismatchError("the judgements belong to other answers: run 'evaluate judge' again")
    parts = ["# Evaluation"]
    if not questions.reviewed:
        parts.append(UNREVIEWED)
    parts.append(
        "Written by `agent-ops evaluate report`. Square brackets: 95 % interval from 10 000 "
        "bootstrap resamples of the questions. \\* Wilson "
        "interval, because resampling says nothing if all values are equal."
    )
    parts.append(search_tables(search, questions.questions))
    parts.append(answer_tables(answers, questions.questions))
    if judged is not None:
        parts.append(judge_tables(judged))
    return "\n\n".join(parts) + "\n"


def write_public_table(
    questions: QuestionSet, search: SearchRun, answers: AnswerRun, judged: JudgeRun | None
) -> str:
    """What happened to each question, in numbers and verdicts: enough to recompute the tables.

    Deliberately without answers, quotes and reasons of the judge. They repeat texts of ElCom, which
    may only be reproduced with its consent.
    """
    ranks = {r.question: r.ranks for r in search.results}
    by_id = {r.question: r for r in answers.results}
    verdicts = {j.question: j for j in judged.judgements} if judged else {}
    noticed: dict[str, list[str]] = {}
    for control in judged.controls if judged else []:
        seen = "missed" if control.verdict.verdict == "full" else "noticed"
        noticed.setdefault(control.question, []).append(seen)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(
        ["id", "lang", "answerable", "distance"]
        + [f"rank_{mode}" for mode in MODES]
        + ["passage_found", "refusal_reason", "statements", "statements_removed"]
        + ["statements_partly_proven", "sections_cited"]
        + ["judge_correct", "judge_support", "planted_errors", "search_ms", "model_ms"]
    )
    for q in questions.questions:
        r, verdict = by_id[q.id], verdicts.get(q.id)
        cited = dict.fromkeys(c.section for s in r.statements for c in s.citations)
        writer.writerow(
            [q.id, q.lang, q.answerable, q.distance or ""]
            + [ranks[q.id][mode] or "" if q.id in ranks else "" for mode in MODES]
            + [r.passage_found, r.refusal_reason or "", len(r.statements)]
            + [len(r.removed) + len(r.unsupported), sum(not s.fully_proven for s in r.statements)]
            + [" ".join(cited)]
            + [verdict.correctness.verdict if verdict and verdict.correctness else ""]
            + [" ".join(v.verdict for v in verdict.support) if verdict else ""]
            + [" ".join(noticed.get(q.id, [])), r.retrieval_ms, r.generation_ms]
        )
    return out.getvalue()


def write_sheet(questions: QuestionSet, answers: AnswerRun, judged: JudgeRun | None) -> str:
    """A table to check by hand, with empty columns for the verdicts of a person."""
    verdicts = {j.question: j for j in judged.judgements} if judged else {}
    by_id = {r.question: r for r in answers.results}
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(
        [
            "id",
            "lang",
            "question",
            "expected",
            "refused",
            "answer",
            "quotes",
            "sources",
            "judge_correct",
            "judge_support",
            "my_correct",
            "my_support",
            "my_notes",
        ]
    )
    for q in questions.questions:
        r = by_id[q.id]
        verdict = verdicts.get(q.id)
        citations = [c for s in r.statements for c in s.citations]
        writer.writerow(
            [
                q.id,
                q.lang,
                q.question,
                q.reference if q.answerable else f"(refuse) {q.reference}",
                r.refusal_reason or "",
                " ".join(s.text for s in r.statements),
                "\n".join(c.quote for c in citations),
                "\n".join(c.url for c in citations),
                verdict.correctness.verdict if verdict and verdict.correctness else "",
                " ".join(v.verdict for v in verdict.support) if verdict else "",
                "",
                "",
                "",
            ]
        )
    return out.getvalue()
