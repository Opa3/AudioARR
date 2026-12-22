"""Folder and file names from the name templates, and keys to compare names.

Templates use plain placeholders like ``{author}/{series} ({language})/{position} - {title}``.
They are rendered by simple substitution, never with ``str.format`` (that would allow
attribute access from a template). Empty placeholders take their brackets and separators with
them: "{title} - {subtitle}" without subtitle becomes "Title".

Names keep umlauts. Characters that cause trouble in file systems or on Windows shares are
replaced, a leading dot is removed (Audiobookshelf ignores hidden folders) and names are cut to
a length every file system accepts.
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence

from audioarr.core.settings.schema import template_placeholders
from audioarr.core.types import Language

MAX_NAME_BYTES = 200
"""Below the usual 255 bytes, so that suffixes like " (2)" or an extension still fit."""

_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_EMPTY_BRACKETS = re.compile(r"\s*(?:\(\s*\)|\[\s*\]|\{\s*\})")
_EDGE_SEPARATORS = " \t-\u2013\u2014_,;:+&"
_REPEATED_SEPARATOR = re.compile(r"\s+([-\u2013\u2014])(?:\s+[-\u2013\u2014])+\s+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_WINDOWS_RESERVED = re.compile(r"^(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?$", re.IGNORECASE)
_KEY_SEPARATORS = re.compile(r"[\W_]+")
_POSITION = re.compile(r"^0*(\d+)(?:[.,](\d+))?$")
_TRANSLITERATION = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"})
_QUESTION_MARKS = re.compile(r"\?{3}")
""""Die drei ???": file systems on Windows do not allow "?", the series is spelled out."""

# "(German Edition)", "[German Edition]", "(Deutsche Ausgabe)": Audible's marks of a
# translation, not part of the name.
_EDITION_MARKER = re.compile(
    r"\s*[(\[]\s*(?:german|english|deutsche|englische|deutsch|englisch)\s+"
    r"(?:edition|ausgabe|fassung)\s*[)\]]",
    re.IGNORECASE,
)
# "Harry Potter - Gesprochen von Rufus Beck", "(gelesen von ...)", "narrated by ...".
_SPOKEN_BY = re.compile(
    r"\s*(?:[-\u2013\u2014:,]\s*|[(\[]\s*)(?:gesprochen|gelesen|narrated|read)\s+(?:von|by)\s+"
    r"[^()\[\]]+[)\]]?\s*$",
    re.IGNORECASE,
)
_LANGUAGE_SUFFIX = re.compile(
    r"\s*\((?:" + "|".join(language.value for language in Language) + r")\)\s*$",
    re.IGNORECASE,
)
_NARRATOR_SUFFIX = re.compile(r"\s*\{[^{}]*\}\s*$")
_TRAILING_GROUP = re.compile(r"\s*[(\[][^()\[\]]*[)\]]\s*$")
# "Title [B0EXAMPLE1]", "Title (B0EXAMPLE1)", "Title - B0EXAMPLE1": the catalog number of
# Audible (or the ISBN-10 some are) in a folder name. Brackets anywhere, a bare one only at the end.
_CATALOG_NUMBER = r"(?:B0[0-9A-Z]{8}|\d{9}[\dX])"
_ASIN_IN_NAME = re.compile(
    rf"\s*[(\[]\s*(?:asin\s*[:=]?\s*)?{_CATALOG_NUMBER}\s*[)\]]|(?:\s*[-\u2013\u2014_.:]\s*|\s+)B0[0-9A-Z]{{8}}\s*$",
    re.IGNORECASE,
)
_VOLUME_WORD = r"(?:book|band|buch|teil|vol\.?|volume|folge)"
_NUMBER = r"\d{1,4}(?:[.,]\d{1,2})?"
# "Harry Potter and the Philosopher's Stone, Book 1", "The Lost Hero (Book 1)".
_BOOK_SUFFIX = re.compile(
    rf"(?:\s*,\s*{_VOLUME_WORD}\s+{_NUMBER}|\s*[(\[]\s*{_VOLUME_WORD}\s+{_NUMBER}\s*[)\]])\s*$",
    re.IGNORECASE,
)
# "(Die Nebelgeborenen 1)", "(Heroes of Olympus Book 1)", "(Joe Hawke 4)": the series and the
# volume number at the end of a title.
_SERIES_SUFFIX = re.compile(
    rf"\s*[(\[](?P<name>[^()\[\]]*?\S)[\s,]*(?:{_VOLUME_WORD}\s*|#\s*)?{_NUMBER}\s*[)\]]\s*$",
    re.IGNORECASE,
)
# Where a title may start after the series: "Die Abenteuer des Apollo 1: ...",
# "Warriors: Omen of the Stars #2: ...", "Warrior Cats. In die Wildnis".
_TITLE_SEPARATOR = re.compile(r"\s*(?::|\.(?=\s)|\s[-\u2013\u2014])\s+")
_HEAD_NUMBER = re.compile(rf"(?:\s+{_VOLUME_WORD})?\s*#?\s*(?P<number>{_NUMBER})$", re.IGNORECASE)
_ARTICLES = frozenset({"the", "a", "an", "der", "die", "das"})
_SERIES_WORDS = frozenset({"series", "serie", "reihe", "saga"})
_PLACEHOLDER_PEOPLE = frozenset(
    {
        "n n",
        "nn",
        "unknown",
        "unbekannt",
        "anonymous",
        "anonym",
        "various",
        "various authors",
        "diverse",
        "verschiedene",
    }
)


def render(template: str, values: Mapping[str, str]) -> str:
    """Fill a template (one folder level or a file name) and clean up empty placeholders."""

    def substitute(match: re.Match[str]) -> str:
        return values.get(match.group(1), "")

    text = _PLACEHOLDER.sub(substitute, template)
    text = _EMPTY_BRACKETS.sub("", text)
    text = _REPEATED_SEPARATOR.sub(r" \1 ", text)
    text = " ".join(text.split())
    return text.strip(_EDGE_SEPARATORS)


def sanitize(name: str) -> str:
    """Make ``name`` safe as one folder or file name. Returns "" if nothing usable is left."""
    name = unicodedata.normalize("NFC", name)
    name = re.sub(r"[\t\n\r]+", " ", name)
    name = _CONTROL.sub("", name)
    name = re.sub(r"\s*:\s+", " - ", name)
    name = name.replace(":", "-")
    name = re.sub(r"\s+[/\\|]\s+", " - ", name)
    name = re.sub(r"[/\\|]", "-", name)
    name = name.replace('"', "'")
    name = _QUESTION_MARKS.sub("Fragezeichen", name)
    name = re.sub(r"[*?<>]", "", name)
    name = " ".join(name.split())
    name = name.strip(" .")
    if _WINDOWS_RESERVED.match(name):
        name += "_"
    return _truncate(name, MAX_NAME_BYTES).strip(" .")


def is_safe_name(name: str) -> bool:
    """One path part that cannot escape its folder and that Audiobookshelf does not ignore."""
    return bool(
        name
        and name not in {".", ".."}
        and not name.startswith(".")
        and "/" not in name
        and "\\" not in name
        and "\0" not in name
        and len(name.encode("utf-8")) <= 255
    )


def file_name(template: str, values: Mapping[str, str], suffix: str) -> str:
    """File name from a template, keeping ``suffix`` (".mp3"). Falls back to the title."""
    stem = sanitize(render(template, values)) or sanitize(values.get("title", "")) or "audio"
    return stem + suffix


def name_key(text: str) -> str:
    """Key under which two spellings of a name count as the same.

    Case, accents, punctuation and spacing do not matter, "ü" equals "ue":
    "J.R.R. Tolkien" == "J. R. R. Tolkien", "Müller" == "MUELLER", "Die drei ???" ==
    "Die drei Fragezeichen".
    """
    text = _QUESTION_MARKS.sub(" Fragezeichen ", text)
    text = unicodedata.normalize("NFKC", text).casefold().translate(_TRANSLITERATION)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(_KEY_SEPARATORS.sub(" ", text).split())


def person_key(text: str) -> tuple[str, ...]:
    """Key for a person that also matches "King, Stephen" with "Stephen King"."""
    return tuple(sorted(name_key(text).split()))


def same_person(left: str, right: str) -> bool:
    return bool(name_key(left)) and person_key(left) == person_key(right)


def split_people(text: str) -> list[str]:
    """Split a folder name like "Robert Jordan, Brandon Sanderson" into names."""
    parts = re.split(r"\s*(?:;|&|\+|\bund\b|\band\b)\s*", text)
    names: list[str] = []
    for part in parts:
        pieces = [piece.strip() for piece in part.split(",") if piece.strip()]
        # "King, Stephen" is one person, "Robert Jordan, Brandon Sanderson" are two.
        if len(pieces) == 2 and all(" " not in piece for piece in pieces):
            names.append(part.strip())
        else:
            names.extend(pieces)
    return [name for name in names if name]


def is_placeholder_person(name: str) -> bool:
    """ "N.N.", "Unbekannt", "Various": an author entry that names nobody."""
    return name_key(name) in _PLACEHOLDER_PEOPLE


def strip_narrator(name: str) -> str:
    """A book folder or title without the narrator in curly braces ("Title {Jim Dale}")."""
    stripped = _NARRATOR_SUFFIX.sub("", name)
    return stripped.strip() or name


def without_asin(name: str) -> str:
    """A folder name without the ASIN in it: "Morning on the Harvest [B0EXAMPLE1]" ->
    "Morning on the Harvest". A name that is nothing but an ASIN stays."""
    stripped = " ".join(_ASIN_IN_NAME.sub("", name).split())
    return stripped or name


def without_language_suffix(name: str) -> str:
    """ "Das Rad der Zeit (DE)" -> "Das Rad der Zeit"."""
    stripped = _LANGUAGE_SUFFIX.sub("", name)
    return stripped.strip() or name


def clean_series_name(name: str, authors: Sequence[str] = ()) -> str:
    """The name of a series without what Audible adds to it.

    "Throne of Glass (German Edition)" -> "Throne of Glass", "Harry Potter - Gesprochen von
    Rufus Beck" -> "Harry Potter", "Warriors (Hunter)" -> "Warriors" (the author's surname).
    Marks of another edition such as "(gekürzt)" stay: such a series is kept apart.
    """
    text = _EDITION_MARKER.sub("", name)
    text = _SPOKEN_BY.sub("", text)
    match = _TRAILING_GROUP.search(text)
    if match and authors:
        inside = name_key(match.group().strip(" ()[]"))
        surnames = {name_key(author).split()[-1] for author in authors if name_key(author)}
        if inside and (inside in surnames or any(same_person(inside, a) for a in authors)):
            text = text[: match.start()]
    text = " ".join(text.split()).strip(_EDGE_SEPARATORS)
    return text or name


def series_key(name: str) -> str:
    """Key under which two names of a series count as the same series.

    Besides spelling (``name_key``), the language suffix, Audible's edition marks, a trailing
    "Series" or "Reihe", a leading article and "&" for "and" do not matter:
    "The Heroes of Olympus (EN)" == "Heroes Of Olympus", "Percy Jackson & the Olympians" ==
    "Percy Jackson and the Olympians".
    """
    text = without_language_suffix(clean_series_name(name)).replace("&", " and ")
    words = ["and" if word == "und" else word for word in name_key(text).split()]
    if len(words) > 1 and words[-1] in _SERIES_WORDS:
        words = words[:-1]
    if len(words) > 1 and words[0] in _ARTICLES:
        words = words[1:]
    return " ".join(words)


def clean_title(title: str, series: str | None = None) -> str:
    """A title without what Audible adds to it, for folder names.

    Removes edition marks ("(German edition)"), "- Gesprochen von ...", the volume at the end
    (", Book 1", "(Die Nebelgeborenen 1)") and the series with its number in front
    ("Die Abenteuer des Apollo 1: Das verborgene Orakel" -> "Das verborgene Orakel").
    """
    text = _EDITION_MARKER.sub("", title)
    text = _SPOKEN_BY.sub("", text)
    text = _BOOK_SUFFIX.sub("", text)
    if series:
        wanted = series_key(series)
        match = _SERIES_SUFFIX.search(text)
        if match and wanted and series_key(match.group("name")) == wanted:
            text = text[: match.start()]
        text = _without_series_head(text, wanted)
    text = " ".join(text.split()).strip(_EDGE_SEPARATORS)
    return text or title


def _without_series_head(title: str, wanted: str) -> str:
    """``title`` without a leading series name and number before a separator.

    "Name #2: Title" is Audible's form and goes whatever the name; without "#" the name must
    be the series, and before a dash only together with a number.
    """
    if not wanted:
        return title
    # The longest head first: "Warriors: A Starless Clan #4: Thunder" -> "Thunder".
    for separator in reversed(list(_TITLE_SEPARATOR.finditer(title))):
        head, rest = title[: separator.start()], title[separator.end() :]
        number = _HEAD_NUMBER.search(head)
        name = head[: number.start()] if number else head
        dash = separator.group().strip()[:1] in "-\u2013\u2014"
        hashed = number is not None and "#" in number.group()
        if not rest.strip() or (dash and not number):
            continue
        if hashed or _same_series(name, wanted):
            return rest
    # "Warriors Omen of the Stars #2 Fading Echoes": the number without a separator.
    match = _HASH_HEAD.match(title)
    if match and _same_series(match.group("name"), wanted):
        return match.group("rest")
    return title


_HASH_HEAD = re.compile(rf"^(?P<name>.*?\S)\s*#\s*{_NUMBER}\s+(?P<rest>\S.*)$")


def _same_series(name: str, wanted: str) -> bool:
    """``name`` names the series of key ``wanted``, also when one adds a word in front:
    "Warriors: Dawn of the Clans" and "Dawn of the Clans", "Warriors Power of Three" and
    "Warriors: The Power of Three"."""
    one = [word for word in series_key(name).split() if word not in _ARTICLES]
    other = [word for word in wanted.split() if word not in _ARTICLES]
    if not one or not other:
        return False
    if one == other:
        return True
    shorter, longer = sorted((one, other), key=len)
    if len(shorter) < 2:
        return False
    return longer[-len(shorter) :] == shorter or longer[: len(shorter)] == shorter


def title_core(title: str, series: str | None = None) -> str:
    """The part of a title that tells two books apart, for comparing folder names.

    Without the narrator, additions in brackets at the end ("(10th Anniversary Recording)"),
    a leading article and the series name in front: "Die drei ??? und der Super-Papagei" and
    "und der Super-Papagei" are the same title in the series "Die drei ???".
    """
    text = clean_title(strip_narrator(title), series)
    while (match := _TRAILING_GROUP.search(text)) and match.start() > 0:
        text = text[: match.start()]
    key = name_key(text)
    if series:
        prefix = name_key(without_language_suffix(clean_series_name(series)))
        if prefix and key.startswith(prefix + " "):
            key = key[len(prefix) + 1 :]
    words = key.split()
    if len(words) > 1 and words[0] in _ARTICLES:
        words = words[1:]
    return " ".join(words) or name_key(title)


def titles_match(left: str, right: str, series: str | None = None) -> bool:
    """Same title by ``title_core``, or one is the other without its subtitle, or without a
    longer front ("The Lightning Thief", "Percy Jackson and the Lightning Thief")."""
    one, other = title_core(left, series), title_core(right, series)
    if not one or not other:
        return False
    shorter, longer = sorted((one, other), key=len)
    return (
        one == other
        or longer.startswith(shorter + " ")
        or (len(shorter.split()) > 1 and longer.endswith(" " + shorter))
    )


_STOPWORDS = frozenset(
    name_key(word)
    for word in [
        *("der", "die", "das", "den", "dem", "des", "ein", "eine", "einer", "eines", "einem"),
        *("einen", "und", "oder", "von", "vom", "zu", "zum", "zur", "im", "in", "am", "an"),
        *("auf", "aus", "bei", "mit", "nach", "über", "unter", "für"),
        *("the", "a", "an", "and", "or", "of", "to", "in", "on", "at", "by", "for", "with"),
        "from",
    ]
)
_ASIN = re.compile(r"b0[0-9a-z]{8}")


def title_words(title: str, series: str | None = None) -> set[str]:
    """The words of a title that carry meaning: no articles, numbers or ASINs."""
    return {
        word
        for word in title_core(title, series).split()
        if len(word) > 1
        and word not in _STOPWORDS
        and not word.isdigit()
        and not _ASIN.fullmatch(word)
    }


def normalize_position(position: str | None) -> str | None:
    """Position in a series for comparisons: "01" == "1", "1,5" == "1.5"."""
    if position is None:
        return None
    text = position.strip()
    match = _POSITION.match(text)
    if not match:
        return text.casefold() or None
    whole, fraction = match.group(1), match.group(2)
    return f"{int(whole)}.{fraction}" if fraction else str(int(whole))


def format_position(position: str | None, width: int) -> str:
    """Position for a folder name, the whole part padded to ``width`` digits ("01", "1.5")."""
    if not position:
        return ""
    text = position.strip()
    match = _POSITION.match(text)
    if not match:
        return text
    whole = str(int(match.group(1))).zfill(width)
    return f"{whole}.{match.group(2)}" if match.group(2) else whole


def position_width(siblings: list[str], default: int = 2) -> int:
    """Follow the style of a series folder: "01 - ..." or "1 - ...". Without one ``default``.

    ``siblings`` are the names of the volume folders in the series folder.
    """
    padded = [len(name) - len(name.lstrip("0123456789")) for name in siblings if name[:1] == "0"]
    if padded:
        return max(padded)
    if any(name[:1].isdigit() and not name[1:2].isdigit() for name in siblings):
        return 1
    return default


def uses(template: str, placeholder: str) -> bool:
    return placeholder in template_placeholders(template)


def _truncate(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore")
