from dataclasses import replace
from typing import Any

import pytest

from audioarr.core.releases import parse_release_name
from audioarr.core.releases.scoring import (
    ReleaseScore,
    ScoringRules,
    WantedBook,
    same_person,
    score_release,
)
from audioarr.core.types import EditionKind, Language
from audioarr.db.models.enums import AudioFormat, Mp3Policy, WishVersion
from audioarr.integrations.indexers.base import DownloadProtocol, ReleaseCandidate

JAGD = WantedBook(
    title="Die Jagd beginnt",
    authors=("Robert Jordan",),
    language=Language.DE,
    series="Das Rad der Zeit",
    position="2",
    asins=frozenset({"B0RAD00002"}),
    narrators=frozenset({"Helmut Krauss"}),
    runtime_minutes=900,
)
RULES = ScoringRules()


def _hit(title: str, **values: Any) -> ReleaseCandidate:
    attributes = values.pop("attributes", {})
    return ReleaseCandidate(
        indexer_id="1",
        indexer_name="MyAnonamouse",
        guid=title,
        title=title,
        size_bytes=values.pop("size_bytes", 500_000_000),
        seeders=values.pop("seeders", 12),
        attributes=attributes,
        **values,
    )


def _score(
    title: str, wanted: WantedBook = JAGD, rules: ScoringRules = RULES, **values: Any
) -> ReleaseScore:
    candidate = _hit(title, **values)
    return score_release(candidate, parse_release_name(title), wanted, rules)


MAM_JAGD = {
    "source": "myanonamouse",
    "book_title": "Die Jagd beginnt",
    "authors": ["Robert Jordan"],
    "language": "de",
    "language_code": "GER",
    "filetypes": ["m4b"],
}


def test_mam_hit_for_the_book_is_a_sure_match() -> None:
    result = _score(
        "Die Jagd beginnt by Robert Jordan [GER / M4B]", attributes=MAM_JAGD, freeleech=True
    )

    assert result.rejections == []
    assert result.sure
    assert result.audio_format is AudioFormat.M4B
    assert result.language is Language.DE
    reasons = [part.reason for part in result.parts]
    assert "Format m4b" in reasons
    assert "Freeleech" in reasons


def test_folder_name_with_series_and_asin() -> None:
    result = _score(
        "Robert Jordan - Das Rad der Zeit 02 - Die Jagd beginnt (Ungekürzt) [B0RAD00002]"
    )

    assert result.accepted
    assert result.confidence == 1.0
    assert result.abridged is False
    assert any(part.reason == "ASIN stimmt mit der Ausgabe überein" for part in result.parts)


@pytest.mark.parametrize(
    ("title", "attributes", "reason"),
    [
        ("Robert Jordan - Das Rad der Zeit 03 - Die Jagd beginnt", {}, "Anderer Band (3 statt 2)"),
        ("Der Drache wiedergeboren by Robert Jordan [GER / MP3]", {}, "Titel passt nicht"),
        ("Die Jagd beginnt by Anna Andere [GER / M4B]", {}, "Anderer Autor"),
        ("The Great Hunt by Robert Jordan [ENG / M4B]", {"language": "en"}, "Titel passt nicht"),
        (
            "Die Jagd beginnt by Robert Jordan [FRE / M4B]",
            {"language_code": "FRE"},
            "Andere Sprache (FRE)",
        ),
        (
            "Robert Jordan - Das Rad der Zeit Bände 1-3 (Drohende Schatten, Die Jagd beginnt)",
            {},
            "Sammel-Release mit mehreren Bänden",
        ),
        ("Die.Jagd.beginnt.S01E02.1080p.WEB.x264", {}, "Kein Hörbuch (video)"),
    ],
)
def test_other_books_are_rejected(title: str, attributes: dict[str, Any], reason: str) -> None:
    result = _score(title, attributes=attributes)

    assert reason in result.rejections
    assert result.confidence == 0.0


def test_abridged_depends_on_the_profile() -> None:
    title = "Robert Jordan - Die Jagd beginnt (gekürzt) [GER / M4B]"

    strict = _score(title)
    lenient = _score(title, rules=ScoringRules(allow_abridged=True))

    assert "Gekürzte Fassung, das Profil verlangt ungekürzt" in strict.rejections
    assert lenient.accepted
    assert any(part.points == -20 for part in lenient.parts)


