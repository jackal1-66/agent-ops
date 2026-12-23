import pytest

from agent_ops.language import detect_language


@pytest.mark.parametrize(
    ("question", "lang"),
    [
        ("Kann ich meinen Stromlieferanten wechseln?", "de"),
        ("Puis-je changer de fournisseur d’électricité ?", "fr"),
        ("Can I refuse a smart meter?", "en"),
        ("Was kostet ein Smart Meter?", "de"),
        ("StromVG 6", "de"),
    ],
)
def test_detect_language(question: str, lang: str) -> None:
    assert detect_language(question) == lang
