"""What a book of the library is, from catalog, metadata.json and Audiobookshelf (UP-24).

Cases where the catalog is not right about a folder.
"""

from typing import Any

from audioarr.core.library.layout import (
    CheckStatus,
    IdentitySource,
    LayoutCheck,
    LayoutCode,
    check_layout,
)
from audioarr.core.library.review import clear_ai_series, set_ai_series, shelf_entry
from audioarr.core.library.sorting import follow_folders
from audioarr.core.settings.schema import LibrarySettings
from audioarr.core.types import Language
from audioarr.db.models import Author, Book, BookAuthor, LibraryItem, Series, SeriesBook

SETTINGS = LibrarySettings(root="/data/books")


def book(
    book_id: int,
    title: str,
    authors: tuple[str, ...],
    series: list[tuple[str, str | None]] | None = None,
    language: Language = Language.DE,
) -> Book:
    row = Book(id=book_id, title=title, language=language, editions=[])
    row.author_links = [
        BookAuthor(author=Author(name=name), position=index) for index, name in enumerate(authors)
    ]
    row.series_links = [
        SeriesBook(
            series=Series(name=name, language=language), position=position, is_primary=index == 0
        )
        for index, (name, position) in enumerate(series or [])
    ]
    return row


def facts(
    title: str,
    authors: list[str],
    series: list[tuple[str, str | None]] | None = None,
    language: str | None = "de",
) -> dict[str, Any]:
    entries = [{"name": name, "sequence": sequence} for name, sequence in series or []]
    return {
        "title": title,
        "authors": authors,
        "series": entries,
        "language": language,
        "metadata_file": True,
        "server": {"title": title, "authors": authors, "series": entries},
    }


def item(
    item_id: int,
    path: str,
    detected: dict[str, Any],
    linked: Book | None = None,
    **extra: Any,
) -> LibraryItem:
    row = LibraryItem(id=item_id, path=path, detected={**detected, **extra}, managed=False)
    if linked is not None:
        row.book = linked
        row.book_id = linked.id
        row.edition_id = 1
    return row


def checked(*items: LibraryItem) -> dict[int, LayoutCheck]:
    return check_layout([shelf_entry(row) for row in items], SETTINGS)


def test_the_series_folder_of_metadata_json_beats_another_catalog_series() -> None:
    """Audible lists "Der letzte Wunsch" in "The Witcher Prequel"; the folder, metadata.json
    and Audiobookshelf say "The Witcher". A move would only part folder and display."""
    wish = item(
        1,
        "Andrzej Sapkowski/The Witcher (DE)/01 - Der letzte Wunsch",
        facts("Der letzte Wunsch", ["Andrzej Sapkowski"], [("The Witcher (DE)", "1")]),
        book(1, "Der letzte Wunsch", ("Andrzej Sapkowski",), [("The Witcher Prequel", "1")]),
    )
    storm = item(
        2,
        "Andrzej Sapkowski/The Witcher (DE)/08 - Zeit des Sturms",
        facts("Zeit des Sturms", ["Andrzej Sapkowski"], [("The Witcher (DE)", "8")]),
        book(2, "Zeit des Sturms", ("Andrzej Sapkowski",), [("The Witcher Prequel", "2")]),
    )

    entry = shelf_entry(wish)
    checks = checked(wish, storm)

    assert entry.identity is not None
    assert (entry.identity.series, entry.identity.position) == ("The Witcher", "1")
    assert entry.identity.sure is True
    assert [c.status for c in checks.values()] == [CheckStatus.OK, CheckStatus.OK]
    assert checks[1].codes == [LayoutCode.CATALOG_SERIES_DIFFERS]
    assert checks[1].findings[0].detail == "The Witcher Prequel #1"


