"""Where a book belongs by the name templates, and why it is not there (UP-24, AP-240/241)."""

from audioarr.core.library.layout import (
    CheckStatus,
    Identity,
    IdentitySource,
    LayoutCheck,
    LayoutCode,
    LayoutFinding,
    ShelfEntry,
    check_layout,
)
from audioarr.core.settings.schema import LibrarySettings
from audioarr.core.types import Language

SETTINGS = LibrarySettings(root="/data/books")


def rad(position: str, title: str, *, sure: bool = True) -> Identity:
    return Identity(
        source=IdentitySource.CATALOG,
        title=title,
        authors=("Robert Jordan",),
        series="Das Rad der Zeit",
        position=position,
        language=Language.DE,
        sure=sure,
    )


def alone(title: str = "Ein Einzelband", author: str = "Anna Autorin") -> Identity:
    return Identity(
        source=IdentitySource.CATALOG,
        title=title,
        authors=(author,),
        language=Language.DE,
        sure=True,
    )


def check(
    *entries: tuple[str, Identity | None], book_ids: list[int | None] | None = None
) -> dict[int, LayoutCheck]:
    shelf = [
        ShelfEntry(
            item_id=index,
            rel_path=path,
            identity=identity,
            book_id=(book_ids[index] if book_ids else None),
        )
        for index, (path, identity) in enumerate(entries)
    ]
    return check_layout(shelf, SETTINGS)


def test_books_sorted_by_the_templates_are_fine() -> None:
    checks = check(
        (
            "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten",
            rad("1", "Drohende Schatten"),
        ),
        ("Anna Autorin/Ein Einzelband", alone()),
    )

    assert [c.status for c in checks.values()] == [CheckStatus.OK, CheckStatus.OK]
    assert [c.findings for c in checks.values()] == [[], []]


def test_spelling_alone_does_not_make_a_book_misplaced() -> None:
    checks = check(
        (
            "Jordan, Robert/Das Rad der Zeit (de)/01 - drohende schatten",
            rad("1", "Drohende Schatten"),
        ),
    )

    assert checks[0].status is CheckStatus.OK
    assert checks[0].expected_path == checks[0].rel_path


def test_a_series_folder_without_language_suffix_is_reported() -> None:
    checks = check(
        ("Robert Jordan/Das Rad der Zeit/01 - Drohende Schatten", rad("1", "Drohende Schatten"))
    )

    [result] = checks.values()
    assert result.status is CheckStatus.MISPLACED
    assert result.sure is True
    assert result.expected_path == "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten"
    assert result.findings == [LayoutFinding(LayoutCode.LANGUAGE_SUFFIX, "Das Rad der Zeit")]


def test_a_volume_without_series_folder_goes_into_one() -> None:
    checks = check(("Robert Jordan/Drohende Schatten", rad("1", "Drohende Schatten")))

    assert checks[0].expected_path == "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten"
    assert checks[0].codes == [LayoutCode.MISSING_SERIES_FOLDER]


def test_an_existing_series_folder_is_used_and_numbers_follow_its_style() -> None:
    checks = check(
        (
            "Robert Jordan/Das Rad der Zeit (DE)/1 - Drohende Schatten",
            rad("1", "Drohende Schatten"),
        ),
        ("Robert Jordan/Das Rad der Zeit (DE)/2 - Die Jagd beginnt", rad("2", "Die Jagd beginnt")),
        ("Robert Jordan/Band 3 - Die Hoffnung des Drachen", rad("3", "Die Hoffnung des Drachen")),
    )

    assert checks[0].status is checks[1].status is CheckStatus.OK
    assert (
        checks[2].expected_path
        == "Robert Jordan/Das Rad der Zeit (DE)/3 - Die Hoffnung des Drachen"
    )


def test_a_book_without_author_folder_is_reported() -> None:
    checks = check(("Ein Einzelband", alone()))

    assert checks[0].expected_path == "Anna Autorin/Ein Einzelband"
    assert checks[0].codes == [LayoutCode.NO_AUTHOR_FOLDER]


