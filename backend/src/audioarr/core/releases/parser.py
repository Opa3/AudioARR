"""Parse audiobook release names into structured fields.

Pure functions without I/O. The parser only reads what a name *says*. Whether that fits the
wanted book is decided later by matching and scoring.

Supported shapes (the table in ``tests/test_release_parser.py`` is the reference):

* Prowlarr titles for MyAnonamouse: ``Title by Author, Author [ENG / M4B] [VIP]``
* Folder names: ``Author - Title``, ``Title - Author``, ``Author - Series 03 - Title
  (Unabridged) [ASIN]``, ``Title - Series 78``, ``04 Title``, ``Series [01] Title``
* Audible style titles: ``Title: Series, Book 2``, ``Title (Series, Book 2)``
* Scene names: ``Author_Name-Title-Ungekuerzt-DE-AUDIOBOOK-2017-GROUP`` and
  ``Author.Name.Title.2023.M4B.AAC.LC``

Known limits, on purpose rather than by guessing:

* ``Title - Author`` is only recognised when the title cannot be a person's name.
  ``Jade Flame - Lena Marsh`` stays ``Author - Title``.
* Parentheses the parser does not understand stay in the title (``Title (Some Name)`` could be
  a narrator, a series or a subtitle).
* Scene names with a hyphen inside a name (``Jean-Paul_Moreau-...``) split at the wrong place.
* A title that starts with a small number (``13 Reasons Why``) is read as series position.
"""

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from audioarr.core.types import EditionKind, Language

_MAX_LENGTH = 400
"""Longer names are cut. Real names are far shorter, and it bounds the regex work."""


class AudioFormat(StrEnum):
    M4B = "m4b"
    M4A = "m4a"
    MP3 = "mp3"
    FLAC = "flac"
    OPUS = "opus"
    OGG = "ogg"
    AAC = "aac"
    WMA = "wma"


class ForeignMedia(StrEnum):
    """Something that is clearly not an audiobook. The download folder is shared."""

    VIDEO = "video"
    COMIC = "comic"
    EBOOK = "ebook"


class ParsedRelease(BaseModel):
    """What a release name says about itself. Every field is ``None`` or empty if not stated."""

    model_config = ConfigDict(frozen=True)

    raw: str
    title: str | None = None
    authors: tuple[str, ...] = ()
    narrators: tuple[str, ...] = ()
    series: str | None = None
    series_position: str | None = None
    """Position as written, without leading zeros (``"3"``, ``"1.5"``)."""
    format: AudioFormat | None = None
    bitrate_kbps: int | None = None
    language: Language | None = None
    """Set only for languages AudioARR manages."""
    language_code: str | None = None
    """ISO 639-1 code of the stated language, also for languages AudioARR does not manage."""
    abridged: bool | None = None
    """``True`` abridged, ``False`` unabridged, ``None`` not stated."""
    asin: str | None = None
    year: int | None = None
    edition_kind: EditionKind | None = None
    foreign_media: ForeignMedia | None = None
    """Set when the name marks a film, series episode, comic or e-book."""

    @property
    def author(self) -> str | None:
        return ", ".join(self.authors) or None

    @property
    def narrator(self) -> str | None:
        return ", ".join(self.narrators) or None


# --- Clean-up before parsing ---------------------------------------------------------------

# Windows does not allow ":" in file names. Tools replace it with look-alikes or "_ ".
_COLON_LOOKALIKES = str.maketrans({"\ua789": ":", "\u2236": ":", "\uff1a": ":"})
_UNDERSCORE_COLON = re.compile(r"(?<=\w)_ (?=\S)")
_ESCAPED_CHAR = re.compile(r"#U([0-9a-fA-F]{4})")
_WIDE_GAP = re.compile(r"(?<=\S)\s{3,}(?=\S)")
"""Three or more spaces separate parts like a dash does (``Author   Title``)."""

# --- Not an audiobook ----------------------------------------------------------------------