def test_another_volume_number_of_the_same_series_is_kept_too() -> None:
    """The German "Throne of Glass" is split into more volumes than the English one."""
    ash = item(
        1,
        "Sarah J. Maas/Throne of Glass (DE)/04 - Herrscherin über Asche und Zorn",
        facts("Herrscherin über Asche und Zorn", ["Sarah J. Maas"], [("Throne of Glass", "4")]),
        book(
            1,
            "Herrscherin über Asche und Zorn",
            ("Sarah J. Maas",),
            [("Throne of Glass (German Edition)", "7")],
        ),
    )

    entry = shelf_entry(ash)
    [check] = checked(ash).values()

    assert check.status is CheckStatus.OK
    # Possibly a link to another volume: no proof of a duplicate.
    assert entry.book_id is None


def test_the_series_link_the_folder_names_is_taken() -> None:
    rites = item(
        1,
        "Terry Pratchett/Discworld - Witches (EN)/01 - Equal Rites",
        facts("Equal Rites", ["Terry Pratchett"], [("Discworld - Witches", "1")], "en"),
        book(
            1,
            "Equal Rites",
            ("Terry Pratchett",),
            [("Discworld", "3"), ("Discworld - Witches", "1")],
            Language.EN,
        ),
    )

    [check] = checked(rites).values()

    assert check.status is CheckStatus.OK
    assert check.findings == []


def test_a_catalog_book_that_does_not_fit_is_not_followed() -> None:
    """Linked to a study guide that Audible lists as "Harry Potter" #1."""
    stone = item(
        1,
        "J.K. Rowling/Harry Potter (EN)/01 - Harry Potter and the Sorcerer's Stone {Jim Dale}",
        facts(
            "Harry Potter and the Sorcerer's Stone",
            ["J.K. Rowling"],
            [("Harry Potter", "1")],
            "en",
        ),
        book(
            7, "The Writer's Study Guide", ("Savannah Gilbo",), [("Harry Potter", "1")], Language.EN
        ),
    )

    entry = shelf_entry(stone)
    [check] = checked(stone).values()

    assert entry.identity is not None
    assert entry.identity.source is IdentitySource.METADATA
    assert entry.book_id is None
    assert check.expected_path == check.rel_path
    assert check.status is CheckStatus.REVIEW
    assert check.findings[0].code is LayoutCode.CATALOG_MISMATCH
    assert "Savannah Gilbo" in check.findings[0].detail


def test_a_wrong_link_is_found_without_metadata_json_too() -> None:
    """Linked by series and volume number of the folder names alone."""
    stone = item(
        1,
        "J.K. Rowling/Harry Potter (EN)/01 - Harry Potter and the Sorcerer's Stone {Jim Dale}",
        {"title": "Harry Potter and the Sorcerer's Stone", "metadata_file": False},
        book(
            7, "The Writer's Study Guide", ("Savannah Gilbo",), [("Harry Potter", "1")], Language.EN
        ),
    )

    [check] = checked(stone).values()

    # Nothing but the folder names is left to go by.
    assert check.status is CheckStatus.UNIDENTIFIED
    assert check.expected_path is None
    assert LayoutCode.CATALOG_MISMATCH in check.codes


def test_another_episode_with_the_same_words_is_another_book() -> None:
    """Die drei ??? 166 "und die brennende Stadt" linked to "Enwor 2: Die brennende Stadt"."""
    town = item(
        1,
        "Robert Arthur/Die drei Fragezeichen (DE)/166 - und die brennende Stadt",
        facts(
            "und die brennende Stadt",
            ["André Minninger"],
            [("Die drei Fragezeichen (DE)", "166")],
        ),
        book(1, "Die brennende Stadt", ("Wolfgang Hohlbein",), [("Enwor [German Edition]", "2")]),
    )

    [check] = checked(town).values()

    assert check.expected_path == check.rel_path
    assert check.codes == [LayoutCode.CATALOG_MISMATCH]


def test_a_link_by_hand_is_always_followed() -> None:
    linked = item(
        1,
        "Niemand/Ein unbekanntes Buch",
        {"title": "Ein unbekanntes Buch", "metadata_file": False},
        book(1, "Das Auge der Welt", ("Robert Jordan",), [("Das Rad der Zeit", "2")]),
        linked_by_hand=True,
    )

    [check] = checked(linked).values()

    assert check.status is CheckStatus.MISPLACED
    assert check.expected_path == "Robert Jordan/Das Rad der Zeit (DE)/02 - Das Auge der Welt"
    assert check.sure is True


