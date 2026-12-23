"""Match search hits to a wanted book and score them (AP-042, AP-043, AP-046).

Pure functions: the caller loads book and profile and passes plain values in.

Two questions are answered for every hit:

1. **Is it the book?** ``confidence`` (0 to 1) says how sure the match is. Title, author,
   series position, language and ASIN go into it. A hit that is clearly another book is
   rejected. A title with words nothing explains is never sure: "Dune Messiah" has every
   word of "Dune".
2. **Is it good enough, and how good?** The quality profile rejects what it does not allow
   (format, abridged, bitrate, implausible size) and the score orders what is left.

What the person chose with the request goes before the profile: a wished version (abridged or
not) and a wished narrator reject the hits that say they are something else.

Every point and every rejection comes with a reason in German, shown in the interactive search.
"""

import math
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace

from audioarr.core.catalog import is_omnibus_position, position_sort
from audioarr.core.releases.parser import AudioFormat as ParsedFormat
from audioarr.core.releases.parser import (
    ForeignMedia,
    ParsedRelease,
    is_noise_word,
    without_file_specs,
)
from audioarr.core.types import EditionKind, Language
from audioarr.db.models.enums import AudioFormat, Mp3Policy, WishVersion
from audioarr.integrations.indexers.base import DownloadProtocol, ReleaseCandidate

SURE_MATCH = 0.9
"""Confidence from which a hit may be picked without a person looking at it."""

_EXTRA_WORDS_CONFIDENCE = 0.7
"""At most this sure when the title has further words: below ``SURE_MATCH``, so a person
decides."""
_EXTRA_WORDS_POINTS = -15

_STOPWORDS = frozenset(
    {
        *("der", "die", "das", "des", "dem", "den", "ein", "eine", "einer", "und", "oder"),
        *("von", "vom", "zu", "im", "in", "am", "an", "auf"),
        *("the", "a", "an", "and", "or", "of", "to", "in", "on", "at"),
    }
)
_FILLER_WORDS = frozenset(
    {
        # What a release says about itself. None of it makes it another book.
        *("hoerbuch", "hoerbuecher", "audiobook", "audiobooks", "audio", "lesung", "hoerspiel"),
        *("ungekuerzt", "ungekuerzte", "unabridged", "gekuerzt", "gekuerzte", "abridged"),
        *("vollstaendig", "vollstaendige", "autorisierte", "lesefassung"),
        *("gelesen", "gesprochen", "read", "narrated", "by", "mit", "aus", "fuer"),
        *("for", "with", "from"),
        *("roman", "novel", "thriller", "psychothriller", "krimi", "kriminalroman"),
        *("fantasy", "science", "fiction", "historischer", "liebesroman"),
        *("band", "bd", "teil", "folge", "buch", "book", "vol", "volume", "nr"),
        *("reihe", "serie", "series"),
        *("edition", "ausgabe", "neuausgabe", "sonderausgabe", "auflage", "neuauflage"),
        *("deutsch", "german", "ger", "deu", "de", "english", "englisch", "eng", "en"),
        *("m4b", "m4a", "mp3", "aac", "flac", "opus", "ogg", "wma", "kbps", "kbit", "k"),
        *("vip", "freeleech", "audible", "web", "retail"),
        *("abook", "abooks", "sprecher", "sprecherin", "chaptered", "uncut"),
    }
)
_TOKEN = re.compile(r"[^\W_]+")
_SCENE_GROUP = re.compile(r"-([A-Za-z0-9]+)$")
_FOLD = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
_WORD = re.compile(r"[a-z0-9]+")
_PACK_WORDS = re.compile(
    r"\b(box ?set|sammelband|sammelbox|gesamtausgabe|complete series|collection|bundle|"
    r"b(ae|ä)nde \d+\s*[-\u2013]\s*\d+|books \d+\s*[-\u2013]\s*\d+)\b",
    re.IGNORECASE,
)
_FORMAT_MAP = {
    ParsedFormat.M4B: AudioFormat.M4B,
    ParsedFormat.M4A: AudioFormat.M4A,
    ParsedFormat.AAC: AudioFormat.M4A,
    ParsedFormat.MP3: AudioFormat.MP3,
    ParsedFormat.FLAC: AudioFormat.FLAC,
    ParsedFormat.OPUS: AudioFormat.OPUS,
    ParsedFormat.OGG: AudioFormat.OGG,
    ParsedFormat.WMA: AudioFormat.OTHER,
}
_FILETYPES = {fmt.value: fmt for fmt in AudioFormat if fmt is not AudioFormat.OTHER}
_FILETYPES["aac"] = AudioFormat.M4A

