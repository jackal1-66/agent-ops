"""Evaluation: the question file, the statistics and the judge, without any real model."""

import csv
import io
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from psycopg import Connection
from pydantic import BaseModel, ValidationError

from agent_ops.answer import Assistant, Draft
from agent_ops.evaluation.comparison import (
    outcomes,
    sign_test,
    write_comparison,
    write_outcomes,
)
from agent_ops.evaluation.judge import (
    CorrectnessVerdict,
    Judgement,
    JudgeRun,
    SupportVerdict,
    judge_answers,
    plant_error,
    run_controls,
)
from agent_ops.evaluation.questions import (
    Question,
    QuestionSet,
    load_questions,
    unknown_sections,
)
from agent_ops.evaluation.report import (
    MismatchError,
    write_public_table,
    write_report,
    write_sheet,
)
from agent_ops.evaluation.runs import (
    AnswerResult,
    AnswerRun,
    CitedPassage,
    SearchResult,
    SearchRun,
    StatementResult,
    first_rank,
    read,
    run_answers,
    run_search,
    save,
)
from agent_ops.evaluation.statistics import (
    bootstrap,
    bootstrap_groups,
    paired_difference,
    wilson,
)
from agent_ops.ingest import ingest
from agent_ops.llm import LanguageModelError
from agent_ops.search import Searcher
from tests.conftest import FakeEmbedder, FakeLanguageModel, FakeReranker, make_download

QUESTIONS_FILE = Path(__file__).parent.parent / "eval" / "questions.yaml"

ASKED = Question(
    id="a",
    lang="de",
    question="Welche Frist gilt für den Einbau?",
    answerable=True,
    sections=("testgesetz#art_1_a_bis",),
    reference="Neunzig Tage.",
)
UNANSWERABLE = Question(
    id="b",
    lang="fr",
    question="Quel temps fait-il ?",
    answerable=False,
    distance="far",
    reference="Météo.",
)
FULL = SupportVerdict(reason="Begründung", verdict="full")


def answered(question: str, *statements: str) -> AnswerResult:
    cited = CitedPassage(section="w#a", context="Art. 1", url="https://example.org", quote="Zitat")
    return AnswerResult(
        question=question,
        refusal_reason=None if statements else "not_in_documents",
        statements=[StatementResult(text=s, citations=[cited]) for s in statements],
        removed=[],
        passage_found=True,
        retrieval_ms=100,
        generation_ms=2000,
    )


def test_question_file_is_valid() -> None:
    questions = load_questions(QUESTIONS_FILE)
    assert len(questions.questions) == 106
    assert {q.lang for q in questions.questions} == {"en"}


