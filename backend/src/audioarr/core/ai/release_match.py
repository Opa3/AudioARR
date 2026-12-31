"""Second opinion on the search hits of a wish (AP-101).

AudioARR downloads a hit on its own only when it is sure it is the wanted book (confidence from
0.9). Everything else waits for a pick by hand. Here the language model looks at the hits next
to the catalog entry and says, for each, whether it is the book and why, and which one it would
take. The person then picks through the normal "download" button; nothing is grabbed here.

The answer is checked against what was asked: judgements and the recommendation must name
releases that were sent, and a release the model itself calls another book is never
recommended.
"""

from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.ai.guard import Data
from audioarr.core.ai.service import AiAnswer, AiRequest, AiService
from audioarr.core.releases.scoring import WantedBook
from audioarr.core.search import (
    SearchError,
    load_wish,
    release_book_id,
    release_order,
    wanted_book,
)
from audioarr.core.types import EditionKind, Language
from audioarr.db.models import Release, Wish, WishVersion

FEATURE = "release_match"
MAX_RELEASES = 15

TASK = """\
A person wants the audiobook described in the <data kind="wanted_book"> element. The \
<data kind="release"> elements are search hits for it from a private tracker; their ref \
attribute is the release id. AudioARR's own matching was not sure about them.

For every release decide:
- match: "same_book" when it is this exact book (same work and, in a series, the same volume), \
"other_book" when it is a different book, another volume, a box set or a collection that is \
not what is wanted, and "unclear" when the material does not tell.
- fits_wish: whether it also fits the wish: the wanted language, unabridged unless only \
abridged editions exist, a reading or an audio drama as wanted.
- reason: one or two short sentences in German naming what decided it (title, author, volume \
number, language, narrator, length).

Keep in mind: German and English editions have different titles, series can be numbered \
differently per language, tracker names often contain the series name with a volume number, and \
the size and length hint at abridged editions or collections.

Then recommend at most one release to download, the one that is the same book and fits the \
wish best, or none when no release clearly is the book. Give a short summary in German."""


class ReleaseJudgement(AiAnswer):
    release_id: int
    match: Literal["same_book", "other_book", "unclear"]
    fits_wish: bool
    reason: str


class ReleaseAdviceAnswer(AiAnswer):
    """What the model has to answer."""

    recommended_release_id: int | None = None
    confidence: Literal["high", "medium", "low"]
    summary: str
    judgements: list[ReleaseJudgement] = Field(default_factory=list)


class ReleaseAdvice(BaseModel):
    """The checked answer, as the API returns it."""

    wish_id: int
    recommended_release_id: int | None
    confidence: Literal["high", "medium", "low"]
    summary: str
    judgements: list[ReleaseJudgement]
    release_ids: list[int]
    """The releases that were shown to the model, best first."""
    model: str
    call_id: int


class ReleaseAdviceError(Exception):
    """Nothing to ask about. The message is shown in the UI."""


async def advise_release(
    session: AsyncSession, ai: AiService, wish_id: int, *, actor: str = "system"
) -> ReleaseAdvice:
    wish = await load_wish(session, wish_id)
    if wish is None:
        raise ReleaseAdviceError(f"Wunsch {wish_id} gibt es nicht")
    try:
        wanted = wanted_book(wish)
    except SearchError as exc:
        raise ReleaseAdviceError(str(exc)) from exc
    # Hits for the same work in the fallback language are judged against that book, not this.
    releases = [
        release
        for release in sorted(
            await session.scalars(select(Release).where(Release.wish_id == wish_id)),
            key=release_order,
        )
        if not release.attributes.get("blocked") and release_book_id(release, wish) == wish.book_id
    ][:MAX_RELEASES]
    if not releases:
        raise ReleaseAdviceError("Es gibt noch keine Treffer, erst suchen")

    result = await ai.ask(
        AiRequest(
            feature=FEATURE,
            task=TASK,
            data=[
                Data("wanted_book", wanted_text(wanted, wish), ref=f"wish-{wish.id}"),
                *(
                    Data("release", release_text(release), ref=str(release.id))
                    for release in releases
                ),
            ],
            output=ReleaseAdviceAnswer,
            question="Judge every release and recommend at most one.",
            actor=actor,
            wish_id=wish.id,
            book_id=wish.book_id,
        )
    )
    return _checked(result.value, wish, releases, model=result.model, call_id=result.call_id)