def test_die_drei_fragezeichen_stay_together() -> None:
    """Audible names "N.N." or the writer of each episode and the series "Die drei ???";
    metadata.json the series "Die drei Fragezeichen (DE)" as Audiobookshelf wrote it."""
    first = item(
        1,
        "Robert Arthur/Die drei Fragezeichen (DE)/05 - und der Fluch des Rubins",
        facts(
            "und der Fluch des Rubins",
            ["Robert Arthur"],
            [("Die drei Fragezeichen (DE)", "5")],
        ),
        book(1, "Die drei ??? und der Fluch des Rubins", ("N.N.",), [("Die drei ???", "5")]),
    )
    later = item(
        2,
        "Robert Arthur/Die drei Fragezeichen (DE)/18 - und die Geisterinsel",
        facts(
            "und die Geisterinsel",
            ["Robert Arthur"],
            [("Die drei Fragezeichen (DE)", "18")],
        ),
        book(2, "Die drei ??? und die Geisterinsel", ("H.G. Francis",), [("Die drei ???", "18")]),
    )
    only_metadata = item(
        3,
        "Robert Arthur/Die drei Fragezeichen (DE)/120 - Der schwarze Skorpion",
        facts(
            "Der schwarze Skorpion",
            ["André Minninger"],
            [("Die drei Fragezeichen (DE)", "120")],
        ),
    )

    entries = [shelf_entry(row) for row in (first, later, only_metadata)]
    checks = checked(first, later, only_metadata)

    assert entries[0].identity is not None
    # "N.N." names nobody: the author of metadata.json is taken.
    assert entries[0].identity.authors == ("Robert Arthur",)
    # Not "Die drei Fragezeichen (DE) (DE)".
    assert entries[2].identity is not None
    assert entries[2].identity.series == "Die drei Fragezeichen"
    assert [c.status for c in checks.values()] == [CheckStatus.OK] * 3
    assert [c.findings for c in checks.values()] == [[], [], []]


def test_the_language_suffix_of_the_folder_is_a_source() -> None:
    skyward = item(
        1,
        "Brandon Sanderson/Skyward (EN)/01 - Skyward",
        {"title": "Skyward", "metadata_file": False, "language": "en"},
        book(1, "Skyward", ("Brandon Sanderson",), [("Skyward", "1")], Language.DE),
    )

    [check] = checked(skyward).values()

    assert check.expected_path == "Brandon Sanderson/Skyward (DE)/01 - Skyward"
    assert check.sure is False
    assert LayoutCode.SOURCES_DISAGREE in check.codes


def test_a_move_keeps_the_catalog_names_of_another_series() -> None:
    """After a move into "The Witcher (DE)" the catalog series "The Witcher Prequel" keeps
    its own folder name, and an author folder of another person is not taken over."""
    wish = book(1, "Der letzte Wunsch", ("Andrzej Sapkowski",), [("The Witcher Prequel", "1")])
    rubin = book(2, "Die drei ??? und der Fluch des Rubins", ("N.N.",), [("Die drei ???", "5")])

    follow_folders(wish, ["Andrzej Sapkowski", "The Witcher (DE)", "01 - Der letzte Wunsch"])
    follow_folders(
        rubin, ["Robert Arthur", "Die drei Fragezeichen (DE)", "05 - und der Fluch des Rubins"]
    )

    assert wish.series_links[0].series.folder_name is None
    assert wish.author_links[0].author.folder_name == "Andrzej Sapkowski"
    assert wish.folder_name == "01 - Der letzte Wunsch"
    # "Die drei ???" and "Die drei Fragezeichen" are the same series, "N.N." is nobody.
    assert rubin.series_links[0].series.folder_name == "Die drei Fragezeichen (DE)"
    assert rubin.author_links[0].author.folder_name is None


TRESS = "Weit über der smaragdgrünen See"


