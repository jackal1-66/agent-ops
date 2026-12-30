from typing import Any

import pytest

from agent_ops.answer import (
    REFUSALS,
    SUPPORT_RULES,
    Assistant,
    Draft,
    DraftCitation,
    DraftStatement,
    Support,
    build_prompt,
    check,
    is_verbatim,
)
from agent_ops.search import Mode, Passage, Searcher
from tests.conftest import FakeEmbedder, FakeLanguageModel, FakeReranker

PASSAGE = Passage(
    chunk_id=1,
    section_id=1,
    work="testgesetz",
    lang="de",
    anchor="art_1",
    context="TestG, Art. 1: Frist",
    url="https://example.org/#art_1",
    text="Die Frist für den «Einbau» beträgt\nneunzig Tage – nicht mehr.",
)
QUOTE = "Die Frist für den Einbau beträgt neunzig Tage"


class FixedSearcher(Searcher):
    def __init__(self, passages: list[Passage]) -> None:
        super().__init__(FakeEmbedder(), FakeReranker())
        self.passages = passages

    def search_from(
        self, conn: Any, query: str, limit: int, mode: Mode = "vector_rerank"
    ) -> list[Passage]:
        return self.passages[:limit]


def draft(*statements: tuple[str, int, str]) -> Draft:
    return Draft(
        found=bool(statements),
        statements=[
            DraftStatement(text=text, citations=[DraftCitation(passage=n, quote=quote)])
            for text, n, quote in statements
        ],
    )


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        (QUOTE, True),
        ("die frist für den “Einbau”   beträgt neunzig tage - nicht mehr", True),
        ("TestG, Art. 1: Frist", False),  # only the title
        ("neunzig Tage", False),
        ("Die Frist für den Einbau beträgt dreissig Tage", False),
        ("", False),
    ],
)
def test_quotes_must_be_in_the_passage(quote: str, expected: bool) -> None:
    assert is_verbatim(quote, PASSAGE) is expected


def test_statements_without_proof_are_removed() -> None:
    kept, removed = check(
        draft(
            ("Neunzig Tage.", 1, QUOTE),
            ("Erfunden.", 1, "Dieser Satz steht in keinem Dokument."),
            ("Falsche Nummer.", 2, QUOTE),
            ("Nummer null.", 0, QUOTE),
        ),
        [PASSAGE],
    )
    assert [s.text for s in kept] == ["Neunzig Tage."]
    assert removed == ["Erfunden.", "Falsche Nummer.", "Nummer null."]


def test_the_prompt_numbers_the_passages() -> None:
    prompt = build_prompt("Wie lange?", [PASSAGE, PASSAGE])
    assert "[1] TestG, Art. 1: Frist\nDie Frist" in prompt
    assert "[2] TestG" in prompt
    assert prompt.endswith("Question: Wie lange?")


def answer_with(
    reply: Draft, passages: list[Passage], *verdicts: Support
) -> tuple[Any, FakeLanguageModel]:
    model = FakeLanguageModel(reply, *verdicts)
    assistant = Assistant(FixedSearcher(passages), model)
    connection: Any = None
    return assistant.answer(connection, "Wie lange ist die Frist?"), model


def test_an_answer_shows_its_citations() -> None:
    answer, model = answer_with(draft(("Neunzig Tage.", 1, QUOTE)), [PASSAGE])
    assert answer.text == "Neunzig Tage. [1]"
    assert answer.refusal_reason is None
    assert answer.citations[0].passage is PASSAGE
    assert "Write the statements in German" in model.prompts[0][0]


@pytest.mark.parametrize(
    ("reply", "passages", "reason"),
    [
        (draft(), [PASSAGE], "not_in_documents"),
        (
            draft(("Dreissig Tage.", 1, "Die Frist beträgt dreissig Tage")),
            [PASSAGE],
            "no_valid_citation",
        ),
        (draft(("Neunzig Tage.", 1, QUOTE)), [], "no_passages"),
    ],
)
def test_refusals(reply: Draft, passages: list[Passage], reason: str) -> None:
    answer, model = answer_with(reply, passages)
    assert answer.refusal_reason == reason
    assert answer.text == REFUSALS["de"]
    assert answer.citations == []
    assert len(model.prompts) == (1 if passages else 0)


def test_quotes_that_prove_nothing_are_removed_and_weak_ones_marked() -> None:
    reply = draft(
        ("Dreissig Tage.", 1, QUOTE), ("Neunzig.", 1, QUOTE), ("Immer neunzig.", 1, QUOTE)
    )
    answer, model = answer_with(reply, [PASSAGE], "none", "full", "partial")
    assert answer.text == "Neunzig. [1] Immer neunzig. [2] (durch das Zitat nur teilweise belegt)"
    assert answer.unsupported == ("Dreissig Tage.",)
    assert answer.removed == ()
    system, prompt = model.prompts[1]
    assert system == SUPPORT_RULES
    assert prompt == f"Statement: Dreissig Tage.\n\nQuotes:\n\nTestG, Art. 1: Frist\n«{QUOTE}»"


def test_an_answer_without_any_proven_statement_is_a_refusal() -> None:
    answer, _ = answer_with(draft(("Dreissig Tage.", 1, QUOTE)), [PASSAGE], "none")
    assert answer.refusal_reason == "no_valid_citation"
    assert answer.text == REFUSALS["de"]
    assert answer.unsupported == ("Dreissig Tage.",)