def _checked(
    answer: ReleaseAdviceAnswer,
    wish: Wish,
    releases: list[Release],
    *,
    model: str,
    call_id: int,
) -> ReleaseAdvice:
    ids = [release.id for release in releases]
    judgements: dict[int, ReleaseJudgement] = {}
    for judgement in answer.judgements:
        if judgement.release_id in ids and judgement.release_id not in judgements:
            judgements[judgement.release_id] = judgement
    recommended = answer.recommended_release_id
    if recommended not in ids or (
        recommended in judgements and judgements[recommended].match == "other_book"
    ):
        recommended = None
    return ReleaseAdvice(
        wish_id=wish.id,
        recommended_release_id=recommended,
        confidence=answer.confidence if recommended is not None else "low",
        summary=answer.summary.strip(),
        judgements=[judgements[i] for i in ids if i in judgements],
        release_ids=ids,
        model=model,
        call_id=call_id,
    )


_LANGUAGES = {Language.DE: "German", Language.EN: "English"}
_KINDS = {EditionKind.READING: "reading", EditionKind.AUDIO_DRAMA: "audio drama"}


def wanted_text(wanted: WantedBook, wish: Wish) -> str:
    lines = [f"Title: {wanted.title}"]
    book = wish.book
    if book is not None and book.subtitle:
        lines.append(f"Subtitle: {book.subtitle}")
    if wanted.authors:
        lines.append(f"Authors: {', '.join(wanted.authors)}")
    if wanted.series:
        volume = f", volume {wanted.position}" if wanted.position else ""
        lines.append(f"Series: {wanted.series}{volume}")
    lines.append(f"Language of the book: {_LANGUAGES.get(wanted.language, wanted.language)}")
    lines.append(f"Wanted language: {_LANGUAGES.get(wish.language, wish.language)}")
    if wanted.narrators:
        lines.append(f"Narrators of known editions: {', '.join(sorted(wanted.narrators))}")
    if wanted.runtime_minutes:
        hours, minutes = divmod(wanted.runtime_minutes, 60)
        lines.append(f"Length of the unabridged edition: about {hours} h {minutes} min")
    if wanted.kind is not None:
        lines.append(f"Wanted kind: {_KINDS.get(wanted.kind, wanted.kind)}")
    profile = wish.quality_profile
    if wanted.version is not None:
        # Chosen with the request: goes before the profile.
        if wanted.version is WishVersion.ANY:
            lines.append("Wanted version: abridged is fine too, unabridged preferred")
        else:
            only = "abridged" if wanted.version is WishVersion.ABRIDGED else "unabridged"
            lines.append(f"Wanted version: only the {only} one")
    elif profile is not None:
        lines.append(
            "Abridged editions: "
            + ("allowed" if profile.allow_abridged else "not wanted")
            + ("; unabridged preferred" if profile.prefer_unabridged else "")
        )
    if wanted.wished_narrator:
        lines.append(f"Wanted narrator: {wanted.wished_narrator}")
    if wish.note:
        lines.append(f"Note of the person asking: {' '.join(wish.note.split())}")
    return "\n".join(lines)


def release_text(release: Release) -> str:
    attributes = release.attributes or {}
    lines = [f"Name: {release.title}"]
    facts = [
        f"size {_size(release.size_bytes)}" if release.size_bytes else None,
        f"format {release.audio_format.value}" if release.audio_format else None,
        f"{release.bitrate_kbps} kbit/s" if release.bitrate_kbps else None,
        f"language {release.language.value}" if release.language else None,
        {True: "abridged", False: "unabridged"}.get(release.abridged)
        if release.abridged is not None
        else None,
        _KINDS.get(release.kind) if release.kind else None,
        f"{release.seeders} seeders" if release.seeders is not None else None,
        f"files {attributes['files']}" if attributes.get("files") else None,
    ]
    known = [fact for fact in facts if fact]
    if known:
        lines.append("Facts: " + ", ".join(known))
    for key, label in (
        ("author", "Author on the tracker"),
        ("book_title", "Book title on the tracker"),
    ):
        if attributes.get(key):
            lines.append(f"{label}: {attributes[key]}")
    confidence = float(attributes.get("confidence", 0.0))
    lines.append(f"AudioARR's own match confidence: {confidence:.2f}")
    if release.rejections:
        lines.append("Rejected by the quality profile: " + "; ".join(release.rejections))
    return "\n".join(lines)


def _size(size_bytes: int) -> str:
    if size_bytes >= 1_000_000_000:
        return f"{size_bytes / 1_000_000_000:.1f} GB"
    return f"{size_bytes / 1_000_000:.0f} MB"