def test_a_series_without_number_in_metadata_json_is_a_series() -> None:
    """The catalog knows no series for the book, metadata.json names "Secret Projects" without
    a number. The book belongs there: author, series, book."""
    tress = item(
        1,
        f"Brandon Sanderson/Cosmere Standalones (DE)/{TRESS}",
        facts(TRESS, ["Brandon Sanderson"], [("Secret Projects", None)]),
        book(1, TRESS, ("Brandon Sanderson",)),
    )

    entry = shelf_entry(tress)
    checks = checked(tress)

    assert entry.identity is not None
    assert (entry.identity.series, entry.identity.position) == ("Secret Projects", None)
    assert checks[1].status is CheckStatus.MISPLACED
    assert checks[1].expected_path == f"Brandon Sanderson/Secret Projects (DE)/{TRESS}"
    assert checks[1].codes == [LayoutCode.SERIES_FOLDER, LayoutCode.POSITION_MISSING]
    # The number is unknown: a person looks before the book moves.
    assert checks[1].sure is False


def test_a_book_without_number_stays_in_the_series_folder_metadata_json_names() -> None:
    """Also after the move above, and in a folder Audiobookshelf shows as a series because
    it took the name from the folder."""
    tress = item(
        1,
        f"Brandon Sanderson/Secret Projects (DE)/{TRESS}",
        facts(TRESS, ["Brandon Sanderson"], [("Secret Projects", None)]),
        book(1, TRESS, ("Brandon Sanderson",)),
    )
    elantris = item(
        2,
        "Brandon Sanderson/Cosmere Standalones (DE)/Elantris",
        facts("Elantris", ["Brandon Sanderson"], [("Cosmere Standalones (DE)", None)]),
        book(2, "Elantris", ("Brandon Sanderson",)),
    )

    checks = checked(tress, elantris)

    assert [c.status for c in checks.values()] == [CheckStatus.OK, CheckStatus.OK]
    # Only the note that the catalog knows no series.
    assert [c.codes for c in checks.values()] == [[LayoutCode.CATALOG_SERIES_DIFFERS]] * 2


ARCANUM = "Brandon Sanderson/Collections/Arcanum Unbounded"


def arcanum(
    catalog: tuple[str, str | None],
    metadata: tuple[str, str | None],
    server: tuple[str, str | None],
) -> LibraryItem:
    """The collection in a folder of its own, with what each source says about its series."""
    detected = facts("Arcanum Unbounded", ["Brandon Sanderson"], [metadata], "en")
    detected["server"]["series"] = [{"name": server[0], "sequence": server[1]}]
    linked = book(
        1,
        "Arcanum Unbounded: The Cosmere Collection",
        ("Brandon Sanderson",),
        [catalog],
        Language.EN,
    )
    return item(1, ARCANUM, detected, linked)


def final_empire() -> LibraryItem:
    return item(
        2,
        "Brandon Sanderson/Mistborn (EN)/01 - The Final Empire",
        facts("The Final Empire", ["Brandon Sanderson"], [("Mistborn", "1")], "en"),
        book(
            2, "The Final Empire", ("Brandon Sanderson",), [("The Mistborn Saga", "1")], Language.EN
        ),
    )


def test_a_series_without_number_does_not_pull_a_book_out_of_its_folder() -> None:
    """Audible lists the collection "Arcanum Unbounded" in "The Mistborn Saga", without a
    number, and Audiobookshelf repeats that after a match. metadata.json names the folder the
    book lies in, "Collections". It is no Mistborn volume and stays where a person put it."""
    collection = arcanum(
        catalog=("The Mistborn Saga", None),
        metadata=("Collections", None),
        server=("The Mistborn Saga", None),
    )

    entry = shelf_entry(collection)
    checks = checked(collection, final_empire())

    assert entry.identity is not None
    assert (entry.identity.series, entry.identity.position) == ("Collections", None)
    # Only the language suffix of the template is missing; never into "Mistborn (EN)".
    assert checks[1].expected_path == "Brandon Sanderson/Collections (EN)/Arcanum Unbounded"
    assert checks[1].codes == [
        LayoutCode.LANGUAGE_SUFFIX,
        LayoutCode.CATALOG_SERIES_DIFFERS,
        LayoutCode.SOURCES_DISAGREE,
        LayoutCode.POSITION_MISSING,
    ]
    notes = {finding.code: finding.detail for finding in checks[1].findings}
    assert notes[LayoutCode.CATALOG_SERIES_DIFFERS] == "The Mistborn Saga"
    # The series is the one of metadata.json, and the note says so.
    assert notes[LayoutCode.SOURCES_DISAGREE] == (
        "Serie: metadata.json „Collections“, Audiobookshelf „The Mistborn Saga“"
    )
    assert checks[1].sure is False