_VIDEO = re.compile(
    r"(?<![a-z0-9])(?:"
    r"s\d{1,2}e\d{1,3}|s\d{2}(?:-s\d{2})?(?=[\s._)\]-]|$)|season[\s._]?\d+|staffel[\s._]?\d+"
    r"|(?:480|576|720|1080|2160)[pi]|4k|uhd|[xh]\.?26[45]|hevc|blu-?ray|bd-?rip|br-?rip"
    r"|web-?dl|web-?rip|hdtv|dvd-?rip|remux|hdr(?:10)?|ddp?[257][.\s]1|e?ac3|truehd|yts|eztv\w*"
    r")(?![a-z0-9])"
    r"|\.(?:mkv|mp4|avi|m4v|wmv|mov|webm)$",
    re.I,
)
_COMIC = re.compile(r"^(?:LTB|Lustiges[\s._]+Taschenbuch)(?![a-z])|\.(?:cbz|cbr|cb7)$", re.I)
_EBOOK = re.compile(r"(?<![a-z0-9])(?:epub|mobi|azw3?)(?![a-z0-9])|\.(?:pdf|djvu)$", re.I)

# --- Patterns that are safe to find anywhere in a name -------------------------------------

_FILE_EXTENSION = re.compile(r"\.(torrent|zip|rar|nfo|m4b|m4a|mp3|flac|opus|ogg|aac|wma)$", re.I)
_ASIN = re.compile(r"(?<![A-Za-z0-9])B0[A-Z0-9]{8}(?![A-Za-z0-9])")
_UNABRIDGED = re.compile(
    r"(?<!\w)(?:(?:live\s+)?und\s+)?"
    r"(?:unabridged|ungek(?:ü|ue|u)rzt\w*|vollst(?:ä|ae|a)ndige(?=\s+lesung))(?!\w)",
    re.I,
)
_ABRIDGED = re.compile(r"(?<!\w)(?:abridged|gek(?:ü|ue|u)rzt\w*)(?!\w)", re.I)
_ABRIDGED_READING = re.compile(r"(?<!\w)autorisierte\s+lesefassung(?!\w)", re.I)
_BITRATE = re.compile(r"(?<![\w.])(\d{2,3})(?:\s?(?:kbps|kbit/s|kbits?|kb/s|kb)|k)(?![\w/])", re.I)
_FORMAT = re.compile(r"(?<!\w)(m4b|m4a|mp3|flac|aac|wma)(?!\w)", re.I)
_NARRATOR = re.compile(
    r"(?<!\w)(?:"
    r"(?:read|narrated|performed)\s+by|(?:gelesen|gesprochen|vorgelesen|erz(?:ä|ae)hlt)\s+von"
    r"|(?:narrators?|sprecher(?:in)?)\s*:"
    r")\s+(?P<names>[^()\[\]{}]*?)(?=\s*[()\[\]{}]|\s+[-\u2013—]\s|\s*$)",
    re.I,
)
_READS = re.compile(
    r"(?P<names>[A-ZÄÖÜ][^\W\d_]+(?:(?:\s+|(?<=\S)-(?=\S))[A-ZÄÖÜ][^\W\d_]+){1,3})"
    r"\s+liest(?!\w)(?:\s*(?:\.{3}|…))?"
)
"""German readings of audio drama series: ``Oliver Rohrbeck liest ...``."""

# --- Structure -----------------------------------------------------------------------------

