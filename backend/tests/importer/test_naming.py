import pytest
from pydantic import ValidationError

from audioarr.core.importer.naming import (
    clean_series_name,
    clean_title,
    file_name,
    format_position,
    is_placeholder_person,
    is_safe_name,
    name_key,
    normalize_position,
    render,
    same_person,
    sanitize,
    series_key,
    split_people,
    strip_narrator,
    title_core,
    title_words,
    titles_match,
    without_asin,
)
from audioarr.core.settings.schema import LibrarySettings

VALUES = {
    "author": "Robert Jordan",
    "series": "Das Rad der Zeit",
    "position": "14",
    "title": "Stadt des Verderbens",
    "subtitle": "",
    "language": "DE",
    "year": "2016",
    "narrator": "",
    "asin": "",
}


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        ("{series} ({language})", "Das Rad der Zeit (DE)"),
        ("{position} - {title}", "14 - Stadt des Verderbens"),
        ("{title} - {subtitle}", "Stadt des Verderbens"),
        ("{title} ({year}) [{narrator}]", "Stadt des Verderbens (2016)"),
        ("{position} - {subtitle} - {title}", "14 - Stadt des Verderbens"),
        ("{unknown}{title}", "Stadt des Verderbens"),
    ],
)
def test_render_drops_empty_placeholders(template: str, expected: str) -> None:
    assert render(template, VALUES) == expected


def test_render_without_language() -> None:
    assert render("{series} ({language})", {**VALUES, "language": ""}) == "Das Rad der Zeit"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Die Stadt der Träumenden Bücher", "Die Stadt der Träumenden Bücher"),
        ("Star Wars: Thrawn", "Star Wars - Thrawn"),
        ("AC/DC", "AC-DC"),
        ("Teil 1 / Teil 2", "Teil 1 - Teil 2"),
        ('Der "Hobbit"', "Der 'Hobbit'"),
        ("Wer? Wie? Was?", "Wer Wie Was"),
        ("<Titel>*", "Titel"),
        ("...versteckt", "versteckt"),
        ("Ende.", "Ende"),
        ("Tab\tund\nZeile\x00", "Tab und Zeile"),
        ("CON", "CON_"),
        ("..", ""),
        ("", ""),
    ],
)
def test_sanitize(name: str, expected: str) -> None:
    assert sanitize(name) == expected


def test_sanitize_composes_umlauts_and_limits_the_length() -> None:
    decomposed = "Bücher"
    assert sanitize(decomposed) == "Bücher"
    long = sanitize("ü" * 300)
    assert len(long.encode()) <= 200
    assert long == "ü" * 100


@pytest.mark.parametrize(
    ("name", "safe"),
    [
        ("Robert Jordan", True),
        ("..", False),
        (".audioarr-import", False),
        ("a/b", False),
        ("", False),
    ],
)
def test_is_safe_name(name: str, safe: bool) -> None:
    assert is_safe_name(name) is safe


def test_file_name_keeps_the_extension_and_falls_back_to_the_title() -> None:
    values = {**VALUES, "index": "003", "count": "129"}
    assert file_name("{index} - {title}", values, ".m4a") == "003 - Stadt des Verderbens.m4a"
    assert file_name("{subtitle}", values, ".m4b") == "Stadt des Verderbens.m4b"


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("J.R.R. Tolkien", "J. R. R. Tolkien"),
        ("Müller", "MUELLER"),
        ("Das Rad der Zeit", "das rad der zeit"),
        ("Café", "Cafe"),
        ("Percy  Jackson", "Percy-Jackson"),
    ],
)
def test_name_key_ignores_spelling(left: str, right: str) -> None:
    assert name_key(left) == name_key(right)


def test_name_key_keeps_other_scripts() -> None:
    assert name_key("Война и мир") == name_key("ВОЙНА И МИР")
    assert name_key("Война и мир")
    assert name_key("Война") != name_key("Мир")


def test_same_person() -> None:
    assert same_person("King, Stephen", "Stephen King")
    assert same_person("Ursula K. Le Guin", "Le Guin, Ursula K.")
    assert not same_person("Stephen King", "Stephen Fry")
    assert not same_person("", "")


def test_split_people() -> None:
    assert split_people("Robert Jordan, Brandon Sanderson") == [
        "Robert Jordan",
        "Brandon Sanderson",
    ]
    assert split_people("King, Stephen") == ["King, Stephen"]
    assert split_people("Terry Pratchett & Neil Gaiman") == ["Terry Pratchett", "Neil Gaiman"]
    assert split_people("Preston und Child") == ["Preston", "Child"]


