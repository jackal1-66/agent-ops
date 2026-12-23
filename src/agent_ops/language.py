"""Guess whether a question is German, French or English."""

import re

from agent_ops.sources import LANGS, Lang

# Frequent short words that belong to one of the three languages only.
WORDS: dict[Lang, str] = {
    "de": """
        der das den dem ein eine einen einem einer und oder ist sind war wird werden kann können
        darf dürfen muss müssen ich wir mein meine meinen unser wie was wer wann warum welche
        welcher welches nicht mit von für auf bei zum zur im wenn gibt hat haben mein
    """,
    "fr": """
        le la les un une des du et ou est sont était peut peuvent doit doivent je nous vous mon
        ma mes notre comment quel quelle quels quelles quand pourquoi qui que quoi ne pas avec
        pour sur dans au aux si il elle combien ai avons mes ce cette
    """,
    "en": """
        the a an and or is are was were can could may must should i we my our how what who when
        why which does do did not with of for on at to from if there it has have much many be by
        this that
    """,
}


WORD_SETS = {lang: frozenset(words.split()) for lang, words in WORDS.items()}


def detect_language(question: str) -> Lang:
    """The language with the most typical words; German, the most common one here, if equal."""
    words = re.findall(r"[^\W\d_]+", question.lower())
    counts = {lang: sum(word in WORD_SETS[lang] for word in words) for lang in LANGS}
    return max(LANGS, key=lambda lang: counts[lang])