def test_a_book_in_the_folder_of_another_author_is_reported() -> None:
    checks = check(("Brandon Sanderson/Ein Einzelband", alone()))

    assert checks[0].expected_path == "Anna Autorin/Ein Einzelband"
    assert checks[0].codes == [LayoutCode.AUTHOR_FOLDER]
    assert checks[0].findings[0].detail == "Brandon Sanderson"


def test_an_existing_author_folder_with_another_spelling_is_used() -> None:
    checks = check(
        ("Autorin, Anna/Ein anderes Buch", alone("Ein anderes Buch")),
        ("Ein Einzelband", alone()),
    )

    assert checks[0].status is CheckStatus.OK
    assert checks[1].expected_path == "Autorin, Anna/Ein Einzelband"


def test_of_two_author_folders_the_one_with_the_series_is_used() -> None:
    checks = check(
        (
            "Jordan, Robert/Das Rad der Zeit (DE)/01 - Drohende Schatten",
            rad("1", "Drohende Schatten"),
        ),
        ("Robert Jordan/Ein Einzelband", alone(author="Robert Jordan")),
        ("Robert Jordan/02 - Die Jagd beginnt", rad("2", "Die Jagd beginnt")),
    )

    assert checks[2].expected_path == "Jordan, Robert/Das Rad der Zeit (DE)/02 - Die Jagd beginnt"


def test_a_different_volume_number_in_the_folder_is_reported() -> None:
    checks = check(
        (
            "Robert Jordan/Das Rad der Zeit (DE)/03 - Drohende Schatten",
            rad("4", "Drohende Schatten"),
        )
    )

    assert checks[0].expected_path == "Robert Jordan/Das Rad der Zeit (DE)/04 - Drohende Schatten"
    assert checks[0].codes == [LayoutCode.BOOK_FOLDER, LayoutCode.POSITION_DIFFERS]
    assert checks[0].findings[1].detail == "3 → 4"


def test_a_standalone_book_in_a_series_folder_is_reported() -> None:
    checks = check(("Anna Autorin/Irgendeine Reihe/Ein Einzelband", alone()))

    assert checks[0].expected_path == "Anna Autorin/Ein Einzelband"
    assert checks[0].codes[0] is LayoutCode.NOT_IN_SERIES
    # A source without series may only lack it: never a sure move out of the folder.
    assert checks[0].status is CheckStatus.MISPLACED
    assert checks[0].sure is False


def test_a_numbered_volume_keeps_its_series_folder() -> None:
    """Audible lists "Kreuzweg der Raben" without The Witcher: the folder knows better."""
    witcher = alone("Kreuzweg der Raben", "Andrzej Sapkowski")
    checks = check(("Andrzej Sapkowski/The Witcher (DE)/00 - Kreuzweg der Raben", witcher))

    assert checks[0].status is CheckStatus.OK
    assert checks[0].expected_path == checks[0].rel_path
    assert checks[0].findings == [
        LayoutFinding(LayoutCode.CATALOG_WITHOUT_SERIES, "The Witcher (DE)")
    ]


def sturmlicht(title: str) -> Identity:
    return alone(title, "Brandon Sanderson")


def test_numbered_volumes_without_series_in_the_catalog_stay_in_their_series() -> None:
    """Sturmlicht-Chroniken 02, 03 and 03.5: the catalog names no series for them."""
    folder = "Brandon Sanderson/Die Sturmlicht-Chroniken"
    checks = check(
        (
            f"{folder}/01 - Der Weg der Könige",
            Identity(
                source=IdentitySource.CATALOG,
                title="Der Weg der Könige",
                authors=("Brandon Sanderson",),
                series="Die Sturmlicht-Chroniken",
                position="1",
                language=Language.DE,
                sure=True,
            ),
        ),
        (f"{folder}/02 - Der Pfad der Winde", sturmlicht("Der Pfad der Winde")),
        (f"{folder}/03 - Die Worte des Lichts", sturmlicht("Die Worte des Lichts")),
        (f"{folder}/03.5 - Der Splitter der Dämmerung", sturmlicht("Der Splitter der Dämmerung")),
    )

    # Only the language suffix is missing, as for the volume the catalog knows.
    target = "Brandon Sanderson/Die Sturmlicht-Chroniken (DE)"
    assert [c.expected_path for c in checks.values()] == [
        f"{target}/01 - Der Weg der Könige",
        f"{target}/02 - Der Pfad der Winde",
        f"{target}/03 - Die Worte des Lichts",
        f"{target}/03.5 - Der Splitter der Dämmerung",
    ]
    for index in (1, 2, 3):
        assert checks[index].status is CheckStatus.MISPLACED
        assert checks[index].sure is False
        assert LayoutCode.NOT_IN_SERIES not in checks[index].codes
        assert checks[index].codes == [
            LayoutCode.LANGUAGE_SUFFIX,
            LayoutCode.CATALOG_WITHOUT_SERIES,
        ]
    assert checks[0].sure is True