@pytest.mark.parametrize(
    ("position", "width", "expected"),
    [
        ("1", 2, "01"),
        ("14", 2, "14"),
        ("1.5", 2, "01.5"),
        ("1,5", 1, "1.5"),
        ("1-3", 2, "1-3"),
        ("007", 1, "7"),
    ],
)
def test_format_position(position: str, width: int, expected: str) -> None:
    assert format_position(position, width) == expected


def test_normalize_position() -> None:
    assert normalize_position("01") == normalize_position("1") == "1"
    assert normalize_position("1,5") == "1.5"
    assert normalize_position(None) is None


def test_three_question_marks_are_spelled_out() -> None:
    """ "Die drei ???" would lose its name: Windows shares do not allow "?"."""
    assert sanitize("Die drei ??? und der Super-Papagei") == (
        "Die drei Fragezeichen und der Super-Papagei"
    )
    assert sanitize("Wer war es?") == "Wer war es"
    assert name_key("Die drei ???") == name_key("Die drei Fragezeichen")


def test_placeholder_people() -> None:
    assert is_placeholder_person("N.N.")
    assert is_placeholder_person("n. n.")
    assert is_placeholder_person("Unbekannt")
    assert not is_placeholder_person("Robert Arthur")


@pytest.mark.parametrize(
    ("name", "authors", "expected"),
    [
        ("Throne of Glass (German Edition)", (), "Throne of Glass"),
        ("Harry Potter [German Edition]", (), "Harry Potter"),
        ("Harry Potter - Gesprochen von Rufus Beck", (), "Harry Potter"),
        ("Warriors (Hunter)", ("Erin Hunter",), "Warriors"),
        ("Warriors (Hunter)", (), "Warriors (Hunter)"),
        # Another edition stays a series of its own.
        ("Percy Jackson (gekürzt)", ("Rick Riordan",), "Percy Jackson (gekürzt)"),
    ],
)
def test_clean_series_name(name: str, authors: tuple[str, ...], expected: str) -> None:
    assert clean_series_name(name, authors) == expected


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("The Heroes of Olympus (EN)", "Heroes Of Olympus"),
        ("Percy Jackson & the Olympians", "Percy Jackson and the Olympians"),
        ("Die drei ???", "Die drei Fragezeichen (DE)"),
        ("The Malazan Book of the Fallen", "Malazan Book of the Fallen Series"),
        ("Throne of Glass (German Edition)", "Throne of Glass (DE)"),
        ("Firsts-Reihe", "Firsts"),
    ],
)
def test_series_key_ignores_what_providers_add(left: str, right: str) -> None:
    assert series_key(left) == series_key(right)


def test_series_key_keeps_series_apart() -> None:
    assert series_key("The Witcher") != series_key("The Witcher Prequel")
    assert series_key("Die Nebelgeborenen") != series_key("Mistborn")
    assert series_key("Percy Jackson") != series_key("Percy Jackson (gekürzt)")


@pytest.mark.parametrize(
    ("title", "series", "expected"),
    [
        ("Hüter des Gesetzes (Die Nebelgeborenen 4)", "Die Nebelgeborenen", "Hüter des Gesetzes"),
        ("The Lost Hero (Heroes of Olympus Book 1)", "Heroes Of Olympus", "The Lost Hero"),
        (
            "Harry Potter and the Philosopher's Stone, Book 1",
            "Harry Potter",
            ("Harry Potter and the Philosopher's Stone"),
        ),
        (
            "Warriors: Omen of the Stars #2: Fading Echoes",
            "Warriors: Omen of the Stars",
            "Fading Echoes",
        ),
        ("Warriors: A Starless Clan #4: Thunder", "Warriors: A Starless Clan", "Thunder"),
        (
            "Warriors: Dawn of the Clans #4: The Blazing Star",
            "Dawn of the Clans",
            ("The Blazing Star"),
        ),
        (
            "Die Abenteuer des Apollo 1: Das verborgene Orakel",
            "Die Abenteuer des Apollo",
            ("Das verborgene Orakel"),
        ),
        ("Warrior Cats. In die Wildnis", "Warrior Cats", "In die Wildnis"),
        ("Kill Joy (German edition)", "A Good Girl's Guide to Murder", "Kill Joy"),
        (
            "Harry Potter und die Kammer des Schreckens - Gesprochen von Rufus Beck",
            "Harry Potter",
            "Harry Potter und die Kammer des Schreckens",
        ),
        # The series as a title's own beginning, and a part number, stay.
        ("Skyward - Der Ruf der Sterne", "Skyward", "Skyward - Der Ruf der Sterne"),
        ("Harry Potter und der Feuerkelch", "Harry Potter", "Harry Potter und der Feuerkelch"),
        ("Die Originalmusik - Teil 01", "Die drei Fragezeichen", "Die Originalmusik - Teil 01"),
        (
            "A Court of Silver Flames (2 of 2)",
            "A Court of Thorns and Roses",
            ("A Court of Silver Flames (2 of 2)"),
        ),
    ],
)
def test_clean_title(title: str, series: str, expected: str) -> None:
    assert clean_title(title, series) == expected