def test_a_numbered_series_still_beats_the_folder_when_the_shelf_is_split() -> None:
    """A volume number is a fact about the book. When the catalog or Audiobookshelf know one
    and only metadata.json names the folder, the catalog decides as before."""
    by_catalog = arcanum(
        catalog=("The Mistborn Saga", "7"),
        metadata=("Collections", None),
        server=("The Mistborn Saga", None),
    )
    by_server = arcanum(
        catalog=("The Mistborn Saga", None),
        metadata=("Collections", None),
        server=("The Mistborn Saga", "7"),
    )

    for row in (by_catalog, by_server):
        entry = shelf_entry(row)
        checks = checked(row, final_empire())

        assert entry.identity is not None
        assert entry.identity.series == "The Mistborn Saga"
        assert (checks[1].expected_path or "").startswith("Brandon Sanderson/Mistborn (EN)/")
        assert LayoutCode.SOURCES_DISAGREE in checks[1].codes
        assert checks[1].sure is False


SPLIT = {
    "catalog": ("The Mistborn Saga", None),
    "metadata": ("Collections", None),
    "server": ("The Mistborn Saga", None),
}


def test_the_model_decides_the_series_of_a_book_without_number() -> None:
    """No source knows a volume number for the collection, and they name a series it only
    touches. The language model looked at the folder and says it belongs to none: author,
    book."""
    collection = arcanum(
        catalog=("The Mistborn Saga", None),
        metadata=("The Mistborn Saga", None),
        server=("The Mistborn Saga", None),
    )
    assert set_ai_series(collection, None, None) is True
    assert set_ai_series(collection, " ", "3") is False

    entry = shelf_entry(collection)
    checks = checked(collection, final_empire())

    assert entry.identity is not None
    assert (entry.identity.series, entry.identity.position) == (None, None)
    assert checks[1].expected_path == "Brandon Sanderson/Arcanum Unbounded"
    assert checks[1].codes == [LayoutCode.NOT_IN_SERIES, LayoutCode.AI_SERIES]
    assert checks[1].findings[-1].detail == "keine Serie"
    # What rests on the model is never sure: a person looks before the book moves.
    assert checks[1].sure is False

    # After the move the book is in order, whatever its sources go on saying.
    collection.path = "Brandon Sanderson/Arcanum Unbounded"
    moved = checked(collection, final_empire())
    assert moved[1].status is CheckStatus.OK
    assert moved[1].codes == [LayoutCode.AI_SERIES]

    # Without the decision the rules are back.
    assert clear_ai_series(collection) is True
    assert clear_ai_series(collection) is False
    assert LayoutCode.AI_SERIES not in checked(collection, final_empire())[1].codes


def test_a_book_without_series_stays_in_the_folder_its_metadata_names() -> None:
    """metadata.json names "Collections", the folder a person put the collection into, as
    its series. The model says it has none: it stays there, and folder and display in
    Audiobookshelf keep saying the same. Only the language suffix is adapted."""
    collection = arcanum(**SPLIT)
    set_ai_series(collection, None, None)

    entry = shelf_entry(collection)
    checks = checked(collection, final_empire())

    assert entry.identity is not None
    assert (entry.identity.series, entry.identity.position) == ("Collections", None)
    assert checks[1].expected_path == "Brandon Sanderson/Collections (EN)/Arcanum Unbounded"
    # Which series the sources name is no longer asked.
    assert checks[1].codes == [
        LayoutCode.LANGUAGE_SUFFIX,
        LayoutCode.CATALOG_SERIES_DIFFERS,
        LayoutCode.AI_SERIES,
        LayoutCode.POSITION_MISSING,
    ]
    assert checks[1].findings[2].detail == "keine Serie, bleibt im Sammelordner"
    assert checks[1].sure is False

    collection.path = "Brandon Sanderson/Collections (EN)/Arcanum Unbounded"
    renamed = checked(collection, final_empire())
    assert renamed[1].status is CheckStatus.OK
    assert renamed[1].codes == [LayoutCode.CATALOG_SERIES_DIFFERS, LayoutCode.AI_SERIES]


