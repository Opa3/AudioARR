"""The sentences of the tools (core/hermes/texts.py): both languages say the same things."""

import string
from datetime import date

from audioarr.core.hermes.texts import TEXTS, day, duration, label, listing, percent, say
from audioarr.core.settings import HermesLanguage

DE, EN = HermesLanguage.DE, HermesLanguage.EN


def _placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def test_both_languages_have_the_same_keys_and_placeholders() -> None:
    assert set(TEXTS[DE]) == set(TEXTS[EN])
    assert {key: _placeholders(text) for key, text in TEXTS[DE].items()} == {
        key: _placeholders(text) for key, text in TEXTS[EN].items()
    }


def test_lists_and_names_read_like_a_sentence() -> None:
    assert listing(DE, ["1"]) == "1"
    assert listing(DE, ["1", "2", "3"]) == "1, 2 und 3"
    assert label(DE, "Dune", ["Frank Herbert"]) == "„Dune“ von Frank Herbert"
    assert label(EN, "Dune", ["A", "B", "C"]) == "“Dune” by A and B"
    assert label(EN, "Dune", []) == "“Dune”"


def test_times_are_rounded_and_end_a_sentence_once() -> None:
    assert duration(DE, 5) == "1 Min."
    assert duration(DE, 61) == "2 Min."
    assert duration(DE, 3 * 3600) == "3 Std."
    assert duration(EN, 3 * 86_400) == "3 days"
    assert day(DE, date(2027, 1, 5)) == "5.1."
    assert day(EN, date(2027, 1, 5)) == "Jan 5"
    assert say(DE, "coming.some", days=7, items="5.1.") == "In den nächsten 7 Tagen: 5.1."
    assert (percent(None), percent(0.456), percent(1.2)) == (0, 45, 100)