@pytest.mark.parametrize(
    ("folder", "catalog", "series"),
    [
        ("und der Super-Papagei", "Die drei ??? und der Super-Papagei", "Die drei ???"),
        (
            "A Court of Wings and Ruin",
            "A Court of Wings and Ruin (10th Anniversary Recording)",
            None,
        ),
        ("The Path of Daggers", "Path of Daggers", None),
        ("Die weisse Burg", "Die weiße Burg", None),
        ("Cytonic", "Cytonic - Unendlich weit von Zuhause", None),
        ("The Lightning Thief", "Percy Jackson and the Lightning Thief", None),
        (
            "The Harbor of Glass",
            "Warriors: The Broken Code #5: The Harbor of Glass",
            ("Warriors: The Broken Code"),
        ),
    ],
)
def test_titles_match_despite_additions(folder: str, catalog: str, series: str | None) -> None:
    assert titles_match(folder, catalog, series)


def test_titles_of_other_books_do_not_match() -> None:
    assert not titles_match("Die Herrschaft der Seanchaner", "Die Straße des Speers")
    assert not titles_match("Willful Child: Wrath of Betty", "Willful Child", "Willful Child")
    assert not titles_match("Wyrd Sisters", "Witches Abroad", "Discworld")


def test_title_core_and_words() -> None:
    assert title_core("Harry Potter and the Sorcerer's Stone {Jim Dale}") == (
        "harry potter and the sorcerer s stone"
    )
    assert strip_narrator("01 - Mort {Nigel Planer}") == "01 - Mort"
    assert title_words("The Writer's Study Guide") == {"writer", "study", "guide"}
    assert title_words("Die drei ??? und der Fluch des Rubins", "Die drei ???") == {
        "fluch",
        "rubins",
    }


# --- templates in the settings ---------------------------------------------------------------


def test_default_templates_are_valid() -> None:
    settings = LibrarySettings()
    assert settings.series_folder_template == "{author}/{series} ({language})/{position} - {title}"
    assert settings.multi_file_template == "{index} - {title}"
    assert settings.transfer_mode == "hardlink"


@pytest.mark.parametrize(
    ("field", "template"),
    [
        ("series_folder_template", "{author}/{title.__class__}"),
        ("series_folder_template", "{author}/{title!r}"),
        ("series_folder_template", "{author}/{nope}/{title}"),
        ("series_folder_template", "{author}/{title}"),
        ("series_folder_template", "{author}/{series}/{position}/{title}"),
        ("series_folder_template", "{author}/../{series}/{title}"),
        ("series_folder_template", "{author}/{title}/{series}"),
        ("standalone_folder_template", "{author}/{series}/{title}"),
        ("multi_file_template", "{title}"),
        ("multi_file_template", "CD/{index}"),
        ("single_file_template", "{author}"),
        ("folder_mode", "999"),
        ("file_mode", "rw-r--r--"),
    ],
)
def test_invalid_settings_are_rejected(field: str, template: str) -> None:
    with pytest.raises(ValidationError):
        LibrarySettings(**{field: template})


def test_modes_accept_a_leading_zero() -> None:
    assert LibrarySettings(folder_mode="0755", file_mode="644").folder_mode == "755"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Morning on the Harvest [B0EXAMPLE1]", "Morning on the Harvest"),
        ("Morning on the Harvest (B0EXAMPLE1)", "Morning on the Harvest"),
        ("Morning on the Harvest [ASIN: B0EXAMPLE1]", "Morning on the Harvest"),
        ("Morning on the Harvest [b0example1]", "Morning on the Harvest"),
        ("Morning on the Harvest - B0EXAMPLE1", "Morning on the Harvest"),
        ("Morning on the Harvest B0EXAMPLE1", "Morning on the Harvest"),
        (
            "03 - Morning on the Harvest [B0EXAMPLE1] {Paul Archer}",
            "03 - Morning on the Harvest {Paul Archer}",
        ),
        ("The Lanterns of Tide and Ash [1234567890]", "The Lanterns of Tide and Ash"),
        # Not an ASIN:
        ("Morning on the Harvest", "Morning on the Harvest"),
        ("Das Rad der Zeit [Hörbuch]", "Das Rad der Zeit [Hörbuch]"),
        ("Title (2020)", "Title (2020)"),
        ("B0EXAMPLE1 Morning", "B0EXAMPLE1 Morning"),
        ("[B0EXAMPLE1]", "[B0EXAMPLE1]"),
    ],
)
def test_without_asin(name: str, expected: str) -> None:
    assert without_asin(name) == expected