def test_the_model_names_the_series_and_the_template_does_the_rest() -> None:
    """The same pattern as for every book: author, series with language, number and title."""
    tress = item(
        1,
        f"Brandon Sanderson/Cosmere Standalones (DE)/{TRESS}",
        facts(TRESS, ["Brandon Sanderson"], [("Secret Projects", None)]),
        book(1, TRESS, ("Brandon Sanderson",)),
    )
    # Written the way the model may write it; the series keeps the name metadata.json uses.
    set_ai_series(tress, "secret  projects (DE)", " 1 ")

    checks = checked(tress)

    assert tress.detected["ai_series"] == {
        "series": "secret projects",
        "position": "1",
        "book_id": 1,
    }
    assert checks[1].expected_path == f"Brandon Sanderson/Secret Projects (DE)/01 - {TRESS}"
    assert checks[1].codes == [
        LayoutCode.SERIES_FOLDER,
        LayoutCode.BOOK_FOLDER,
        LayoutCode.AI_SERIES,
    ]
    assert checks[1].findings[-1].detail == "Secret Projects #1"
    assert checks[1].sure is False

    # A series the sources do not name gets the name of the model, without a number here.
    set_ai_series(tress, "Die Geheimprojekte", None)
    other = checked(tress)
    assert other[1].expected_path == f"Brandon Sanderson/Die Geheimprojekte (DE)/{TRESS}"
    assert other[1].codes == [
        LayoutCode.SERIES_FOLDER,
        LayoutCode.AI_SERIES,
        LayoutCode.POSITION_MISSING,
    ]


def test_the_model_can_take_a_collection_into_the_series_of_the_catalog() -> None:
    collection = arcanum(**SPLIT)
    set_ai_series(collection, "the mistborn saga", None)

    checks = checked(collection, final_empire())

    # The folder the series has already, and no note that the book stays.
    assert checks[1].expected_path == "Brandon Sanderson/Mistborn (EN)/Arcanum Unbounded"
    assert checks[1].codes == [
        LayoutCode.SERIES_FOLDER,
        LayoutCode.AI_SERIES,
        LayoutCode.POSITION_MISSING,
    ]
    assert checks[1].findings[1].detail == "The Mistborn Saga"


def test_a_decision_of_the_model_for_another_book_does_not_count() -> None:
    """The folder was linked anew since the model looked at it."""
    collection = arcanum(**SPLIT)
    set_ai_series(collection, None, None)
    collection.book_id = 7

    checks = checked(collection, final_empire())

    assert checks[1].expected_path == "Brandon Sanderson/Collections (EN)/Arcanum Unbounded"
    assert LayoutCode.AI_SERIES not in checks[1].codes
    assert LayoutCode.SOURCES_DISAGREE in checks[1].codes


def test_a_volume_number_a_source_knows_is_not_for_the_model_to_decide() -> None:
    """The rules stay as they are wherever catalog, metadata.json or Audiobookshelf know a
    number, also one of them alone."""
    numbered = arcanum(
        catalog=("The Mistborn Saga", None),
        metadata=("Collections", None),
        server=("The Mistborn Saga", "3.5"),
    )
    plain = checked(numbered, final_empire())[1]
    set_ai_series(numbered, None, None)
    volume = final_empire()
    set_ai_series(volume, None, None)

    checks = checked(numbered, volume)

    assert (checks[1].expected_path, checks[1].codes) == (plain.expected_path, plain.codes)
    assert checks[2].status is CheckStatus.OK
    assert LayoutCode.AI_SERIES not in checks[2].codes