# Bytes per minute of audio. 0.1 MB/min is about 13 kbit/s, 15 MB/min is beyond FLAC.
_MIN_BYTES_PER_MINUTE = 100_000
_MAX_BYTES_PER_MINUTE = 15_000_000
_MIN_BYTES = 3_000_000


@dataclass(frozen=True)
class WantedBook:
    """What is wanted, from the catalog."""

    title: str
    authors: Sequence[str]
    language: Language
    series: str | None = None
    position: str | None = None
    asins: frozenset[str] = frozenset()
    """ASINs of the editions that fulfil the wish (only the pinned one if pinned)."""
    narrators: frozenset[str] = frozenset()
    runtime_minutes: int | None = None
    kind: EditionKind | None = None
    """Set when the wish is pinned to an edition: the hit must be of this kind."""
    version: WishVersion | None = None
    """Chosen with the request: only this version. ``None``: the profile decides."""
    wished_narrator: str | None = None
    """Chosen with the request: a hit that names other narrators is rejected."""
    abridged_runtime_minutes: int | None = None
    """With ``version`` ``ANY``: the runtime of an abridged edition, which an abridged hit is
    measured against. ``None``: none is known, an abridged hit is not measured."""
    other_titles: frozenset[str] = frozenset()
    """Subtitle and titles of the editions: their words may stand in a release as well."""


@dataclass(frozen=True)
class ScoringRules:
    """Quality profile and search settings that apply."""

    formats: Sequence[AudioFormat] = (AudioFormat.M4B, AudioFormat.M4A, AudioFormat.MP3)
    prefer_unabridged: bool = True
    allow_abridged: bool = False
    preferred_kind: EditionKind | None = None
    min_bitrate_kbps: int | None = None
    mp3_policy: Mp3Policy = Mp3Policy.KEEP
    min_seeders: int = 1
    prefer_freeleech: bool = True
    freeleech_only: bool = False
    """Seeders and freeleech only apply to torrents."""
    preferred_protocol: DownloadProtocol | None = None
    """Hits of this protocol get ``PREFERRED_PROTOCOL_POINTS``. ``None``: only Usenet or only
    torrents are searched, or neither is preferred."""
    upgrade_until_format: AudioFormat | None = None
    """Cutoff of the upgrades (``core/upgrades.py``): this format, or one before it in
    ``formats``, is good enough. ``None``: only the first one is."""
    upgrade_until_bitrate_kbps: int | None = None
    """Cutoff of the upgrades: below this bitrate a book is replaced. ``None``:
    ``min_bitrate_kbps``."""


PREFERRED_PROTOCOL_POINTS = 15
"""As much as the preferred kind (reading or radio play): a better format still wins."""
_PROTOCOL_NAMES = {DownloadProtocol.TORRENT: "Torrent", DownloadProtocol.USENET: "Usenet"}


@dataclass(frozen=True)
class ScorePart:
    points: int
    reason: str


@dataclass
class ReleaseScore:
    score: int = 0
    confidence: float = 0.0
    parts: list[ScorePart] = field(default_factory=list)
    rejections: list[str] = field(default_factory=list)
    language: Language | None = None
    abridged: bool | None = None
    kind: EditionKind | None = None
    audio_format: AudioFormat | None = None
    bitrate_kbps: int | None = None
    ebook_format: str | None = None
    """Only set by ``score_ebook``."""

    @property
    def accepted(self) -> bool:
        return not self.rejections

    @property
    def sure(self) -> bool:
        """Accepted and certainly the wanted book."""
        return self.accepted and self.confidence >= SURE_MATCH

    def add(self, points: int, reason: str) -> None:
        self.parts.append(ScorePart(points, reason))
        self.score += points

    def reject(self, reason: str) -> None:
        self.rejections.append(reason)