def test_numbered_volumes_without_series_are_fine_where_the_template_puts_them() -> None:
    settings = LibrarySettings(
        root="/data/books", series_folder_template="{author}/{series}/{position} - {title}"
    )
    entries = [
        ShelfEntry(
            item_id=0,
            rel_path="Brandon Sanderson/Die Sturmlicht-Chroniken/03.5 - Der Splitter der Dämmerung",
            identity=sturmlicht("Der Splitter der Dämmerung"),
        )
    ]

    result = check_layout(entries, settings)[0]

    assert result.status is CheckStatus.OK
    assert result.codes == [LayoutCode.CATALOG_WITHOUT_SERIES]


def test_a_book_too_deep_is_reported() -> None:
    checks = check(("Anna Autorin/Sammlung/Teil A/Ein Einzelband", alone()))

    assert checks[0].expected_path == "Anna Autorin/Ein Einzelband"
    assert checks[0].codes[0] is LayoutCode.TOO_DEEP


def test_a_book_known_only_from_folder_names_is_unidentified() -> None:
    checks = check(("Irgendwas", None), ("Niemand/Ein unbekanntes Buch", None))

    assert [c.status for c in checks.values()] == [CheckStatus.UNIDENTIFIED] * 2
    assert checks[0].codes == [LayoutCode.UNIDENTIFIED, LayoutCode.NO_AUTHOR_FOLDER]
    assert checks[1].expected_path is None


def test_missing_values_leave_the_book_for_a_person() -> None:
    no_language = Identity(
        source=IdentitySource.METADATA,
        title="Ein Buch",
        authors=("Anna Autorin",),
        series="Reihe",
        position="1",
    )

    checks = check(("Anna Autorin/Reihe/1 - Ein Buch", no_language))

    assert checks[0].status is CheckStatus.REVIEW
    assert checks[0].codes == [LayoutCode.LANGUAGE_UNKNOWN]
    assert checks[0].expected_path is None


def test_a_volume_without_number_goes_into_its_series_folder_unnumbered() -> None:
    """A series is a series without numbers too ("Secret Projects"): author, series, book."""
    secret = Identity(
        source=IdentitySource.CATALOG,
        title="Weit über der smaragdgrünen See",
        authors=("Brandon Sanderson",),
        series="Secret Projects",
        language=Language.DE,
        sure=True,
    )

    checks = check(
        ("Brandon Sanderson/Cosmere Standalones (DE)/Weit über der smaragdgrünen See", secret),
        ("Robert Jordan/X", rad("", "Drohende Schatten")),
    )

    assert checks[0].status is CheckStatus.MISPLACED
    assert checks[0].expected_path == (
        "Brandon Sanderson/Secret Projects (DE)/Weit über der smaragdgrünen See"
    )
    assert checks[0].codes == [LayoutCode.SERIES_FOLDER, LayoutCode.POSITION_MISSING]
    assert checks[0].findings[-1].detail == "Secret Projects"
    # The number may only be missing in the sources: a person looks first.
    assert checks[0].sure is False
    assert checks[1].expected_path == "Robert Jordan/Das Rad der Zeit (DE)/Drohende Schatten"
    assert checks[1].codes == [
        LayoutCode.MISSING_SERIES_FOLDER,
        LayoutCode.POSITION_MISSING,
    ]
    assert checks[1].sure is False


