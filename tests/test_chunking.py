import pytest

from agent_ops.chunking import split_text


def test_short_text_stays_whole() -> None:
    assert split_text("1 Eins\n2 Zwei") == ["1 Eins\n2 Zwei"]
    assert split_text("") == []


def test_lines_are_kept_together() -> None:
    assert split_text("aaaa\nbbbb\ncccc", max_chars=9) == ["aaaa\nbbbb", "cccc"]


def test_long_lines_are_cut_at_sentences_then_at_words() -> None:
    assert split_text("Das ist eins. Das ist zwei.", max_chars=15) == [
        "Das ist eins.",
        "Das ist zwei.",
    ]
    assert split_text("ein sehr langer Satz", max_chars=9) == ["ein sehr", "langer", "Satz"]
    assert split_text("x" * 25, max_chars=10) == ["x" * 10, "x" * 10, "x" * 5]


@pytest.mark.parametrize("max_chars", [1, 7, 40, 200])
def test_nothing_is_lost_and_no_chunk_is_too_long(max_chars: int) -> None:
    text = "\n".join(f"{n} Satz Nummer {n}. Noch ein Satz; und mehr!" for n in range(20))
    chunks = split_text(text, max_chars)
    assert all(0 < len(chunk) <= max_chars for chunk in chunks)
    assert "".join("".join(chunks).split()) == "".join(text.split())


def test_the_limit_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        split_text("a", 0)