def score_release(
    candidate: ReleaseCandidate,
    parsed: ParsedRelease,
    wanted: WantedBook,
    rules: ScoringRules,
) -> ReleaseScore:
    result = ReleaseScore()
    attributes = candidate.attributes
    result.language = _language(candidate, parsed)
    result.abridged = parsed.abridged
    result.kind = parsed.edition_kind
    result.audio_format = _format(candidate, parsed, rules)
    result.bitrate_kbps = parsed.bitrate_kbps

    if parsed.foreign_media is not None:
        result.reject(f"Kein Hörbuch ({parsed.foreign_media.value})")
    _match(result, candidate, parsed, wanted)
    _quality(result, candidate, wanted, rules, attributes)
    return result


# --- e-books -----------------------------------------------------------------------------

EBOOK_FORMATS = ("epub", "azw3", "mobi", "pdf")
"""The e-book formats AudioARR takes, best first."""
_EBOOK_WORDS = ("ebook", "e book", *EBOOK_FORMATS)
"""What an e-book release says about itself: it makes it no other book."""
_EBOOK_FORMAT = re.compile(r"(?<![a-z0-9])(epub|azw3|mobi|pdf)(?![a-z0-9])", re.IGNORECASE)
_AUDIO_WORDS = re.compile(
    r"(?<![a-z0-9])(m4b|m4a|mp3|flac|audiobook|h(?:ö|oe)rbuch)(?![a-z0-9])", re.IGNORECASE
)
_EBOOK_MAX_BYTES = 1_000_000_000
"""An e-book is small. A release above this is a collection or something else."""


def score_ebook(
    candidate: ReleaseCandidate, parsed: ParsedRelease, wanted: WantedBook
) -> ReleaseScore:
    """``score_release`` for an e-book: the same question "is it the book?", then format and
    size instead of the quality profile. ``audio_format`` stays empty; ``ebook_format`` is
    the best format the release names."""
    result = ReleaseScore()
    result.language = _language(candidate, parsed)
    if parsed.foreign_media not in (None, ForeignMedia.EBOOK):
        result.reject(f"Kein E-Book ({parsed.foreign_media.value})")
    wanted = replace(wanted, other_titles=wanted.other_titles | frozenset(_EBOOK_WORDS))
    _match(result, candidate, parsed, wanted)

    formats = ebook_formats(candidate)
    if formats:
        best = next((fmt for fmt in EBOOK_FORMATS if fmt in formats), None)
        if best is None:
            result.reject(f"Kein passendes E-Book-Format ({', '.join(sorted(formats))})")
        else:
            result.ebook_format = best
            result.add(10 * (len(EBOOK_FORMATS) - EBOOK_FORMATS.index(best)), best.upper())
    elif parsed.format is not None or _AUDIO_WORDS.search(candidate.title):
        result.reject("Hörbuch, kein E-Book")
    else:
        result.add(-10, "Format nicht angegeben")
    if candidate.size_bytes is not None and candidate.size_bytes > _EBOOK_MAX_BYTES:
        result.reject("Zu groß für ein E-Book")
    if candidate.protocol is DownloadProtocol.TORRENT and candidate.seeders == 0:
        result.reject("Keine Seeder")
    elif candidate.seeders:
        result.add(min(int(math.log2(candidate.seeders + 1) * 2), 12), "Seeder")
    return result


def ebook_formats(candidate: ReleaseCandidate) -> set[str]:
    """The file types a release names: the indexer's list, else the name."""
    listed = candidate.attributes.get("filetypes")
    if isinstance(listed, list) and listed:
        return {str(name).lower() for name in listed}
    return {found.lower() for found in _EBOOK_FORMAT.findall(candidate.title)}