def test_a_volume_without_number_stays_in_its_series_folder() -> None:
    secret = Identity(
        source=IdentitySource.CATALOG,
        title="Weit über der smaragdgrünen See",
        authors=("Brandon Sanderson",),
        series="Secret Projects",
        language=Language.DE,
        sure=True,
    )

    checks = check(
        ("Brandon Sanderson/Secret Projects (DE)/Weit über der smaragdgrünen See", secret),
    )

    assert checks[0].status is CheckStatus.OK
    assert checks[0].findings == []


def test_two_books_expected_at_the_same_place_are_not_moved() -> None:
    checks = check(
        ("Ein Einzelband", alone()),
        ("Kopie/Ein Einzelband", alone()),
    )

    assert [c.status for c in checks.values()] == [CheckStatus.REVIEW] * 2
    assert checks[0].codes == [LayoutCode.TARGET_TAKEN, LayoutCode.NO_AUTHOR_FOLDER]
    assert checks[0].findings[0].detail == "Kopie/Ein Einzelband"


def test_a_book_is_not_expected_where_another_one_stays() -> None:
    checks = check(
        ("Anna Autorin/Ein Einzelband", alone()),
        ("Ein Einzelband", alone()),
        book_ids=[1, 2],
    )

    assert checks[0].status is CheckStatus.OK
    assert checks[1].status is CheckStatus.REVIEW
    assert checks[1].codes[0] is LayoutCode.TARGET_TAKEN


def test_the_same_book_in_two_folders_is_a_duplicate() -> None:
    checks = check(
        ("Anna Autorin/Ein Einzelband", alone()),
        ("Anna Autorin/Ein Einzelband (Kopie)", alone()),
        book_ids=[7, 7],
    )

    assert checks[0].status is CheckStatus.REVIEW
    assert checks[0].findings == [
        LayoutFinding(LayoutCode.DUPLICATE, "Anna Autorin/Ein Einzelband (Kopie)")
    ]
    # The copy keeps its name, an addition in brackets is the person's: no move either.
    assert checks[1].status is CheckStatus.REVIEW
    assert checks[1].expected_path == checks[1].rel_path


def test_doubts_make_a_move_uncertain() -> None:
    entry = ShelfEntry(
        item_id=1,
        rel_path="Robert Jordan/Drohende Schatten",
        identity=rad("1", "Drohende Schatten"),
        notes=(LayoutFinding(LayoutCode.SOURCES_DISAGREE, "Band: Katalog „1“, metadata.json „2“"),),
    )

    [result] = check_layout([entry], SETTINGS).values()

    assert result.status is CheckStatus.MISPLACED
    assert result.sure is False
    assert result.codes == [LayoutCode.MISSING_SERIES_FOLDER, LayoutCode.SOURCES_DISAGREE]


def test_an_identity_from_metadata_is_not_sure() -> None:
    identity = Identity(
        source=IdentitySource.METADATA,
        title="Ein Einzelband",
        authors=("Anna Autorin",),
        language=Language.DE,
    )
    [result] = check(("Ein Einzelband", identity)).values()

    assert result.status is CheckStatus.MISPLACED
    assert result.sure is False


def test_other_templates_are_followed() -> None:
    settings = LibrarySettings(
        root="/data/books",
        series_folder_template="{author}/{series}/{position}. {title}",
        standalone_folder_template="{author}/{title} ({year})",
    )
    entries = [
        ShelfEntry(
            item_id=1,
            rel_path="Robert Jordan/Das Rad der Zeit (DE)/1. Drohende Schatten",
            identity=rad("1", "Drohende Schatten"),
        ),
        ShelfEntry(
            item_id=2,
            rel_path="Anna Autorin/Ein Einzelband",
            identity=Identity(
                source=IdentitySource.CATALOG,
                title="Ein Einzelband",
                authors=("Anna Autorin",),
                year="2020",
            ),
        ),
    ]

    checks = check_layout(entries, settings)

    # Without {language} in the template, a series folder with the right suffix fits.
    assert checks[1].status is CheckStatus.OK
    assert checks[2].expected_path == "Anna Autorin/Ein Einzelband (2020)"


# --- names a person chose, and series kept together ----------------------------------------