_GROUP = re.compile(r"\[([^\[\]]*)\]|\{([^{}]*)\}|\(([^()]*)\)")
_DASH_SPLIT = re.compile(r"\s+[-\u2013—]\s+|^[-\u2013—]\s+|\s+[-\u2013—]$")
_TOKEN_SPLIT = re.compile(r"[\s,/|;+·]+")
_NAME_SPLIT = re.compile(r"\s*(?:[,;&/]|\s(?:and|und)\s)\s*", re.I)
_LAST_FIRST = re.compile(r"(?P<last>[^\s,;&/]+),\s*(?P<first>[^\s,;&/]+(?:\s[^\s,;&/]+){0,2})")
_BY_AUTHOR = re.compile(r"(?P<title>.+)\s+by\s+(?P<author>.+)", re.I)
_YEAR = re.compile(r"19\d\d|20[0-3]\d")
_POSITION = r"(?P<position>\d{1,3}(?:[.,]\d)?)"
_SERIES_WORD = r"(?:Book|Bk\.?|Buch|Band|Bd\.?|Teil|Vol\.?|Volume|Folge|Nr\.?)"
_SERIES_IN_GROUP = re.compile(
    rf"(?P<series>.+?)[,:]?\s+(?:{_SERIES_WORD}\s*#?|#)\s*{_POSITION}", re.I
)
_SERIES_PLAIN = re.compile(rf"(?P<series>[^\d]*[^\W\d_])\s+#?{_POSITION}")
"""``Nebelwacht 6``, ``Die vier 78``: words, then a number."""
_NOT_A_SERIES = re.compile(rf"(?:{_SERIES_WORD}|part|cd|dis[ck]|season|staffel|episode|live)", re.I)
_SERIES_PART = re.compile(rf"(?P<series>.+?)[,:]?\s+(?:{_SERIES_WORD}\s*)?#?{_POSITION}", re.I)
_POSITION_ONLY = re.compile(rf"(?:{_SERIES_WORD}\s*|#)?(?P<position>\d{{1,4}}(?:[.,]\d)?)", re.I)
_LEADING_POSITION = re.compile(r"(?P<position>0\d{1,2}|[1-9]\d?)[\s_]+(?P<title>[^\W\d_].*)")
_NUMBERED_TITLE = re.compile(r"(?P<position>\d{1,3}(?:\.\d)?)[\s_]+(?P<title>[^\W\d_].*)")
_ZERO_PADDED_MIDDLE = re.compile(
    r"(?P<series>.*[^\W\d_])\s+(?P<position>0\d{1,2})\s+(?P<title>[^\W\d_].*)"
)
_COLON_SERIES_BOOK = re.compile(
    rf"(?P<title>.+?):\s+(?P<series>.+?),?\s+{_SERIES_WORD}\s*#?{_POSITION}", re.I
)
_COLON_SERIES_NUMBER = re.compile(rf"(?P<title>.+?):\s+(?P<series>[^:\d]*[^\W\d_])\s+#?{_POSITION}")
_SERIES_HASH_TITLE = re.compile(rf"(?P<series>.+?)\s+#{_POSITION}:\s+(?P<title>.+)")
_TRAILING_BOOK = re.compile(rf"(?P<title>.+?),\s+{_SERIES_WORD}\s*#?{_POSITION}", re.I)
_SCENE_BITRATES = {"32", "48", "56", "64", "96", "112", "128", "160", "192", "256", "320"}
_EDGE_CHARS = " \t-\u2013—:,;_/|"
_TAKEN = "\x00"
"""Stands in for a tag that was already read, so the place still counts as holding a tag."""
_TAKEN_SPACED = f" {_TAKEN} "

# --- Telling a person's name from a title --------------------------------------------------

_INITIAL = re.compile(r"[A-Z]\.?|(?:[A-Z]\.){2,3}|(?:[A-Z]\.)+[A-Z]")
_NAME_WORD = re.compile(r"[A-ZÄÖÜÀ-Þ][^\W\d_]*(?:['\u2019-][^\W\d_]+)*")
_NAME_PARTICLES = {"von", "van", "de", "da", "di", "du", "del", "della", "le", "la", "ten", "ter"}
_TITLE_WORDS = {
    "the", "a", "an", "of", "and", "or", "to", "in", "on", "at", "for", "with", "from", "by",
    "as", "is", "no", "not", "der", "die", "das", "des", "dem", "den", "ein", "eine", "einer",
    "und", "oder", "im", "am", "vom", "zum", "zur", "zu", "mit", "aus", "auf", "über", "ueber",
    "unter", "für", "fuer", "vor", "nach", "ohne", "um", "bei",
}  # fmt: skip

# --- Tags, only recognised where tags are expected (brackets, end of name, scene names) ----

