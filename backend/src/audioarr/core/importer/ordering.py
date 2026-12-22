"""Play order of the audio files of one download.

Two sources of numbers are compared, like Audiobookshelf does it:

- file and folder names: "CD2/03 - ...", "Teil 3 von 12", "Kapitel 07", "Titel - 012"
- tags: track ("3/12") and disc ("2/2")

Names win if they number every file uniquely, the tags are the fallback. If both are complete
and disagree, that is a problem: Audiobookshelf would follow the tags, AudioARR the names, and
nobody knows which is right. Gaps ("Teil 4" missing) are reported as missing parts.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from audioarr.core.importer.models import ImportProblem, OrderSource, ProblemCode

# "CD1", "CD 02", "Disc 3", "Disk-1", "Teil 2", "Part 2", optionally followed by more text
# ("CD 1 - Der Anfang"). Long books come in two halves: "Teil 1" and "Teil 2" are discs.
_DISC_FOLDER = re.compile(
    r"^(?:cd|dis[ck]|dvd|teil|part)\s*[-_.]?\s*(\d{1,3})(?!\d)", re.IGNORECASE
)
_DISC_IN_NAME = re.compile(r"\b(?:cd|dis[ck])\s*[-_.]?\s*(\d{1,3})(?!\d)", re.IGNORECASE)
# "3 von 12", "3 of 12", "3/12", "(03-12)" is not matched on purpose (too ambiguous).
_OF_TOTAL = re.compile(r"(?<!\d)(\d{1,4})\s*(?:von|of|/)\s*(\d{1,4})(?!\d)", re.IGNORECASE)
# "1-01 Title": disc and track in front.
_DISC_TRACK = re.compile(r"^\s*(\d{1,2})[-.](\d{2,3})(?!\d)")
_KEYWORD_NUMBER = re.compile(
    r"\b(?:teil|part|track|kapitel|chapter|folge|episode|abschnitt|titel)\s*[-_.#]?\s*(\d{1,4})(?!\d)",
    re.IGNORECASE,
)
_LEADING_NUMBER = re.compile(r"^[\s#(\[]*(\d{1,4})(?!\d)")
_TRAILING_NUMBER = re.compile(r"(?<!\d)(\d{1,4})[\s)\]]*$")
_ANY_NUMBER = re.compile(r"(?<!\d)(\d{1,4})(?!\d)")
_TAG_NUMBER = re.compile(r"^\s*(\d{1,4})\s*(?:/\s*(\d{1,4}))?")
_DIGITS = re.compile(r"(\d+)")


@dataclass(frozen=True)
class OrderItem:
    rel_path: str
    """Relative to the source folder, with forward slashes."""
    tags: Mapping[str, str] = field(default_factory=dict)
    """Lower-case keys as ``ffprobe.parse_probe_output`` returns them."""


@dataclass
class OrderResult:
    order: list[int]
    """Indices into the input, in play order."""
    disc: list[int | None]
    """Per input item: disc or folder number used for the order."""
    track: list[int | None]
    """Per input item: number used for the order."""
    source: OrderSource
    problems: list[ImportProblem] = field(default_factory=list)
    warnings: list[ImportProblem] = field(default_factory=list)


@dataclass(frozen=True)
class _Numbers:
    keys: list[tuple[int, int]] | None
    """(disc, number) per item, ``None`` if not every item has a unique one."""
    totals: list[int | None]


def natural_key(text: str) -> list[tuple[int, int | str]]:
    """Sort key that puts "2 - ..." before "10 - ..."."""
    return [
        (0, int(part)) if part.isdigit() else (1, part.casefold())
        for part in _DIGITS.split(text)
        if part
    ]


def order_audio_files(items: Sequence[OrderItem]) -> OrderResult:
    count = len(items)
    if count == 0:
        return OrderResult(order=[], disc=[], track=[], source=OrderSource.SINGLE)
    if count == 1:
        return OrderResult(order=[0], disc=[None], track=[None], source=OrderSource.SINGLE)

    problems: list[ImportProblem] = []
    warnings: list[ImportProblem] = []
    folder_disc = _folder_discs(items, problems)
    by_name = _numbers_from_names(items, folder_disc)
    by_tags = _numbers_from_tags(items, folder_disc)
    natural = sorted(range(count), key=lambda index: natural_key(items[index].rel_path))

    if by_name.keys is not None:
        keys, totals, source = by_name.keys, by_name.totals, OrderSource.FILE_NAMES
        if by_tags.keys is not None and _sorted_by(by_tags.keys) != _sorted_by(by_name.keys):
            problems.append(
                ImportProblem(
                    code=ProblemCode.ORDER_CONFLICT,
                    detail="track tags give a different order than the file names",
                )
            )
    elif by_tags.keys is not None:
        keys, totals, source = by_tags.keys, by_tags.totals, OrderSource.TAGS
    else:
        problems.append(
            ImportProblem(
                code=ProblemCode.ORDER_UNCLEAR,
                detail="neither file names nor track tags number every file",
            )
        )
        return OrderResult(
            order=natural,
            disc=list(folder_disc),
            track=[None] * count,
            source=OrderSource.NATURAL,
            problems=problems,
            warnings=warnings,
        )

    missing = _missing_parts(keys, totals)
    if missing:
        problems.append(ImportProblem(code=ProblemCode.MISSING_PARTS, detail=missing))
    return OrderResult(
        order=_sorted_by(keys),
        disc=[key[0] or None for key in keys],
        track=[key[1] for key in keys],
        source=source,
        problems=problems,
        warnings=warnings,
    )


def _sorted_by(keys: list[tuple[int, int]]) -> list[int]:
    return sorted(range(len(keys)), key=lambda index: keys[index])


def _folder_discs(items: Sequence[OrderItem], problems: list[ImportProblem]) -> list[int | None]:
    """Disc number per item from its folder. Folders that are no disc folders get their rank."""
    folders = sorted({str(PurePosixPath(item.rel_path).parent) for item in items}, key=natural_key)
    folders = ["" if folder == "." else folder for folder in folders]
    if folders == [""]:
        return [None] * len(items)

    numbers: dict[str, int] = {}
    unusual: list[str] = []
    for rank, folder in enumerate(folders, start=1):
        if folder == "":
            numbers[folder] = 0
            continue
        match = _DISC_FOLDER.match(PurePosixPath(folder).name)
        if match:
            numbers[folder] = int(match.group(1))
        else:
            numbers[folder] = rank
            unusual.append(folder)
    if unusual or len(set(numbers.values())) != len(numbers):
        problems.append(
            ImportProblem(
                code=ProblemCode.NESTED_FOLDERS,
                detail=", ".join(unusual or folders),
            )
        )
        # Fall back to the natural order of the folders, which is unique.
        numbers = {folder: rank for rank, folder in enumerate(folders)}

    discs: list[int | None] = []
    for item in items:
        folder = str(PurePosixPath(item.rel_path).parent)
        discs.append(numbers["" if folder == "." else folder])
    return discs


def _numbers_from_names(items: Sequence[OrderItem], folder_disc: list[int | None]) -> _Numbers:
    stems: list[str] = []
    discs: list[int | None] = []
    totals: list[int | None] = []
    for item in items:
        stem = PurePosixPath(item.rel_path).stem
        total_match = _OF_TOTAL.search(stem)
        totals.append(int(total_match.group(2)) if total_match else None)
        disc_match = _DISC_IN_NAME.search(stem)
        discs.append(int(disc_match.group(1)) if disc_match else None)
        if disc_match:
            stem = stem[: disc_match.start()] + " " + stem[disc_match.end() :]
        stems.append(stem)

    # Text that all names share ("Stadt des Verderbens - ") is no number source. Removing it
    # keeps digits in the title ("Harry Potter 1 - Teil 07") out of the way.
    prefix, suffix = _common_affixes(stems)
    numbers: list[int | None] = []
    for index, stem in enumerate(stems):
        rest = stem[len(prefix) : len(stem) - len(suffix)] if len(stem) > len(prefix) else stem
        number, disc = _number_in(rest)
        if disc is not None and discs[index] is None:
            discs[index] = disc
        numbers.append(number)

    keys: list[tuple[int, int]] = []
    for index, number in enumerate(numbers):
        if number is None:
            return _Numbers(keys=None, totals=totals)
        disc = folder_disc[index] if folder_disc[index] is not None else discs[index]
        keys.append((disc or 0, number))
    if len(set(keys)) != len(keys):
        return _Numbers(keys=None, totals=totals)
    return _Numbers(keys=keys, totals=totals)


def _number_in(text: str) -> tuple[int | None, int | None]:
    """The number of a part inside the varying part of a file name, and a disc if given."""
    match = _OF_TOTAL.search(text)
    if match:
        return int(match.group(1)), None
    match = _DISC_TRACK.match(text)
    if match:
        return int(match.group(2)), int(match.group(1))
    for pattern in (_KEYWORD_NUMBER, _LEADING_NUMBER, _TRAILING_NUMBER, _ANY_NUMBER):
        found = pattern.search(text)
        if found:
            return int(found.group(1)), None
    return None, None


def _common_affixes(stems: list[str]) -> tuple[str, str]:
    """Longest common prefix and suffix, cut back so that no number is split."""
    if len(stems) < 2:
        return "", ""
    first, last = min(stems), max(stems)
    length = 0
    while length < min(len(first), len(last)) and first[length] == last[length]:
        length += 1
    prefix = first[:length]
    while prefix and prefix[-1].isdigit():
        prefix = prefix[:-1]

    reversed_stems = [stem[::-1] for stem in stems]
    first, last = min(reversed_stems), max(reversed_stems)
    length = 0
    while length < min(len(first), len(last)) and first[length] == last[length]:
        length += 1
    suffix = first[:length][::-1]
    while suffix and suffix[0].isdigit():
        suffix = suffix[1:]
    # Prefix and suffix must not overlap in the shortest name.
    shortest = min(len(stem) for stem in stems)
    if len(prefix) + len(suffix) > shortest:
        suffix = suffix[len(prefix) + len(suffix) - shortest :].lstrip("0123456789")
    return prefix, suffix


def _numbers_from_tags(items: Sequence[OrderItem], folder_disc: list[int | None]) -> _Numbers:
    keys: list[tuple[int, int]] = []
    totals: list[int | None] = []
    complete = True
    for index, item in enumerate(items):
        track, total = _tag_number(item.tags, ("track", "tracknumber", "trck"))
        tag_disc, _ = _tag_number(item.tags, ("disc", "discnumber", "tpos"))
        if total is None:
            total_text = item.tags.get("tracktotal") or item.tags.get("totaltracks")
            total = int(total_text) if total_text and total_text.isdigit() else None
        totals.append(total)
        if track is None:
            complete = False
            continue
        disc = folder_disc[index] if folder_disc[index] is not None else tag_disc
        keys.append((disc or 0, track))
    if not complete or len(set(keys)) != len(keys):
        return _Numbers(keys=None, totals=totals)
    return _Numbers(keys=keys, totals=totals)


def _tag_number(tags: Mapping[str, str], names: tuple[str, ...]) -> tuple[int | None, int | None]:
    for name in names:
        value = tags.get(name)
        if value:
            match = _TAG_NUMBER.match(value)
            if match:
                total = int(match.group(2)) if match.group(2) else None
                return int(match.group(1)), total
    return None, None


def _missing_parts(keys: list[tuple[int, int]], totals: list[int | None]) -> str:
    """Describe gaps in the numbering, empty if there are none.

    Releases number either per disc (CD1: 1-10, CD2: 1-10) or straight through (CD2: 11-20).
    If no number repeats across discs, the numbering is checked as a whole, otherwise per disc.
    """
    numbers = [number for _, number in keys]
    if len(set(numbers)) == len(numbers):
        known_totals = [total for total in totals if total]
        return _gaps(numbers, max(known_totals, default=0))

    per_disc: dict[int, list[int]] = {}
    total_per_disc: dict[int, int] = {}
    for (disc, number), total in zip(keys, totals, strict=True):
        per_disc.setdefault(disc, []).append(number)
        if total:
            total_per_disc[disc] = max(total_per_disc.get(disc, 0), total)
    gaps = []
    for disc in sorted(per_disc):
        missing = _gaps(per_disc[disc], total_per_disc.get(disc, 0))
        if missing:
            gaps.append(f"disc {disc}: {missing}")
    return "; ".join(gaps)


def _gaps(numbers: list[int], total: int) -> str:
    ordered = sorted(numbers)
    start = 0 if ordered[0] == 0 else 1
    missing = sorted(set(range(start, max(ordered[-1], total) + 1)) - set(ordered))
    label = ", ".join(str(number) for number in missing[:10])
    return label + (", ..." if len(missing) > 10 else "")