def english(title: str, position: str, series: str = "Harry Potter") -> Identity:
    return Identity(
        source=IdentitySource.CATALOG,
        title=title,
        authors=("J.K. Rowling",),
        series=series,
        position=position,
        language=Language.EN,
        sure=True,
    )


def drei(position: str | None, title: str, author: str) -> Identity:
    return Identity(
        source=IdentitySource.METADATA,
        title=title,
        authors=(author,),
        series="Die drei Fragezeichen",
        position=position,
        language=Language.DE,
    )


def test_the_own_book_folder_stays_with_its_narrator() -> None:
    stone = "Harry Potter and the Philosopher's Stone, Book 1"
    checks = check(
        (
            "J.K. Rowling/Harry Potter (EN)/01 - Harry Potter and the Philosopher's Stone "
            "{Stephen Fry}",
            english(stone, "1"),
        ),
        (
            "J.K. Rowling/Harry Potter (EN)/01 - Harry Potter and the Sorcerer's Stone {Jim Dale}",
            (english("Harry Potter and the Sorcerer's Stone", "1")),
        ),
        (
            "J.K. Rowling/Harry Potter (EN)/02 - Harry Potter and the Chamber of Secrets",
            english("Harry Potter and the Chamber of Secrets (Book 2)", "2"),
        ),
    )

    assert [c.status for c in checks.values()] == [CheckStatus.OK] * 3
    assert [c.findings for c in checks.values()] == [[], [], []]


def test_a_move_keeps_the_names_of_the_person() -> None:
    checks = check(
        ("Robert Jordan/Das Rad der Zeit/28 - Die weisse Burg", rad("28", "Die weiße Burg")),
        (
            "Terry Pratchett/Discworld Witches/01 - Equal Rites",
            Identity(
                source=IdentitySource.CATALOG,
                title="Equal Rites",
                authors=("Terry Pratchett",),
                series="Discworld - Witches",
                position="1",
                language=Language.EN,
                sure=True,
            ),
        ),
        (
            "Sarah J. Maas/Throne of Glass (German Edition)/01 - Die Erwählte",
            Identity(
                source=IdentitySource.CATALOG,
                title="Die Erwählte (German Edition)",
                authors=("Sarah J. Maas",),
                series="Throne of Glass (German Edition)",
                position="1",
                language=Language.DE,
                sure=True,
            ),
        ),
    )

    assert checks[0].expected_path == "Robert Jordan/Das Rad der Zeit (DE)/28 - Die weisse Burg"
    assert checks[0].codes == [LayoutCode.LANGUAGE_SUFFIX]
    assert checks[0].sure is True
    assert checks[1].expected_path == "Terry Pratchett/Discworld Witches (EN)/01 - Equal Rites"
    # Audible's "(German Edition)" does not belong in a folder name.
    assert checks[2].expected_path == "Sarah J. Maas/Throne of Glass (DE)/01 - Die Erwählte"


def test_only_the_form_of_the_number_is_adapted() -> None:
    checks = check(
        (
            "Robert Jordan/Das Rad der Zeit (DE)/1 - Drohende Schatten",
            rad("1", "Drohende Schatten"),
        ),
        (
            "Robert Jordan/Das Rad der Zeit (DE)/02 - Das Auge der Welt",
            rad("2", "Das Auge der Welt"),
        ),
    )

    assert checks[0].expected_path == "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten"
    assert checks[1].status is CheckStatus.OK


def test_a_series_stays_with_the_author_folder_that_holds_it() -> None:
    """ "Die drei ???" has another author per episode; the series stays in one place."""
    checks = check(
        (
            "Robert Arthur/Die drei Fragezeichen (DE)/01 - und der Super-Papagei",
            drei("1", "Die drei ??? und der Super-Papagei", "Robert Arthur"),
        ),
        (
            "Robert Arthur/Die drei Fragezeichen (DE)/120 - Der schwarze Skorpion",
            drei("120", "Der schwarze Skorpion", "André Minninger"),
        ),
        (
            "Robert Arthur/Die drei Fragezeichen (DE)/Die Originalmusik - Teil 01",
            drei(None, "Die Originalmusik - Teil 01", "Robert Arthur"),
        ),
        (
            "André Minninger/Die drei ???/230 - Das Haus der Rätsel",
            drei("230", "Das Haus der Rätsel", "André Minninger"),
        ),
    )

    assert [checks[i].status for i in range(3)] == [CheckStatus.OK] * 3
    moved = checks[3]
    assert moved.expected_path == (
        "Robert Arthur/Die drei Fragezeichen (DE)/230 - Das Haus der Rätsel"
    )
    # Into the folder of another author: a person looks first.
    assert moved.sure is False