def test_a_numbered_volume_folder_of_another_series_is_not_for_the_model_either() -> None:
    winds = item(
        1,
        "Brandon Sanderson/Die Sturmlicht-Chroniken (DE)/02 - Der Pfad der Winde",
        facts("Der Pfad der Winde", ["Brandon Sanderson"], [("Kosmeer", None)]),
        book(1, "Der Pfad der Winde", ("Brandon Sanderson",)),
    )
    set_ai_series(winds, None, None)

    checks = checked(winds)

    assert checks[1].status is CheckStatus.OK
    assert checks[1].codes == [LayoutCode.CATALOG_WITHOUT_SERIES]


def test_a_numbered_volume_keeps_the_series_of_its_folders() -> None:
    """A series without number in metadata.json does not take the number of the folder away."""
    winds = item(
        1,
        "Brandon Sanderson/Die Sturmlicht-Chroniken (DE)/02 - Der Pfad der Winde",
        facts("Der Pfad der Winde", ["Brandon Sanderson"], [("Kosmeer", None)]),
        book(1, "Der Pfad der Winde", ("Brandon Sanderson",)),
    )

    checks = checked(winds)

    assert checks[1].status is CheckStatus.OK
    assert checks[1].codes == [LayoutCode.CATALOG_WITHOUT_SERIES]


def test_no_series_anywhere_is_still_reported() -> None:
    lonely = item(
        1,
        "Brandon Sanderson/Cosmere Standalones (DE)/Elantris",
        facts("Elantris", ["Brandon Sanderson"]),
        book(1, "Elantris", ("Brandon Sanderson",)),
    )

    checks = checked(lonely)

    assert checks[1].expected_path == "Brandon Sanderson/Elantris"
    assert checks[1].codes == [LayoutCode.NOT_IN_SERIES]
    assert checks[1].sure is False


def test_a_folder_that_names_another_book_is_never_moved_surely() -> None:
    """Audiobookshelf matched the folder to another book and wrote that into metadata.json;
    the link by its ASIN followed. Catalog, metadata.json and Audiobookshelf agree, and all
    three are wrong: only the folder still says what it holds."""
    stars = item(
        1,
        "Mara Fielding/The Harbor of Glass",
        facts("Keeper of Salt & Stone", ["Jon Miller"], language="en"),
        book(1, "Keeper of Salt & Stone", ("Jon Miller",), language=Language.EN),
    )

    entry = shelf_entry(stars)
    checks = checked(stars)

    assert entry.identity is not None and entry.identity.sure is True
    assert checks[1].expected_path == "Jon Miller/Keeper of Salt & Stone"
    assert LayoutCode.FOLDER_OTHER_BOOK in checks[1].codes
    finding = next(f for f in checks[1].findings if f.code is LayoutCode.FOLDER_OTHER_BOOK)
    assert finding.detail == "The Harbor of Glass"
    assert checks[1].sure is False


def test_metadata_json_of_another_book_is_doubted_without_a_link_too() -> None:
    """metadata.json holds a Spanish edition of another volume; the folder is German."""
    mission = item(
        1,
        "Mara Fielding/Wald Ranger - Graufells Mission",
        facts("En tierra lejana [Scouts - Beyond the Old]", ["Mara Fielding"], language=None),
    )

    checks = checked(mission)

    assert LayoutCode.FOLDER_OTHER_BOOK in checks[1].codes
    assert checks[1].sure is False


def test_a_link_by_hand_counts_more_than_the_name_of_the_folder() -> None:
    stars = item(
        1,
        "Mara Fielding/The Harbor of Glass",
        facts("Keeper of Salt & Stone", ["Jon Miller"], language="en"),
        book(1, "Keeper of Salt & Stone", ("Jon Miller",), language=Language.EN),
        linked_by_hand=True,
    )

    checks = checked(stars)

    assert LayoutCode.FOLDER_OTHER_BOOK not in checks[1].codes
    assert checks[1].sure is True