# --- is it the book? ---------------------------------------------------------------------


def _match(
    result: ReleaseScore, candidate: ReleaseCandidate, parsed: ParsedRelease, wanted: WantedBook
) -> None:
    attributes = candidate.attributes
    raw_words = _words(candidate.title)
    release_title = attributes.get("book_title") or parsed.title
    title_words = _words(release_title) if isinstance(release_title, str) else raw_words
    wanted_words = _significant(wanted.title)

    coverage = _coverage(wanted_words, title_words | raw_words)
    if coverage < 0.5:
        result.reject("Titel passt nicht")
    confidence = 0.4 + 0.4 * coverage if coverage >= 0.5 else 0.0

    confidence += _author(result, attributes, parsed, raw_words, wanted)

    if is_omnibus_position(parsed.series_position) or _PACK_WORDS.search(candidate.title):
        result.reject("Sammel-Release mit mehreren Bänden")
    elif parsed.series_position and wanted.position:
        same_series = (
            parsed.series is None
            or wanted.series is None
            or bool(_significant(parsed.series) & _significant(wanted.series))
        )
        found, expected = position_sort(parsed.series_position), position_sort(wanted.position)
        if same_series and found is not None and expected is not None and found != expected:
            result.reject(f"Anderer Band ({parsed.series_position} statt {wanted.position})")

    confidence += _language_check(result, attributes, parsed, wanted)

    named = release_title if isinstance(release_title, str) else candidate.title
    if extra := _extra_words(candidate, parsed, named, wanted):
        confidence = min(confidence, _EXTRA_WORDS_CONFIDENCE)
        result.add(_EXTRA_WORDS_POINTS, f"Weitere Wörter im Titel: {', '.join(extra[:4])}")

    if parsed.asin and parsed.asin in wanted.asins:
        confidence = 1.0
        result.add(50, "ASIN stimmt mit der Ausgabe überein")

    _narrator(result, parsed, raw_words, wanted)

    result.confidence = max(0.0, min(1.0, round(confidence, 2))) if result.accepted else 0.0


def _extra_words(
    candidate: ReleaseCandidate, parsed: ParsedRelease, title: str, wanted: WantedBook
) -> list[str]:
    """Words of ``title`` that nothing known about the wanted book explains, as written."""
    known = _STOPWORDS | _FILLER_WORDS | _words(wanted.title) | _words(wanted.series or "")
    for name in (*wanted.other_titles, *wanted.authors, *wanted.narrators, *parsed.narrators):
        known |= _words(name)
    if wanted.wished_narrator:
        known |= _words(wanted.wished_narrator)
    # The parser may read a part of a title as a name: its "authors" only explain something
    # when an author of the book is among them.
    read = set().union(*(_words(name) for name in parsed.authors))
    if any(_surname(name) in read for name in wanted.authors):
        known |= read
    raw = candidate.title.strip()
    if " " not in raw and (group := _SCENE_GROUP.search(raw)):
        known |= _words(group.group(1))
    positions = {position_sort(wanted.position), position_sort(parsed.series_position)} - {None}

    extra = []
    for token in _TOKEN.findall(without_file_specs(unicodedata.normalize("NFC", title))):
        if is_noise_word(token):
            continue
        words = _words(token) - known
        if token.isdecimal() and (1900 <= int(token) <= 2099 or position_sort(token) in positions):
            continue
        if words:
            extra.append(token)
    return extra


def _author(
    result: ReleaseScore,
    attributes: dict[str, object],
    parsed: ParsedRelease,
    raw_words: set[str],
    wanted: WantedBook,
) -> float:
    """Rejects another author. Returns what a found author adds to the confidence."""
    release_authors = _release_authors(attributes, parsed)
    author_words = set().union(*(_words(name) for name in release_authors)) | raw_words
    wanted_surnames = [_surname(name) for name in wanted.authors if _surname(name)]
    author_found = any(surname in author_words for surname in wanted_surnames)
    if wanted_surnames and release_authors and not author_found:
        result.reject("Anderer Autor")
    return 0.2 if author_found else 0.0