def test_other_authors_only_count_when_the_author_folder_changes() -> None:
    doubt = "Autor: Katalog „H.G. Francis“, metadata.json „Robert Arthur“"
    entries = [
        ShelfEntry(
            item_id=1,
            rel_path="Robert Arthur/Die drei Fragezeichen (DE)/01 - und der Super-Papagei",
            identity=drei("1", "und der Super-Papagei", "H.G. Francis"),
            author_doubt=doubt,
        ),
        ShelfEntry(
            item_id=2,
            rel_path="Robert Arthur/Ein Einzelband",
            identity=alone(),
            author_doubt="Autor: Katalog „Anna Autorin“, metadata.json „Robert Arthur“",
        ),
    ]

    checks = check_layout(entries, SETTINGS)

    assert checks[1].status is CheckStatus.OK
    assert checks[2].status is CheckStatus.MISPLACED
    assert checks[2].sure is False
    assert LayoutCode.SOURCES_DISAGREE in checks[2].codes


def harvest() -> Identity:
    return Identity(
        source=IdentitySource.CATALOG,
        title="Morning on the Harvest",
        authors=("Nora K. Vale",),
        series="Harbor Cycle",
        language=Language.EN,
        sure=True,
    )


def test_an_asin_in_the_own_book_folder_is_dropped() -> None:
    """Audible's number was in the name the book came with; it does not belong in the target
    ("Morning on the Harvest [B0EXAMPLE1]" next to the other Harbor Cycle books)."""
    checks = check(("Nora K. Vale/Morning on the Harvest [B0EXAMPLE1]", harvest()))

    assert checks[0].expected_path == "Nora K. Vale/Harbor Cycle (EN)/Morning on the Harvest"


def test_an_asin_goes_with_the_rest_of_an_own_name_kept() -> None:
    """The number and a subtitle in the own name stay; the narrator too, the ASIN does not."""
    checks = check(
        (
            "Robert Jordan/Das Rad der Zeit (DE)/1 - Drohende Schatten [B0EXAMPLE1] {Rufus Beck}",
            rad("1", "Drohende Schatten"),
        ),
        (
            "Robert Jordan/Das Rad der Zeit (DE)/02 - Das Auge der Welt",
            rad("2", "Das Auge der Welt"),
        ),
    )

    assert checks[0].expected_path == (
        "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten {Rufus Beck}"
    )
    assert checks[0].codes == [LayoutCode.BOOK_FOLDER]


def test_a_book_with_nothing_but_the_asin_differing_is_proposed_for_renaming() -> None:
    checks = check(
        (
            "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten [B0EXAMPLE1]",
            rad("1", "Drohende Schatten"),
        ),
    )

    assert checks[0].status is CheckStatus.MISPLACED
    assert checks[0].expected_path == "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten"
    assert checks[0].sure is True


def test_a_template_with_the_asin_keeps_it() -> None:
    settings = LibrarySettings(
        root="/data/books", series_folder_template="{author}/{series} ({language})/{title} [{asin}]"
    )
    identity = Identity(
        source=IdentitySource.CATALOG,
        title="Drohende Schatten",
        authors=("Robert Jordan",),
        series="Das Rad der Zeit",
        position="1",
        language=Language.DE,
        asin="B0EXAMPLE1",
        sure=True,
    )

    checks = check_layout(
        [
            ShelfEntry(
                0, "Robert Jordan/Das Rad der Zeit (DE)/Drohende Schatten [B0EXAMPLE1]", identity
            )
        ],
        settings,
    )

    assert checks[0].status is CheckStatus.OK
