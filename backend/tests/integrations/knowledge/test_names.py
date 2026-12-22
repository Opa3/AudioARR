"""When two spellings of a title or an author are the same."""

import pytest

from audioarr.integrations.knowledge.names import (
    authors_only,
    matches_with_subtitle,
    person_key,
    same_person,
    search_texts,
    title_key,
)


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("Frank Herbert", "Frank Herbert"),
        ("J.K. Rowling", "J. K. Rowling"),
        ("Joanne Rowling", "J.K. Rowling"),
        ("frank herbert", "Frank Herbert"),
        ("Jules Verne", "Jules Verne"),
        ("Fjodor Dostojewski", "Fjodor Dostojewski"),
        ("Åsa Larsson", "Asa Larsson"),
        ("Cixin Liu", "Liu Cixin"),
    ],
)
def test_the_same_person(left: str, right: str) -> None:
    assert same_person(left, right)


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("Frank Herbert", "Brian Herbert"),
        ("Frank Herbert", "Frank Miller"),
        ("", "Frank Herbert"),
        ("Herbert", ""),
        ("Frank Herbert", "Herbert Brian"),
        ("Jean Paul Sartre", "Sartre Paul Jean"),
    ],
)
def test_not_the_same_person(left: str, right: str) -> None:
    assert not same_person(left, right)


def test_translators_and_editors_are_no_authors() -> None:
    names = ["Frank Herbert", "Jane Doe - translator", "Max Muster - Übersetzer", "Eva - editor"]

    assert authors_only(names) == ("Frank Herbert",)


def test_a_person_key_is_the_first_letter_and_the_last_name() -> None:
    assert person_key("J.K. Rowling") == "j rowling"
    assert person_key("Joanne Rowling") == "j rowling"
    assert person_key("") == ""


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("Dune", "dune"),
        ("The Hobbit", "Hobbit"),
        ("Der Wüstenplanet", "Der Wüstenplanet (Ungekürzt)"),
        ("Harry Potter und der Stein der Weisen", "Harry Potter und der Stein der Weisen"),
        ("Fahrenheit 451", "Fahrenheit 451"),
        ("Ä", "A"),
    ],
)
def test_the_same_title(left: str, right: str) -> None:
    assert title_key(left) == title_key(right)


@pytest.mark.parametrize(
    "title",
    [
        "Dune: Roman",
        "Dune - Roman",
        "Dune: A Novel (Unabridged)",
        "Dune \u2013 Der Wüstenplanet",
        "Dune: Der Wüstenplanet",
    ],
)
def test_a_subtitle_that_adds_nothing_is_the_same_book(title: str) -> None:
    assert matches_with_subtitle(title, {"dune", "wustenplanet"})


@pytest.mark.parametrize(
    "title", ["Dune: Messiah", "Dune Messiah", "Dune", "Messiah: Roman", "  (Hörbuch) ", ""]
)
def test_another_subtitle_is_another_book(title: str) -> None:
    assert not matches_with_subtitle(title, {"dune", "wustenplanet"})


def test_what_to_search_for_is_the_title_then_its_first_part() -> None:
    assert search_texts("Dune: Roman (Ungekürzt)") == ["Dune: Roman", "Dune"]
    assert search_texts("Dune") == ["Dune"]
    assert search_texts("") == []