WISHED_NARRATOR_POINTS = 30
"""More than a better format: the person asked for this voice."""


def _narrator(
    result: ReleaseScore, parsed: ParsedRelease, raw_words: set[str], wanted: WantedBook
) -> None:
    """Points for a narrator that fits. With a wished narrator, a hit that names others is
    rejected; most hits name none (Prowlarr does not pass the narrator on) and stay."""
    wished = wanted.wished_narrator
    if not wished:
        narrators = {_fold(name) for name in parsed.narrators}
        if narrators & {_fold(name) for name in wanted.narrators}:
            result.add(10, "Sprecher stimmt")
        return
    if any(same_person(wished, name) for name in parsed.narrators):
        result.add(WISHED_NARRATOR_POINTS, f"Gewünschter Sprecher: {wished}")
    elif parsed.narrators:
        named = ", ".join(parsed.narrators)
        result.reject(f"Anderer Sprecher ({named}), gewünscht ist {wished}")
    elif (words := _words(wished)) and words <= raw_words:
        result.add(WISHED_NARRATOR_POINTS, f"Gewünschter Sprecher im Namen: {wished}")


def same_person(one: str, other: str) -> bool:
    """Whether two spellings name the same person: "Simon Jäger", "Jäger, Simon" and
    "S. Jaeger" do. The surname of ``one`` must be in ``other``; first names must not differ."""
    mine = _WORD.findall(_fold(one))
    theirs = set(_WORD.findall(_fold(other)))
    if not mine or mine[-1] not in theirs:
        return False
    first, others = set(mine[:-1]), theirs - {mine[-1]}
    if not first or not others:
        return True
    return any(a == b or (min(len(a), len(b)) == 1 and a[0] == b[0]) for a in first for b in others)


def _language_check(
    result: ReleaseScore, attributes: dict[str, object], parsed: ParsedRelease, wanted: WantedBook
) -> float:
    """Rejects another language. Returns what an unknown language takes off the confidence."""
    if result.language is not None and result.language is not wanted.language:
        result.reject(f"Andere Sprache ({result.language.value})")
    elif result.language is None:
        other = attributes.get("language_code") or parsed.language_code
        if other:
            result.reject(f"Andere Sprache ({other})")
        else:
            # Never sure without a language: the German and the English book look alike.
            result.add(-10, "Sprache nicht angegeben")
            return -0.15
    return 0.0


def score_pack(
    candidate: ReleaseCandidate,
    parsed: ParsedRelease,
    wanted: WantedBook,
    rules: ScoringRules,
    positions: Sequence[str],
) -> ReleaseScore:
    """Score a collection release for one volume of a series (AP-049).

    It is the volume when the name has the series, an author of it and a range of volumes with
    the wanted one in it (``positions``, empty when the name gives none). Without a range a
    pack is never sure. Quality counts as for a single volume, the size for the whole range.
    """
    result = ReleaseScore()
    attributes = candidate.attributes
    result.language = _language(candidate, parsed)
    result.abridged = parsed.abridged
    result.kind = parsed.edition_kind
    result.audio_format = _format(candidate, parsed, rules)
    result.bitrate_kbps = parsed.bitrate_kbps
    if parsed.foreign_media is not None:
        result.reject(f"Kein Hörbuch ({parsed.foreign_media.value})")

    raw_words = _words(candidate.title)
    coverage = _coverage(_significant(wanted.series or ""), raw_words)
    if coverage < 0.5:
        result.reject("Andere Serie")
    confidence = 0.4 + 0.4 * coverage if coverage >= 0.5 else 0.0
    confidence += _author(result, attributes, parsed, raw_words, wanted)
    wanted_position = position_sort(wanted.position)
    if not positions:
        confidence = min(confidence, 0.6)
        result.add(-10, "Sammel-Release, die Bände stehen nicht im Namen")
    elif not any(position_sort(position) == wanted_position for position in positions):
        result.reject(
            f"Band {wanted.position} ist nicht enthalten (Bände {positions[0]} bis {positions[-1]})"
        )
    else:
        result.add(0, f"Sammel-Release mit den Bänden {positions[0]} bis {positions[-1]}")
    confidence += _language_check(result, attributes, parsed, wanted)
    result.confidence = max(0.0, min(1.0, round(confidence, 2))) if result.accepted else 0.0

    count = len(positions)
    runtime = wanted.runtime_minutes * count if wanted.runtime_minutes else None
    abridged = wanted.abridged_runtime_minutes * count if wanted.abridged_runtime_minutes else None
    pack = replace(wanted, runtime_minutes=runtime, abridged_runtime_minutes=abridged)
    _quality(result, candidate, pack, rules, attributes)
    return result