def test_formats_follow_the_profile_order() -> None:
    m4b = _score("Die Jagd beginnt by Robert Jordan [GER / M4B]", attributes=MAM_JAGD)
    mp3 = _score(
        "Die Jagd beginnt by Robert Jordan [GER / MP3]",
        attributes={**MAM_JAGD, "filetypes": ["mp3"]},
    )
    flac_rules = ScoringRules(formats=(AudioFormat.M4B,))
    flac = _score(
        "Die Jagd beginnt by Robert Jordan [GER / FLAC]",
        attributes={**MAM_JAGD, "filetypes": ["flac"]},
        rules=flac_rules,
    )
    no_mp3 = _score(
        "Die Jagd beginnt by Robert Jordan [GER / MP3]",
        attributes={**MAM_JAGD, "filetypes": ["mp3"]},
        rules=ScoringRules(formats=(AudioFormat.M4B,), mp3_policy=Mp3Policy.REJECT),
    )

    assert m4b.score > mp3.score
    assert "Format flac ist im Profil nicht erlaubt" in flac.rejections
    assert "MP3 ist im Profil ausgeschlossen" in no_mp3.rejections


def test_several_filetypes_take_the_best_allowed() -> None:
    result = _score(
        "Die Jagd beginnt by Robert Jordan",
        attributes={**MAM_JAGD, "filetypes": ["mp3", "m4b"]},
    )

    assert result.audio_format is AudioFormat.M4B


def test_size_must_fit_the_runtime() -> None:
    tiny = _score("Die Jagd beginnt by Robert Jordan", attributes=MAM_JAGD, size_bytes=20_000_000)
    huge = _score(
        "Die Jagd beginnt by Robert Jordan", attributes=MAM_JAGD, size_bytes=40_000_000_000
    )

    assert "Zu klein für die Laufzeit" in tiny.rejections
    assert "Zu groß für die Laufzeit" in huge.rejections


def test_seeders_and_freeleech_rules() -> None:
    dead = _score("Die Jagd beginnt by Robert Jordan", attributes=MAM_JAGD, seeders=0)
    paid = _score(
        "Die Jagd beginnt by Robert Jordan",
        attributes=MAM_JAGD,
        rules=ScoringRules(freeleech_only=True),
    )
    many = _score("Die Jagd beginnt by Robert Jordan", attributes=MAM_JAGD, seeders=200)
    few = _score("Die Jagd beginnt by Robert Jordan", attributes=MAM_JAGD, seeders=2)

    assert "Zu wenige Seeder (0)" in dead.rejections
    assert "Kein Freeleech" in paid.rejections
    assert many.score > few.score


def test_usenet_knows_no_seeders_and_no_freeleech() -> None:
    title = "Robert Jordan - Die Jagd beginnt [GER / M4B]"
    strict = ScoringRules(min_seeders=5, freeleech_only=True)

    usenet = _score(title, rules=strict, seeders=None, protocol=DownloadProtocol.USENET)
    torrent = _score(title, rules=strict, seeders=None)

    assert usenet.accepted, usenet.rejections
    assert "Kein Freeleech" in torrent.rejections
    assert not any("Seeder" in part.reason for part in usenet.parts)


def test_the_preferred_source_gets_bonus_points() -> None:
    title = "Robert Jordan - Die Jagd beginnt [GER / M4B]"
    prefer_usenet = ScoringRules(preferred_protocol=DownloadProtocol.USENET, prefer_freeleech=False)

    usenet = _score(title, rules=prefer_usenet, seeders=None, protocol=DownloadProtocol.USENET)
    torrent = _score(title, rules=prefer_usenet, seeders=None)
    neutral = _score(title, seeders=None, protocol=DownloadProtocol.USENET)

    assert usenet.score - neutral.score == 15
    assert "Bevorzugte Quelle: Usenet" in {part.reason for part in usenet.parts}
    assert usenet.score > torrent.score


def test_a_better_format_beats_the_preferred_source() -> None:
    prefer_usenet = ScoringRules(preferred_protocol=DownloadProtocol.USENET, prefer_freeleech=False)

    usenet_mp3 = _score(
        "Robert Jordan - Die Jagd beginnt [GER / MP3]",
        rules=prefer_usenet,
        seeders=None,
        protocol=DownloadProtocol.USENET,
    )
    torrent_m4b = _score(
        "Robert Jordan - Die Jagd beginnt [GER / M4B]", rules=prefer_usenet, seeders=None
    )

    assert torrent_m4b.score > usenet_mp3.score