def test_a_folder_named_by_its_volume_names_no_other_book() -> None:
    """ "Band 3", another spelling or a part of the title are the same book."""
    king = item(
        1,
        "J. R. R. Tolkien/Der Herr der Ringe (DE)/Band 3",
        facts("Die Rückkehr des Königs", ["J. R. R. Tolkien"], [("Der Herr der Ringe", "3")]),
        book(1, "Die Rückkehr des Königs", ("J. R. R. Tolkien",), [("Der Herr der Ringe", "3")]),
    )
    stone = item(
        2,
        "J.K. Rowling/Harry Potter (DE)/01 - Der Stein der Weisen",
        facts("Harry Potter und der Stein der Weisen", ["J.K. Rowling"], [("Harry Potter", "1")]),
        book(
            2,
            "Harry Potter und der Stein der Weisen",
            ("J.K. Rowling",),
            [("Harry Potter", "1")],
        ),
    )

    checks = checked(king, stone)

    assert checks[1].expected_path == (
        "J. R. R. Tolkien/Der Herr der Ringe (DE)/03 - Die Rückkehr des Königs"
    )
    assert checks[1].codes == [LayoutCode.BOOK_FOLDER]
    assert checks[1].sure is True
    assert checks[2].status is CheckStatus.OK


def songbirds(**extra: Any) -> LibraryItem:
    """A folder a download left: the file extension "MP3" cut to ".MP" in the series folder,
    and the file's name as book folder. Audiobookshelf reads a series and a volume from it."""
    name = "The Lanterns of Tide and Ash A Harbor Cycle Novel.MP"
    return item(
        1,
        f"Nora K. Vale/{name}/03 - Nora K. Vale",
        facts(
            "The Lanterns of Tide and Ash",
            ["Nora K. Vale"],
            [(name, "3")],
            language="en",
        ),
        book(
            1,
            "The Lanterns of Tide and Ash",
            ("Nora K. Vale",),
            [("Harbor Cycle", None)],
            Language.EN,
        ),
        **extra,
    )


def test_a_folder_name_that_ends_in_a_file_extension_is_no_series() -> None:
    """Not "…Novel.MP · Band 3": the catalog's series (without a number) stays what it is and
    the model decides, like for every book without a volume number."""
    lone = songbirds()
    set_ai_series(lone, "Harbor Cycle", None)

    entry = shelf_entry(lone)
    checks = checked(lone)

    assert entry.identity is not None
    assert (entry.identity.series, entry.identity.position) == ("Harbor Cycle", None)
    assert checks[1].expected_path == (
        "Nora K. Vale/Harbor Cycle (EN)/The Lanterns of Tide and Ash"
    )
    assert LayoutCode.AI_SERIES in checks[1].codes
    assert LayoutCode.CATALOG_SERIES_DIFFERS not in checks[1].codes
    assert LayoutCode.SOURCES_DISAGREE not in checks[1].codes
    assert checks[1].sure is False


def test_without_the_model_the_series_of_the_catalog_stands() -> None:
    """The name of the file pulls the book neither into a series nor under a volume number."""
    entry = shelf_entry(songbirds())

    assert entry.identity is not None
    assert (entry.identity.series, entry.identity.position) == ("Harbor Cycle", None)


def test_the_folder_next_to_its_twin_is_a_duplicate_not_a_series() -> None:
    """The same book already lies where the templates put it: the folder named like a file
    wants the same place, so nothing moves there, and the duplicate is reported."""
    lone = songbirds()
    set_ai_series(lone, "Harbor Cycle", None)
    twin = item(
        2,
        "Nora K. Vale/Harbor Cycle (EN)/The Lanterns of Tide and Ash",
        facts(
            "The Lanterns of Tide and Ash",
            ["Nora K. Vale"],
            [("Harbor Cycle", None)],
            language="en",
        ),
        lone.book,
    )
    set_ai_series(twin, "Harbor Cycle", None)

    checks = checked(lone, twin)

    assert checks[1].expected_path == twin.path
    assert LayoutCode.TARGET_TAKEN in checks[1].codes
    assert LayoutCode.DUPLICATE in checks[1].codes
    assert checks[1].sure is False