# Bibliographic codes as MyAnonamouse uses them, plus a few common spellings.
_LANGUAGE_CODES = {
    "ger": "de",
    "deu": "de",
    "eng": "en",
    "fre": "fr",
    "fra": "fr",
    "spa": "es",
    "ita": "it",
    "dut": "nl",
    "nld": "nl",
    "por": "pt",
    "rus": "ru",
    "swe": "sv",
    "nor": "no",
    "dan": "da",
    "fin": "fi",
    "pol": "pl",
    "jpn": "ja",
    "chi": "zh",
}
_LANGUAGE_WORDS = {
    "german": "de",
    "deutsch": "de",
    "english": "en",
    "englisch": "en",
    "french": "fr",
    "spanish": "es",
    "italian": "it",
    "dutch": "nl",
}
_TWO_LETTER_LANGUAGES = {"DE": "de", "EN": "en"}
_AUDIO_DRAMA_WORDS = {
    "hörspiel",
    "hoerspiel",
    "horspiel",
    "audiodrama",
    "dramatized",
    "dramatised",
}
_LENIENT_AUDIO_DRAMA_WORDS = {"ga", "graphicaudio"}
"""GraphicAudio productions, marked ``[GA]``."""
_READING_WORDS = {"lesung", "autorenlesung", "lesefassung"}
_LENIENT_FORMATS = {"opus": AudioFormat.OPUS, "ogg": AudioFormat.OGG}
_NOISE_WORDS = {"audiobook", "audiobooks", "hörbuch", "hoerbuch", "horbuch", "retail", "aax"}
_LENIENT_NOISE_WORDS = {
    "audible",
    "web",
    "vbr",
    "cbr",
    "lc",
    "mono",
    "stereo",
    "cd",
    "vip",
    "edition",
    "komplett",
    "repack",
    "proper",
}
_LENIENT_NOISE = re.compile(r"\d{1,2}cd|cd\d{1,2}|\d{2}(?:\.\d)?khz|\d{4,5}hz")
_SAMPLE_RATE = re.compile(r"(?<![\w.])(?:\d{2}(?:[.,]\d)?\s?khz|\d{4,5}\s?hz)(?!\w)", re.I)

type _Tag = tuple[str, object]


@dataclass
class _Fields:
    title: str | None = None
    authors: tuple[str, ...] = ()
    narrators: tuple[str, ...] = ()
    series: str | None = None
    series_position: str | None = None
    format: AudioFormat | None = None
    bitrate_kbps: int | None = None
    language_code: str | None = None
    abridged: bool | None = None
    asin: str | None = None
    year: int | None = None
    edition_kind: EditionKind | None = None

    def apply(self, tag: _Tag) -> None:
        """Store a tag. The first statement wins, later ones are ignored."""
        kind, value = tag
        if kind == "year" and self.year is None and isinstance(value, int):
            self.year = value
        elif kind == "language" and self.language_code is None and isinstance(value, str):
            self.language_code = value
        elif kind == "kind" and self.edition_kind is None and isinstance(value, EditionKind):
            self.edition_kind = value
        elif kind == "format" and self.format is None and isinstance(value, AudioFormat):
            self.format = value


def without_file_specs(name: str) -> str:
    """``name`` without bitrate and sample rate, which would read as words of a title."""
    return _SAMPLE_RATE.sub(" ", _BITRATE.sub(" ", name.replace("_", " ")))


def is_noise_word(word: str) -> bool:
    """A word that only says something about the files, like "Komplett" or "6CD"."""
    lower = word.lower()
    if lower in _NOISE_WORDS or lower in _LENIENT_NOISE_WORDS:
        return True
    return _LENIENT_NOISE.fullmatch(lower) is not None


def parse_release_name(name: str) -> ParsedRelease:
    """Read author, title, narrator, format, bitrate, language, abridged and ASIN from a name."""
    fields = _Fields()
    text = _normalize(name)

    extension = _FILE_EXTENSION.search(text)
    if extension:
        text = text[: extension.start()]
        if extension.group(1).lower() in AudioFormat:
            fields.format = AudioFormat(extension.group(1).lower())

    text, scene = _normalize_scene(text)
    text = _take_everywhere(text, fields)
    text = _take_narrators(text, fields)
    text = _GROUP.sub(lambda match: _take_group(match, fields), text)

    parts = [part.strip(_EDGE_CHARS) for part in _DASH_SPLIT.split(text)]
    parts = [part for part in parts if part]
    by_author = _BY_AUTHOR.fullmatch(_clean(text) or "")
    if by_author and _is_author_suffix(by_author, has_dash=len(parts) > 1):
        fields.title = _refine_title(_clean(by_author.group("title")), fields)
        fields.authors = _split_names(by_author.group("author"))
    else:
        _take_parts(_drop_tag_parts(parts, fields, scene=scene), fields, scene=scene)

    language = fields.language_code
    return ParsedRelease(
        raw=name,
        title=fields.title,
        authors=fields.authors,
        narrators=fields.narrators,
        series=fields.series,
        series_position=fields.series_position,
        format=fields.format,
        bitrate_kbps=fields.bitrate_kbps,
        language=Language(language) if language and language in Language else None,
        language_code=language,
        abridged=fields.abridged,
        asin=fields.asin,
        year=fields.year,
        edition_kind=fields.edition_kind,
        foreign_media=_foreign_media(name, audio=fields.format is not None),
    )