def test_pinned_kind_rejects_the_other_kind() -> None:
    drama = WantedBook(
        title="Die Jagd beginnt",
        authors=("Robert Jordan",),
        language=Language.DE,
        kind=EditionKind.AUDIO_DRAMA,
    )

    reading = _score("Robert Jordan - Die Jagd beginnt (Lesung) [GER / M4B]", wanted=drama)
    play = _score("Robert Jordan - Die Jagd beginnt (Hörspiel) [GER / M4B]", wanted=drama)

    assert reading.kind is EditionKind.READING
    assert "Andere Art (Lesung oder Hörspiel) als die festgelegte Ausgabe" in reading.rejections
    assert play.accepted


def test_unknown_language_lowers_confidence() -> None:
    result = _score("Robert Jordan - Die Jagd beginnt")

    assert result.accepted
    assert not result.sure
    assert any(part.reason == "Sprache nicht angegeben" for part in result.parts)


def test_umlauts_match_their_spelled_out_form() -> None:
    wanted = WantedBook(
        title="Bretonische Verhältnisse", authors=("Jean-Luc Bannalec",), language=Language.DE
    )

    result = _score(
        "Bretonische Verhaeltnisse by Jean-Luc Bannalec [GER / MP3]",
        wanted=wanted,
        attributes={"language": "de", "filetypes": ["mp3"]},
    )

    assert result.sure


def test_a_wished_version_goes_before_the_profile() -> None:
    """Chosen with the request: the profile neither forbids nor allows the other version."""
    abridged = "Robert Jordan - Die Jagd beginnt (gekürzt) [GER / M4B]"
    unabridged = "Robert Jordan - Die Jagd beginnt (Ungekürzt) [GER / M4B]"
    unnamed = "Robert Jordan - Die Jagd beginnt [GER / M4B]"
    only_abridged = replace(JAGD, version=WishVersion.ABRIDGED, runtime_minutes=300)
    only_unabridged = replace(JAGD, version=WishVersion.UNABRIDGED)
    lenient = ScoringRules(allow_abridged=True)

    # The default profile forbids abridged releases; the wish asks for one.
    wished = _score(abridged, wanted=only_abridged)
    assert wished.accepted
    assert "Gekürzte Fassung, wie gewünscht" in [part.reason for part in wished.parts]
    assert _score(unabridged, wanted=only_abridged).rejections == [
        "Ungekürzte Fassung, gewünscht ist gekürzt"
    ]
    # Nearly every release without a word about it is unabridged.
    assert _score(unnamed, wanted=only_abridged).rejections == [
        "Nicht als gekürzt gekennzeichnet, gewünscht ist gekürzt"
    ]

    # The profile would take an abridged release; the wish asks for the whole book.
    assert _score(abridged, wanted=only_unabridged, rules=lenient).rejections == [
        "Gekürzte Fassung, gewünscht ist ungekürzt"
    ]
    assert _score(unabridged, wanted=only_unabridged, rules=lenient).accepted
    assert _score(unnamed, wanted=only_unabridged, rules=lenient).accepted


def test_abridged_is_fine_too_after_a_question() -> None:
    """ "Ja, gekürzt" on a question: both versions pass the default profile, unabridged wins,
    and an abridged hit is measured against the abridged runtime."""
    abridged = "Robert Jordan - Die Jagd beginnt (gekürzt) [GER / M4B]"
    unabridged = "Robert Jordan - Die Jagd beginnt (Ungekürzt) [GER / M4B]"
    either = replace(JAGD, version=WishVersion.ANY, abridged_runtime_minutes=300)

    short = _score(abridged, wanted=either)
    whole = _score(unabridged, wanted=either)

    assert short.accepted and whole.accepted
    assert "Gekürzte Fassung, auch recht" in [part.reason for part in short.parts]
    assert whole.score > short.score