def name_fits_book(name: str, title: str, authors: Sequence[str]) -> bool:
    """Whether a folder or file name looks like this book, for suggestions: every significant
    word of the title is in the name and, if the book has authors, a surname of one of them."""
    found = _words(name)
    wanted = _significant(title)
    if not wanted or not wanted <= found:
        return False
    surnames = [_surname(author) for author in authors if _surname(author)]
    return not surnames or any(surname in found for surname in surnames)


# --- is it good enough? ------------------------------------------------------------------


def _quality(
    result: ReleaseScore,
    candidate: ReleaseCandidate,
    wanted: WantedBook,
    rules: ScoringRules,
    attributes: dict[str, object],
) -> None:
    fmt = result.audio_format
    if fmt is None:
        result.add(-10, "Format nicht angegeben")
    elif fmt is AudioFormat.MP3 and rules.mp3_policy is Mp3Policy.REJECT:
        result.reject("MP3 ist im Profil ausgeschlossen")
    elif fmt not in rules.formats:
        result.reject(f"Format {fmt.value} ist im Profil nicht erlaubt")
    else:
        rank = list(rules.formats).index(fmt)
        result.add(10 * (len(rules.formats) - rank), f"Format {fmt.value}")

    minimum = rules.min_bitrate_kbps
    if result.bitrate_kbps is not None and minimum is not None and result.bitrate_kbps < minimum:
        result.reject(f"Bitrate {result.bitrate_kbps} kbit/s unter {minimum} kbit/s")

    if wanted.version is not None:
        _wished_version(result, wanted.version)
    elif result.abridged is True:
        if not rules.allow_abridged:
            result.reject("Gekürzte Fassung, das Profil verlangt ungekürzt")
        elif rules.prefer_unabridged:
            result.add(-20, "Gekürzte Fassung")
    elif result.abridged is False and rules.prefer_unabridged:
        result.add(20, "Ungekürzt")

    if result.kind is not None:
        if wanted.kind is not None and result.kind is not wanted.kind:
            result.reject("Andere Art (Lesung oder Hörspiel) als die festgelegte Ausgabe")
        elif rules.preferred_kind is not None:
            if result.kind is rules.preferred_kind:
                result.add(15, "Bevorzugte Art")
            else:
                result.add(-15, "Nicht die bevorzugte Art")

    runtime = wanted.runtime_minutes
    if result.abridged is True and wanted.version is WishVersion.ANY:
        # An abridged hit is far shorter than the unabridged edition the runtime is from.
        runtime = wanted.abridged_runtime_minutes
    _size(result, candidate.size_bytes, runtime)

    if rules.preferred_protocol is not None and candidate.protocol is rules.preferred_protocol:
        result.add(
            PREFERRED_PROTOCOL_POINTS, f"Bevorzugte Quelle: {_PROTOCOL_NAMES[candidate.protocol]}"
        )
    if candidate.protocol is DownloadProtocol.USENET:
        # Usenet knows no seeders and no freeleech: the server has the whole file or not.
        return

    seeders = candidate.seeders
    if seeders is not None:
        if seeders < rules.min_seeders:
            result.reject(f"Zu wenige Seeder ({seeders})")
        else:
            result.add(min(20, round(5 * math.log2(1 + seeders))), f"{seeders} Seeder")

    if candidate.freeleech:
        if rules.prefer_freeleech or rules.freeleech_only:
            result.add(15, "Freeleech")
    elif rules.freeleech_only:
        result.reject("Kein Freeleech")
    if attributes.get("vip") is True:
        result.add(0, "VIP")