@pytest.mark.parametrize(
    "changes", [{"sections": ()}, {"distance": "near"}, {"answerable": False}, {"typo": 1}]
)
def test_inconsistent_question_is_refused(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Question.model_validate(ASKED.model_dump() | changes)


def test_repeated_id_is_refused() -> None:
    with pytest.raises(ValidationError, match="same id"):
        QuestionSet(reviewed=False, questions=(ASKED, ASKED))


def test_first_rank() -> None:
    assert first_rank(["x", "b", "a"], ["a", "b"]) == 2
    assert first_rank(["x"], ["a"]) is None


def test_bootstrap_interval_matches_theory() -> None:
    values = [1.0] * 60 + [0.0] * 40
    estimate = bootstrap(values)
    error = math.sqrt(0.6 * 0.4 / 100)
    assert estimate.value == pytest.approx(0.6)
    assert estimate.low == pytest.approx(0.6 - 1.96 * error, abs=0.015)
    assert estimate.high == pytest.approx(0.6 + 1.96 * error, abs=0.015)
    assert estimate == bootstrap(values)


def test_equal_values_do_not_give_an_interval_of_zero_width() -> None:
    estimate = bootstrap([1.0] * 20)
    assert (estimate.value, estimate.method) == (1.0, "wilson")
    assert estimate.low == pytest.approx(0.839, abs=0.001)


def test_wilson_agrees_with_published_value() -> None:
    # Newcombe 1998, table I: 15 of 148.
    estimate = wilson(15, 148)
    assert (estimate.low, estimate.high) == pytest.approx((0.0624, 0.1605), abs=0.0001)


def test_groups_give_wider_intervals_than_single_values() -> None:
    rng = np.random.default_rng(1)
    groups = [[float(v)] * 4 for v in rng.integers(0, 2, 30)]
    single = bootstrap([v for g in groups for v in g])
    grouped = bootstrap_groups(groups)
    assert grouped.value == single.value
    assert grouped.high - grouped.low > 1.5 * (single.high - single.low)


def test_no_values_is_an_error() -> None:
    with pytest.raises(ValueError, match="without values"):
        bootstrap([])


def test_paired_difference_is_narrower_than_the_parts() -> None:
    old = [float(i % 2) for i in range(100)]
    new = [1.0 if i < 10 else v for i, v in enumerate(old)]
    difference = paired_difference(new, old)
    assert difference.value == pytest.approx(0.05)
    assert difference.high - difference.low < 0.1 < bootstrap(old).high - bootstrap(old).low
    assert math.isnan(paired_difference(old, old).low)
    with pytest.raises(ValueError, match="shorter"):
        paired_difference(old, old[1:])


@pytest.mark.postgres
def test_runs_with_database(conn: Connection[Any], tmp_path: Path) -> None:
    ingest(conn, [make_download()], FakeEmbedder())
    searcher = Searcher(FakeEmbedder(), FakeReranker())
    questions = QuestionSet(reviewed=False, questions=(ASKED, UNANSWERABLE))
    assert unknown_sections(conn, questions) == set()
    other = ASKED.model_copy(update={"sections": ("testgesetz#art_99",)})
    assert unknown_sections(conn, QuestionSet(reviewed=False, questions=(other,))) == {
        "testgesetz#art_99"
    }

    found = run_search(conn, searcher, questions.questions)
    assert [r.question for r in found] == ["a"]
    assert found[0].ranks["vector"] == 1

    model = FakeLanguageModel(Draft(found=False, statements=[]))
    answers = run_answers(conn, Assistant(searcher, model), questions.questions)
    assert [(a.refusal_reason, a.passage_found) for a in answers] == [
        ("not_in_documents", True),
        ("not_in_documents", False),
    ]
    run = AnswerRun(reviewed=False, language_model="fake", results=answers)
    save(tmp_path / "new" / "answers.json", run)
    assert read(tmp_path / "new" / "answers.json", AnswerRun) == run


class FakeJudge:
    """Says "none" to every statement with the number 97, "correct" to every answer."""

    name = "judge"

    def generate[T: BaseModel](self, system: str, user: str, output: type[T]) -> T:
        verdict = "none" if "97" in user else "full"
        if output is CorrectnessVerdict:
            assert "Neunzig Tage." in user
            verdict = "correct"
        return output.model_validate({"reason": "r", "verdict": verdict})


def test_judge_skips_refusals_and_grades_only_answerable_questions() -> None:
    answers = [answered("a", "90 Tage.", "Mehr."), answered("b", "Il pleut.")]
    judged = judge_answers(FakeJudge(), [ASKED, UNANSWERABLE], answers)
    assert [len(j.support) for j in judged] == [2, 1]
    assert judged[0].correctness is not None
    assert judged[1].correctness is None
    assert judge_answers(FakeJudge(), [ASKED], [answered("a")]) == []


def test_controls_change_a_number_and_skip_statements_without() -> None:
    assert plant_error("Es sind 90 Tage ab 2026.") == "Es sind 97 Tage ab 2026."
    assert plant_error("Keine Zahl.") is None
    answers = [answered("a", "90 Tage.", "Mehr."), answered("b")]
    judged = judge_answers(FakeJudge(), [ASKED, UNANSWERABLE], answers)
    controls = run_controls(FakeJudge(), answers, judged)
    assert [(c.statement, c.verdict.verdict) for c in controls] == [("97 Tage.", "none")]


def test_judge_failure_is_not_hidden() -> None:
    broken = FakeLanguageModel(LanguageModelError("down"))
    with pytest.raises(LanguageModelError):
        judge_answers(broken, [ASKED], [answered("a", "90 Tage.")])


def test_report_and_sheet() -> None:
    questions = QuestionSet(reviewed=False, questions=(ASKED, UNANSWERABLE))
    ranks = {"vector": None, "vector_rerank": 2}
    search = SearchRun.model_validate(
        {
            "reviewed": False,
            "embedding_model": "e",
            "reranker_model": "r",
            "results": [SearchResult.model_validate({"question": "a", "ranks": ranks})],
        }
    )
    results = [answered("a", "90 Tage."), answered("b", "Il pleut.")]
    answers = AnswerRun(reviewed=False, language_model="m", results=results)
    judged = JudgeRun(
        reviewed=False,
        judge_model="j",
        answers_sha256=answers.sha256,
        judgements=[Judgement(question="b", support=[FULL], correctness=None)],
        controls=[],
    )
    report = write_report(questions, search, answers, judged)
    other = answers.model_copy(update={"results": results[:1]})
    with pytest.raises(MismatchError, match="other answers"):
        write_report(questions, search, other, judged)
    assert "No person has" in report
    assert "| unanswerable, but answered | 100% [21%, 100%]\\* | 1 of 1 |" in report
    assert "| answers correct | – | 0 of 0 |" in report
    assert "| vector | 0%" in report
    reviewed = questions.model_copy(update={"reviewed": True})
    assert "No person has" not in write_report(reviewed, search, answers, None)

    rows = list(csv.DictReader(io.StringIO(write_sheet(questions, answers, judged))))
    assert rows[1]["expected"] == "(refuse) Météo."
    assert (rows[0]["judge_support"], rows[1]["judge_support"]) == ("", "full")

    public = write_public_table(questions, search, answers, judged)
    first, second = csv.DictReader(io.StringIO(public))
    assert (first["rank_vector_rerank"], first["rank_vector"], second["rank_vector"]) == (
        "2",
        "",
        "",
    )
    assert (first["sections_cited"], first["statements"]) == ("w#a", "1")
    assert (first["judge_support"], second["judge_support"]) == ("", "full")
    for text in ("Zitat", "90 Tage", "Il pleut", "Art. 1", FULL.reason):
        assert text not in public, "published tables hold no quotes, answers or reasons"


def test_sign_test() -> None:
    assert sign_test(0, 0) == 1
    assert sign_test(3, 3) == 1
    assert sign_test(5, 0) == sign_test(0, 5) == pytest.approx(2 / 32)
    assert sign_test(8, 2) == pytest.approx(2 * (1 + 10 + 45) / 1024)


def test_comparison() -> None:
    questions = QuestionSet(reviewed=False, questions=(ASKED, UNANSWERABLE))
    refusal = {"refusal_reason": "not_in_documents", "statements": []}
    refused = [answered(key, "x").model_copy(update=refusal) for key in ("a", "b")]
    replied = [answered("a", "90 Tage."), answered("b", "Il pleut.")]
    correct = CorrectnessVerdict(reason="r", verdict="correct")

    def judged(answers: AnswerRun, *judgements: Judgement) -> JudgeRun:
        return JudgeRun(
            reviewed=False,
            judge_model="j",
            answers_sha256=answers.sha256,
            judgements=list(judgements),
            controls=[],
        )

    before = AnswerRun(reviewed=False, language_model="m", results=refused)
    after = AnswerRun(reviewed=False, language_model="m", results=replied)
    verdict = Judgement(question="a", support=[FULL], correctness=correct)
    old = outcomes(questions, before, judged(before))
    new = outcomes(questions, after, judged(after, verdict))
    text = write_comparison(questions, old, new, "j")
    assert "No person has" in text
    assert "Only the version after is correct: 1 questions. Only the version before: 0." in text
    assert "p = 1.00" in text
    assert "gave 0 answerable questions exactly the same answer" in text
    incomplete = Judgement(
        question="a",
        support=[FULL],
        correctness=CorrectnessVerdict(reason="r", verdict="incomplete"),
    )
    noisy = outcomes(questions, after, judged(after, incomplete))
    text = write_comparison(questions, noisy, new, "j")
    assert "gave 1 answerable questions exactly the same answer" in text
    assert "contradicted itself on 1 of them" in text
    rows = list(csv.DictReader(io.StringIO(write_outcomes(old, new))))
    assert [(r["before"], r["after"]) for r in rows] == [
        ("refused", "correct"),
        ("refused", "answered"),
    ]

    with pytest.raises(MismatchError, match="other answers"):
        outcomes(questions, after, judged(before))
    with pytest.raises(MismatchError, match="no verdict"):
        outcomes(questions, after, judged(after))
    partial = after.model_copy(update={"results": replied[:1]})
    with pytest.raises(MismatchError, match="other questions"):
        outcomes(questions, partial, judged(partial))