def test_a_wished_narrator_rejects_hits_that_name_another() -> None:
    wanted = replace(JAGD, wished_narrator="Helmut Krauss")
    named = _score("Robert Jordan - Die Jagd beginnt - Sprecher: Helmut Krauss [GER / M4B]", wanted)
    other = _score(
        "Robert Jordan - Die Jagd beginnt - Sprecher: Detlef Bierstedt [GER / M4B]", wanted
    )
    silent = _score("Die Jagd beginnt by Robert Jordan [GER / M4B]", wanted, attributes=MAM_JAGD)
    in_name = _score("Robert Jordan - Die Jagd beginnt - Helmut Krauss [GER / M4B]", wanted)

    assert named.accepted
    assert "Gewünschter Sprecher: Helmut Krauss" in [part.reason for part in named.parts]
    assert other.rejections == ["Anderer Sprecher (Detlef Bierstedt), gewünscht ist Helmut Krauss"]
    # Most releases name no narrator: they stay, and stay sure.
    assert silent.sure
    plain = _score("Robert Jordan - Die Jagd beginnt [GER / M4B]", wanted)
    assert named.score == plain.score + 30
    assert "Gewünschter Sprecher im Namen: Helmut Krauss" in [p.reason for p in in_name.parts]


def test_without_a_wished_narrator_another_one_is_no_reason_to_reject() -> None:
    result = _score("Robert Jordan - Die Jagd beginnt - Sprecher: Detlef Bierstedt [GER / M4B]")

    assert result.accepted


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("Simon Jäger", "Simon Jäger", True),
        ("Simon Jäger", "Jäger, Simon", True),
        ("Simon Jäger", "simon jaeger", True),
        ("Simon Jäger", "S. Jäger", True),
        ("Simon Jäger", "Jäger", True),
        ("Simon Jäger", "Andreas Jäger", False),
        ("Simon Jäger", "Simon Kaminski", False),
        ("Simon Jäger", "", False),
    ],
)
def test_same_person(one: str, other: str, same: bool) -> None:
    assert same_person(one, other) is same


def _wanted(title: str, series: str | None = None, position: str | None = None) -> WantedBook:
    return WantedBook(
        title=title,
        authors=("Nora Feld",),
        language=Language.DE,
        series=series,
        position=position,
    )


@pytest.mark.parametrize(
    ("wanted", "name"),
    [
        (_wanted("Der Leuchtturm", "Der Leuchtturm", "1"), "Die Rache der Leuchtturm"),
        (_wanted("Der Leuchtturm", "Der Leuchtturm", "1"), "Der Leuchtturm Trilogie"),
        (_wanted("Nordlicht"), "Nordlicht Erwachen"),
        (_wanted("Nordlicht"), "Nordlicht 2.0"),
        (_wanted("Leise sterben"), "Das Kind in mir will leise sterben"),
        (_wanted("Aschenfeuer", "Aschenfeuer", "1"), "Aschenfeuer - Der Auftrag des Ältesten"),
    ],
)
def test_a_title_with_further_words_is_never_sure(wanted: WantedBook, name: str) -> None:
    result = _score(f"{name} by Nora Feld [GER / M4B]", wanted)

    assert result.accepted
    assert not result.sure
    assert result.confidence == 0.7
    assert any(part.reason.startswith("Weitere Wörter im Titel:") for part in result.parts)


@pytest.mark.parametrize(
    "name",
    [
        "Nora_Feld-Der_Leuchtturm-ABOOK-DE-2019-GRP",
        "Nora Feld - Der Leuchtturm - Komplett [GER / M4B]",
        "Nora Feld - Der Leuchtturm (2019) 128kbps CBR [GER]",
        "Nora Feld - Der Leuchtturm 6CD Stereo 44.1kHz [GER]",
        "Nora Feld - Der Leuchtturm - Chaptered - Sprecher [GER]",
    ],
)
def test_what_a_release_says_about_its_files_is_no_further_word(name: str) -> None:
    result = _score(name, _wanted("Der Leuchtturm"))

    assert result.sure, [part.reason for part in result.parts]


@pytest.mark.parametrize(
    "name",
    [
        "Nora Feld - Die Küstenchronik 01 - Der Leuchtturm [GER]",
        "Die Küstenchronik - Der Leuchtturm - Roman - Hörbuch - 2021 by Nora Feld [GER]",
        "Nora Feld - Der Leuchtturm. Psychothriller - gesprochen von Jan Holm [GER]",
        "Der Leuchtturm: Eine Winternacht by Nora Feld [GER / M4B]",
    ],
)
def test_series_tags_and_subtitle_do_not_count_as_further_words(name: str) -> None:
    wanted = replace(
        _wanted("Der Leuchtturm", "Die Küstenchronik", "1"),
        other_titles=frozenset({"Eine Winternacht"}),
    )

    result = _score(name, wanted)

    assert result.sure