def _wished_version(result: ReleaseScore, version: WishVersion) -> None:
    """The person chose the version with the request, or answered a question about it: the
    profile has no say about it.

    A hit that does not say what it is passes as unabridged, as nearly all of them are; so a
    wish for the abridged version only takes hits that call themselves abridged. ``ANY`` takes
    both, unabridged first.
    """
    if version is WishVersion.UNABRIDGED:
        if result.abridged is True:
            result.reject("Gekürzte Fassung, gewünscht ist ungekürzt")
        elif result.abridged is False:
            result.add(20, "Ungekürzt, wie gewünscht")
    elif version is WishVersion.ANY:
        # "Gekürzt ist auch okay": an abridged hit may fulfil the wish, unabridged still wins.
        if result.abridged is True:
            result.add(-20, "Gekürzte Fassung, auch recht")
        elif result.abridged is False:
            result.add(20, "Ungekürzt")
    elif result.abridged is True:
        result.add(20, "Gekürzte Fassung, wie gewünscht")
    elif result.abridged is False:
        result.reject("Ungekürzte Fassung, gewünscht ist gekürzt")
    else:
        result.reject("Nicht als gekürzt gekennzeichnet, gewünscht ist gekürzt")


def _size(result: ReleaseScore, size: int | None, runtime_minutes: int | None) -> None:
    if size is None:
        return
    if runtime_minutes:
        per_minute = size / runtime_minutes
        if per_minute < _MIN_BYTES_PER_MINUTE:
            result.reject("Zu klein für die Laufzeit")
        elif per_minute > _MAX_BYTES_PER_MINUTE:
            result.reject("Zu groß für die Laufzeit")
    elif size < _MIN_BYTES:
        result.reject("Zu klein für ein Hörbuch")


# --- helpers -----------------------------------------------------------------------------


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFC", text).casefold().translate(_FOLD)
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _words(text: str) -> set[str]:
    return set(_WORD.findall(_fold(text)))


def _significant(text: str) -> set[str]:
    words = _words(text)
    return (words - _STOPWORDS) or words


def _coverage(wanted: set[str], found: set[str]) -> float:
    if not wanted:
        return 0.0
    return len(wanted & found) / len(wanted)


def _surname(name: str) -> str:
    words = _WORD.findall(_fold(name))
    return words[-1] if words else ""


def _release_authors(attributes: dict[str, object], parsed: ParsedRelease) -> list[str]:
    names: list[str] = []
    raw = attributes.get("authors")
    if isinstance(raw, list):
        names.extend(str(name) for name in raw)
    author = attributes.get("author")
    if isinstance(author, str):
        names.append(author)
    names.extend(parsed.authors)
    return names


def _language(candidate: ReleaseCandidate, parsed: ParsedRelease) -> Language | None:
    value = candidate.attributes.get("language")
    if isinstance(value, str) and value in Language._value2member_map_:
        return Language(value)
    return parsed.language


def _format(
    candidate: ReleaseCandidate, parsed: ParsedRelease, rules: ScoringRules
) -> AudioFormat | None:
    if parsed.format is not None:
        return _FORMAT_MAP[parsed.format]
    filetypes = candidate.attributes.get("filetypes")
    if not isinstance(filetypes, list):
        return None
    known = [_FILETYPES[str(name)] for name in filetypes if str(name) in _FILETYPES]
    return _best(known, rules.formats)


def _best(formats: Iterable[AudioFormat], order: Sequence[AudioFormat]) -> AudioFormat | None:
    listed = list(formats)
    if not listed:
        return None
    return min(listed, key=lambda fmt: list(order).index(fmt) if fmt in order else len(order))