def _normalize(name: str) -> str:
    text = unicodedata.normalize("NFC", name).replace(_TAKEN, " ").strip()[:_MAX_LENGTH]
    text = _ESCAPED_CHAR.sub(lambda match: chr(int(match.group(1), 16)), text)
    text = _UNDERSCORE_COLON.sub(": ", text.translate(_COLON_LOOKALIKES))
    return _WIDE_GAP.sub(" - ", text)


def _foreign_media(name: str, *, audio: bool) -> ForeignMedia | None:
    text = unicodedata.normalize("NFC", name)[:_MAX_LENGTH]
    if _VIDEO.search(text):
        return ForeignMedia.VIDEO
    if _COMIC.search(text.strip()):
        return ForeignMedia.COMIC
    if not audio and _EBOOK.search(text):
        return ForeignMedia.EBOOK
    return None


def _normalize_scene(text: str) -> tuple[str, bool]:
    """Turn ``Author_Name-Title-TAG-GROUP`` into ``Author Name - Title - TAG - GROUP``."""
    if any(char.isspace() for char in text) or not re.search(r"[._]", text):
        return text, False
    segments = []
    # "Arden.1-3" is a range, not a separator.
    for segment in re.split(r"(?<!\d)-|-(?!\d)", text):
        tokens = [token for token in re.split(r"[._]+", segment) if token]
        # "J.K.Rowling" keeps its initials: single capitals get their dot back.
        tokens = [f"{token}." if len(token) == 1 and token.isupper() else token for token in tokens]
        if tokens:
            segments.append(" ".join(tokens))
    return " - ".join(segments), True


def _take_everywhere(text: str, fields: _Fields) -> str:
    asin = _ASIN.search(text)
    if asin:
        fields.asin = asin.group(0)
        text = _ASIN.sub(_TAKEN_SPACED, text)

    if _UNABRIDGED.search(text):
        fields.abridged = False
        text = _UNABRIDGED.sub(_TAKEN_SPACED, text)
    if _ABRIDGED_READING.search(text):
        fields.abridged = fields.abridged if fields.abridged is not None else True
        fields.edition_kind = EditionKind.READING
        text = _ABRIDGED_READING.sub(_TAKEN_SPACED, text)
    if _ABRIDGED.search(text):
        fields.abridged = fields.abridged if fields.abridged is not None else True
        text = _ABRIDGED.sub(_TAKEN_SPACED, text)

    for bitrate in _BITRATE.finditer(text):
        value = int(bitrate.group(1))
        if 16 <= value <= 640 and fields.bitrate_kbps is None:
            fields.bitrate_kbps = value
    text = _BITRATE.sub(_TAKEN_SPACED, text)

    audio_format = _FORMAT.search(text)
    if audio_format:
        if fields.format is None:
            fields.format = AudioFormat(audio_format.group(1).lower())
        text = _FORMAT.sub(_TAKEN_SPACED, text)
    return text


def _take_narrators(text: str, fields: _Fields) -> str:
    match = _NARRATOR.search(text)
    if match:
        names = _strip_trailing_tags(match.group("names"), fields, lenient=True, keep_one=False)
    else:
        match = _READS.search(text)
        if not match:
            return text
        names = match.group("names")
    fields.narrators = _split_names(names)
    return text[: match.start()] + _TAKEN_SPACED + text[match.end() :]


def _take_group(match: re.Match[str], fields: _Fields) -> str:
    """Handle one bracket group. Returns what stays in the name."""
    square, curly, round_ = match.groups()
    content = square if square is not None else curly if curly is not None else round_
    content = re.sub(r"(?i)\baudio[ -]drama\b", "audiodrama", content)
    stripped = content.strip()

    if curly is None:
        series = _SERIES_IN_GROUP.fullmatch(stripped) or _plain_series(stripped)
        if series:
            _set_series(fields, series.group("series"), series.group("position"))
            return " "
    if square is not None and re.fullmatch(r"\d{1,3}", stripped):
        # "Series [01] Title" or "[01] Title": the number separates like a dash.
        return f" - {stripped} - "

    tokens = [token.strip(_EDGE_CHARS + ".") for token in _TOKEN_SPLIT.split(content)]
    tokens = [token for token in tokens if token]
    tags = [_classify(token, lenient=True) for token in tokens]
    recognised = [tag for tag in tags if tag is not None]

    # Square and curly brackets never belong to a title. Parentheses do, unless the parser
    # understood at least a part of them.
    if round_ is not None and tokens and not recognised:
        return match.group(0)
    for tag in recognised:
        fields.apply(tag)
    return " "


def _plain_series(text: str) -> re.Match[str] | None:
    match = _SERIES_PLAIN.fullmatch(text)
    if match is None:
        return None
    words = match.group("series").split()
    # "Beyond the Old Rangers, Book 1" names the position only, see _TRAILING_BOOK.
    if _NOT_A_SERIES.fullmatch(words[0]) or _NOT_A_SERIES.fullmatch(words[-1]):
        return None
    return match


def _classify(token: str, *, lenient: bool) -> _Tag | None:
    """Tell whether a single word is a tag.

    ``lenient`` is for places where nearly everything is a tag (inside brackets, scene names).
    Elsewhere only spellings count that are unlikely to be part of a title.
    """
    lower = token.lower()
    if token == _TAKEN:
        return ("noise", None)
    if _YEAR.fullmatch(token):
        return ("year", int(token))
    if token in _TWO_LETTER_LANGUAGES:
        return ("language", _TWO_LETTER_LANGUAGES[token])
    # Three-letter codes must be upper case everywhere: "Dan" and "Fin" are also names.
    if lower in _LANGUAGE_CODES and token.isupper():
        return ("language", _LANGUAGE_CODES[lower])
    if lower in _LANGUAGE_WORDS and (lenient or token.isupper()):
        return ("language", _LANGUAGE_WORDS[lower])
    if lower in _AUDIO_DRAMA_WORDS or (lenient and lower in _LENIENT_AUDIO_DRAMA_WORDS):
        return ("kind", EditionKind.AUDIO_DRAMA)
    if lower in _READING_WORDS and lenient:
        return ("kind", EditionKind.READING)
    if lower in _LENIENT_FORMATS and (lenient or token.isupper()):
        return ("format", _LENIENT_FORMATS[lower])
    if lower in _NOISE_WORDS:
        return ("noise", None)
    if lenient and (lower in _LENIENT_NOISE_WORDS or _LENIENT_NOISE.fullmatch(lower)):
        return ("noise", None)
    return None


def _strip_trailing_tags(text: str, fields: _Fields, *, lenient: bool, keep_one: bool) -> str:
    """Remove tags from the end of ``text``. With ``keep_one`` the last word always stays."""
    tokens = text.split()
    while len(tokens) > (1 if keep_one else 0):
        token = tokens[-1].strip(_EDGE_CHARS + ".")
        if token:
            tag = _classify(token, lenient=lenient)
            if tag is None:
                break
            fields.apply(tag)
        tokens.pop()
    return " ".join(tokens)


def _drop_tag_parts(parts: list[str], fields: _Fields, *, scene: bool) -> list[str]:
    """Remove trailing parts that only hold tags, and tags at the end of the last real part."""
    parts = list(parts)

    def tags_of(part: str) -> list[_Tag] | None:
        tags = [_classify(token.strip(_EDGE_CHARS + "."), lenient=scene) for token in part.split()]
        return None if any(tag is None for tag in tags) else [tag for tag in tags if tag]

    # "Series-233_Title-320": a bare number at the end of a scene name is the bitrate.
    if scene and len(parts) >= 2 and parts[-1] in _SCENE_BITRATES:
        fields.bitrate_kbps = fields.bitrate_kbps or int(parts[-1])
        parts.pop()

    # Scene names end with the release group. It only counts as one if tags come before it,
    # otherwise "Author-Series_08-Title" would lose its title.
    if scene and len(parts) >= 3 and len(parts[-1].split()) == 1:
        before = parts[-2].split()
        if before and _classify(before[-1], lenient=True) is not None:
            parts.pop()

    while len(parts) > 1:
        tags = tags_of(parts[-1])
        if tags is None:
            break
        # "George Orwell - 1984": a lone year right after the author is the title.
        if len(parts) == 2 and _YEAR.fullmatch(parts[-1]):
            break
        for tag in tags:
            fields.apply(tag)
        parts.pop()

    if parts:
        parts[-1] = _strip_trailing_tags(parts[-1], fields, lenient=scene, keep_one=True)
    return [part for part in parts if part.replace(_TAKEN, "").strip()]


def _is_author_suffix(match: re.Match[str], *, has_dash: bool) -> bool:
    """Decide whether ``... by X`` names the author or is part of a title ("Death by ...")."""
    author = match.group("author")
    if any(char.isdigit() for char in author) or _DASH_SPLIT.search(author):
        return False
    # "Author - Death by Drowning": with a dash in front, a single word is no author.
    return not (has_dash and len(author.split()) == 1)


def _take_parts(parts: list[str], fields: _Fields, *, scene: bool) -> None:
    cleaned = [part for part in (_clean(part) for part in parts) if part]
    if not cleaned:
        return
    if len(cleaned) == 1:
        _take_single(cleaned[0], fields, scene=scene)
    elif len(cleaned) == 2:
        _take_pair(cleaned[0], cleaned[1], fields)
    else:
        _take_many(cleaned, fields)
    fields.title = _refine_title(fields.title, fields)


def _take_single(text: str, fields: _Fields, *, scene: bool) -> None:
    if scene:
        # "Jonas.Falk.Halcyon": scene names without dashes start with the author.
        tokens = text.split()
        length = _scene_author_length(tokens)
        if len(tokens) > length and _looks_like_name(" ".join(tokens[:length])):
            fields.authors = (" ".join(tokens[:length]),)
            text = " ".join(tokens[length:])

    middle = _ZERO_PADDED_MIDDLE.fullmatch(text)
    leading = _LEADING_POSITION.fullmatch(text)
    if middle:
        _set_series(fields, middle.group("series"), middle.group("position"))
        text = middle.group("title")
    elif leading:
        _set_series(fields, None, leading.group("position"))
        text = leading.group("title")
    fields.title = _clean(text)


def _take_pair(left: str, right: str, fields: _Fields) -> None:
    if left.isdigit() and len(left) <= 3:
        # "[01] Bent Honor": a bare number in front is the position.
        _set_series(fields, None, left)
        fields.title = right
        return
    leading = _LEADING_POSITION.fullmatch(left)
    if leading:
        # "5 Pale Harbors - Song of Seven": position, title, series.
        _set_series(fields, right, leading.group("position"))
        fields.title = _clean(leading.group("title"))
        return

    left_name, right_name = _looks_like_name(left), _looks_like_name(right)
    if left_name or right_name:
        author, title = (right, left) if right_name and not left_name else (left, right)
        fields.authors = _split_authors(author)
        fields.title = title
        series = _plain_series(title)
        if series:
            _set_series(fields, series.group("series"), series.group("position"))
        return

    position = _POSITION_ONLY.fullmatch(right)
    right_series = _plain_series(right)
    left_series = _plain_series(left)
    numbered = _NUMBERED_TITLE.fullmatch(right)
    if position and not _YEAR.fullmatch(right):
        fields.title = left
        _set_series(fields, None, position.group("position"))
    elif right_series:
        # "Das stille Haus - Die vier 78": title, then series with its number.
        fields.title = left
        _set_series(fields, right_series.group("series"), right_series.group("position"))
    elif left_series:
        # "The Warden 2 - Die Stunde der Vergeltung"
        _set_series(fields, left_series.group("series"), left_series.group("position"))
        fields.title = right
    elif numbered:
        # "Die vier Spürnasen - 233 Die Stunde der Nebel"
        _set_series(fields, left, numbered.group("position"))
        fields.title = _clean(numbered.group("title"))
    else:
        # Neither side is a name: it is unclear which part is the title.
        fields.title = f"{left} - {right}"


def _take_many(parts: list[str], fields: _Fields) -> None:
    for index in range(1, len(parts) - 1):
        position = _POSITION_ONLY.fullmatch(parts[index])
        if position is None:
            continue
        if index == 1:
            # "Series - 200 - Title", common for audio drama series. There is no author.
            _set_series(fields, parts[0], position.group("position"))
        else:
            # "Author - Series - Band 02 - Title"
            fields.authors = _split_authors(parts[0])
            _set_series(fields, " - ".join(parts[1:index]), position.group("position"))
        fields.title = _clean(" - ".join(parts[index + 1 :]))
        return

    series = _SERIES_PART.fullmatch(parts[1])
    numbered = _NUMBERED_TITLE.fullmatch(parts[2]) if len(parts) == 3 else None
    if series:
        fields.authors = _split_authors(parts[0])
        _set_series(fields, series.group("series"), series.group("position"))
        fields.title = _clean(" - ".join(parts[2:]))
    elif numbered:
        # "Author - Series - 5.4 Title"
        fields.authors = _split_authors(parts[0])
        _set_series(fields, parts[1], numbered.group("position"))
        fields.title = _clean(numbered.group("title"))
    elif not _looks_like_name(parts[0]) and _looks_like_name(parts[-1]):
        # "Title - Subtitle - Author"
        fields.authors = _split_authors(parts[-1])
        fields.title = _clean(" - ".join(parts[:-1]))
    else:
        fields.authors = _split_authors(parts[0])
        fields.title = _clean(" - ".join(parts[1:]))


def _refine_title(title: str | None, fields: _Fields) -> str | None:
    """Read a series that is written into the title itself."""
    if title is None or fields.series_position is not None:
        return title
    for pattern in (_COLON_SERIES_BOOK, _COLON_SERIES_NUMBER, _SERIES_HASH_TITLE):
        match = pattern.fullmatch(title)
        if match:
            _set_series(fields, match.group("series"), match.group("position"))
            return _clean(match.group("title"))
    trailing = _TRAILING_BOOK.fullmatch(title)
    if trailing:
        # "Beyond the Old Rangers, Book 1": the position is clear, the series is not.
        _set_series(fields, None, trailing.group("position"))
        return _clean(trailing.group("title"))
    return title


def _set_series(fields: _Fields, series: str | None, position: str) -> None:
    if fields.series_position is not None:
        return
    fields.series = _clean(series) if series else None
    whole, _, fraction = position.replace(",", ".").partition(".")
    fields.series_position = f"{int(whole)}.{fraction}" if fraction else str(int(whole))


def _scene_author_length(tokens: list[str]) -> int:
    """How many tokens a name at the start takes: initials plus one word, else two words."""
    initials = 0
    while initials < min(len(tokens), 3) and _INITIAL.fullmatch(tokens[initials]):
        initials += 1
    return initials + 1 if initials else 2


def _looks_like_name(text: str) -> bool:
    """Whether ``text`` can be one or more person names (``Sarah J. Maas, Neil Gaiman``)."""
    names = _split_authors(text)
    return bool(names) and all(_is_person(name) for name in names)


def _is_person(name: str) -> bool:
    tokens = name.split()
    if not 2 <= len(tokens) <= 5:
        return False
    words = 0
    for token in tokens:
        lower = token.lower()
        if lower in _NAME_PARTICLES:
            continue
        if lower in _TITLE_WORDS:
            return False
        if _INITIAL.fullmatch(token):
            continue
        possessive = lower.endswith(("'s", "\u2019s"))
        shouting = len(token) > 2 and token.isupper()
        if possessive or shouting or not _NAME_WORD.fullmatch(token):
            return False
        words += 1
    return words >= 1


def _split_authors(text: str) -> tuple[str, ...]:
    """Like ``_split_names``, but understands ``Last, First``."""
    last_first = _LAST_FIRST.fullmatch(text.strip())
    if last_first:
        return (f"{last_first.group('first')} {last_first.group('last')}",)
    return _split_names(text)


def _split_names(text: str) -> tuple[str, ...]:
    names = (_clean(name) for name in _NAME_SPLIT.split(text))
    return tuple(name for name in names if name)


def _clean(text: str) -> str | None:
    cleaned = re.sub(r"\s+", " ", text.replace(_TAKEN, " ")).strip(_EDGE_CHARS)
    cleaned = re.sub(r"\s+([,;:])", r"\1", cleaned)
    return cleaned or None
