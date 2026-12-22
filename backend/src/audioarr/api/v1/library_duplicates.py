"""Books that lie in the library more than once (``core/library/duplicates.py``).

``GET /library/duplicates`` lists the groups, ``POST /library/duplicates/keep`` keeps all folders
of a group, and ``POST /library/duplicates/resolve`` keeps the chosen folders and puts the others
into the trash of the library. That is a rename inside the library folder: nothing is deleted, and
``POST /inventory/trash/{id}/restore`` brings a folder back.
"""

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from audioarr.api.deps import (
    AdaptersDep,
    CurrentUserDep,
    LibraryMoverDep,
    ListeningStatsDep,
    SessionDep,
    SettingsStoreDep,
)
from audioarr.connections import NotConfiguredError
from audioarr.core.history import record
from audioarr.core.library import trash
from audioarr.core.library.duplicates import (
    TRASH_REASON,
    DuplicateGroup,
    DuplicateMember,
    DuplicateReason,
    Listening,
    SuggestReason,
    blocked,
    find_duplicates,
    group_of,
    keep_all,
    show_again,
    stays_instead,
    suggest,
)
from audioarr.core.library.moves import MoveError
from audioarr.core.library.review import check_library
from audioarr.core.upgrades import upgrade_rules
from audioarr.core.wishes import resolve_profile
from audioarr.db.base import utcnow
from audioarr.db.models import AudioFormat, LibraryItem

router = APIRouter()

MAX_FOLDERS = 20
"""Folders of one decision. A group is a handful of folders at most."""

ListeningState = Literal["ok", "not_configured", "unavailable"]


class MemberOut(BaseModel):
    """One folder of a group."""

    library_item_id: int
    path: str
    book_id: int | None
    edition_id: int | None
    title: str
    authors: list[str]
    language: str | None
    series: str | None
    position: str | None
    narrators: list[str]
    abridged: bool | None
    kind: str | None
    """``reading`` or ``audio_drama``, if the folder is linked to an edition."""
    asin: str | None
    audio_format: AudioFormat | None
    bitrate_kbps: int | None
    file_count: int
    size_bytes: int | None
    duration_seconds: float | None
    managed: bool
    """Created by AudioARR, not part of the existing library."""
    added_at: datetime
    abs_item_id: str | None
    listeners: int | None
    """Audiobookshelf accounts that listened to this folder. ``None``: not known."""
    listened_seconds: float | None
    blocked: str | None
    """Why the folder cannot go to the trash right now."""


class GroupOut(BaseModel):
    key: str
    reasons: list[DuplicateReason]
    sure: bool
    """All folders are linked to the same book of the catalog. Everything else is a guess."""
    kept: bool
    """A person chose to keep all folders."""
    title: str
    authors: list[str]
    members: list[MemberOut]
    suggested_item_id: int | None
    """The folder that speaks for itself, if one does."""
    suggested_because: SuggestReason | None


class DuplicatesPage(BaseModel):
    groups: list[GroupOut]
    open: int
    """Groups that wait for a decision."""
    kept: int
    """Groups a person chose to keep."""
    listening: ListeningState
    """Whether Audiobookshelf told who listened to what."""


class KeepRequest(BaseModel):
    item_ids: list[int] = Field(min_length=2, max_length=MAX_FOLDERS)
    kept: bool = True
    """``False`` shows the folders as duplicates again."""


class ResolveRequest(BaseModel):
    keep_item_ids: list[int] = Field(min_length=1, max_length=MAX_FOLDERS)
    """The folders that stay: one, or several such as one per language."""
    trash_item_ids: list[int] = Field(min_length=1, max_length=MAX_FOLDERS)


class KeptOut(BaseModel):
    library_item_id: int
    path: str


class TrashedOut(BaseModel):
    library_item_id: int
    path: str
    trash_path: str


class FailedOut(BaseModel):
    library_item_id: int
    path: str
    error: str


class ResolveResult(BaseModel):
    kept: list[KeptOut]
    trashed: list[TrashedOut]
    failed: list[FailedOut]
    """Folders that stayed where they are, with the reason."""


async def _listening(
    cache: ListeningStatsDep, adapters: AdaptersDep, store: SettingsStoreDep
) -> tuple[dict[str, Listening] | None, ListeningState]:
    """Who listened to which Audiobookshelf item. Never an error because of Audiobookshelf."""
    try:
        snapshot = await cache.snapshot(
            lambda: adapters.library_accounts(store.current.audiobookshelf)
        )
    except NotConfiguredError:
        return None, "not_configured"
    if snapshot.error is not None:
        return None, "unavailable"
    seconds: dict[str, float] = {}
    listeners: dict[str, int] = {}
    for account in snapshot.accounts:
        for book in account.stats.books:
            if book.seconds > 0:
                seconds[book.library_item_id] = seconds.get(book.library_item_id, 0) + book.seconds
                listeners[book.library_item_id] = listeners.get(book.library_item_id, 0) + 1
    return (
        {item_id: Listening(listeners[item_id], seconds[item_id]) for item_id in seconds},
        "ok",
    )


def _member_out(
    member: DuplicateMember, listening: dict[str, Listening] | None, refused: dict[int, str]
) -> MemberOut:
    item = member.item
    heard = None
    if listening is not None and item.abs_item_id:
        heard = listening.get(item.abs_item_id, Listening())
    return MemberOut(
        library_item_id=item.id,
        path=item.path,
        book_id=item.book_id,
        edition_id=item.edition_id,
        title=member.title,
        authors=list(member.authors),
        language=member.language,
        series=member.series,
        position=member.position,
        narrators=list(member.narrators),
        abridged=member.abridged,
        kind=member.kind,
        asin=member.asin,
        audio_format=item.audio_format,
        bitrate_kbps=member.quality.bitrate_kbps,
        file_count=item.file_count,
        size_bytes=item.size_bytes,
        duration_seconds=item.duration_seconds,
        managed=item.managed,
        added_at=item.created_at,
        abs_item_id=item.abs_item_id,
        listeners=heard.listeners if heard is not None else None,
        listened_seconds=heard.seconds if heard is not None else None,
        blocked=refused.get(item.id),
    )


@router.get("")
async def list_duplicates(
    session: SessionDep,
    store: SettingsStoreDep,
    adapters: AdaptersDep,
    cache: ListeningStatsDep,
    kept: Annotated[bool, Query(description="The groups a person chose to keep")] = False,
) -> DuplicatesPage:
    """Folders of the library that hold the same book, in groups, by path.

    Works on what the last reading of the library found. Nothing here reads the disk.
    """
    open_groups = await find_duplicates(session)
    kept_groups = await find_duplicates(session, kept=True)
    shown = kept_groups if kept else open_groups
    listening, state = await _listening(cache, adapters, store)
    rules = upgrade_rules(await resolve_profile(session, None))
    refused = await blocked(
        session, [member.item.id for group in shown for member in group.members]
    )

    def group_out(group: DuplicateGroup) -> GroupOut:
        named = next((m for m in group.members if m.item.book_id is not None), group.members[0])
        suggestion = None if group.kept else suggest(group, listening, rules)
        return GroupOut(
            key=group.key,
            reasons=list(group.reasons),
            sure=group.sure,
            kept=group.kept,
            title=named.title,
            authors=list(named.authors),
            members=[_member_out(member, listening, refused) for member in group.members],
            suggested_item_id=suggestion[0] if suggestion else None,
            suggested_because=suggestion[1] if suggestion else None,
        )

    return DuplicatesPage(
        groups=[group_out(group) for group in shown],
        open=len(open_groups),
        kept=len(kept_groups),
        listening=state,
    )


async def _items(session: SessionDep, item_ids: list[int]) -> list[LibraryItem]:
    ids = list(dict.fromkeys(item_ids))
    rows = await session.scalars(
        select(LibraryItem).where(LibraryItem.id.in_(ids), LibraryItem.is_missing.is_(False))
    )
    found = {row.id: row for row in rows}
    missing = [item_id for item_id in ids if item_id not in found]
    if missing:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"Ordner {', '.join(str(item_id) for item_id in missing)} gibt es nicht (mehr)",
        )
    return [found[item_id] for item_id in ids]


NO_GROUP = "Diese Ordner gelten nicht (mehr) als dasselbe Buch. Bitte die Seite neu laden."


@router.post("/keep", status_code=status.HTTP_204_NO_CONTENT)
async def keep(body: KeepRequest, session: SessionDep, user: CurrentUserDep) -> None:
    """Keep all of these folders: they are no duplicates, or both are wanted.

    The group stays away until another folder joins it. With ``kept: false`` it is shown again.
    """
    items = await _items(session, body.item_ids)
    if len(items) < 2:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Mindestens zwei Ordner")
    if body.kept:
        if await group_of(session, [item.id for item in items]) is None:
            raise HTTPException(status.HTTP_409_CONFLICT, NO_GROUP)
        keep_all(items, by=user.name, now=utcnow())
    else:
        show_again(items)
    await session.commit()


@router.post("/resolve")
async def resolve(
    body: ResolveRequest,
    session: SessionDep,
    mover: LibraryMoverDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> ResolveResult:
    """Keep the chosen folders of a group and put the others into the trash of the library.

    Only folders that count as the same book as those that stay, and only while these are really
    there. Several folders that stay (one per language) are remembered as kept next to each
    other, so they are not shown as duplicates again. A rename inside the library folder, nothing
    is deleted: ``POST /inventory/trash/{id}/restore`` brings a folder back. A folder that cannot
    be moved (rights, another file system) stays and is listed under ``failed``.
    """
    if set(body.keep_item_ids) & set(body.trash_item_ids):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Ein Ordner, der bleibt, kann nicht zugleich in den Papierkorb",
        )
    keep_items = await _items(session, body.keep_item_ids)
    others = await _items(session, body.trash_item_ids)
    keep_ids = [item.id for item in keep_items]
    group = await group_of(session, [*keep_ids, *(item.id for item in others)])
    if group is None:
        raise HTTPException(status.HTTP_409_CONFLICT, NO_GROUP)
    refused = await blocked(session, [item.id for item in others])
    if refused:
        texts = [f"{item.path}: {refused[item.id]}" for item in others if item.id in refused]
        raise HTTPException(status.HTTP_409_CONFLICT, "; ".join(texts))

    settings = store.current.library
    root = Path(settings.root)
    folder_mode = int(settings.folder_mode, 8)
    result = ResolveResult(
        kept=[KeptOut(library_item_id=item.id, path=item.path) for item in keep_items],
        trashed=[],
        failed=[],
    )
    stays = ("es bleibt " if len(keep_items) == 1 else "es bleiben ") + ", ".join(
        item.path for item in keep_items
    )
    async with mover.lock:
        # The database knows the folders from the last reading; the disk has the last word.
        for item in keep_items:
            if not await asyncio.to_thread(_is_there, root, item.path):
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    f"Der Ordner, der bleiben soll, ist nicht mehr da: {item.path}. "
                    "Bitte die Bibliothek neu einlesen.",
                )
        if len(keep_items) > 1:
            keep_all(keep_items, by=user.name, now=utcnow())
        for item in others:
            try:
                target = await asyncio.to_thread(
                    trash.move_to_trash, root, item.path, folder_mode=folder_mode
                )
            except MoveError as exc:
                result.failed.append(
                    FailedOut(library_item_id=item.id, path=item.path, error=trash.describe(exc))
                )
                continue
            instead = stays_instead(group, item.id, keep_ids)
            item.is_missing = True
            item.detected = {
                **(item.detected or {}),
                "trashed": {
                    "path": target,
                    "at": utcnow().isoformat(),
                    "by": user.name,
                    "reason": TRASH_REASON,
                    "kept_item_id": instead,
                },
            }
            record(
                session,
                "library.duplicate_trashed",
                f"Doppelt, in den Papierkorb: {item.path} ({stays})",
                actor=f"user:{user.name}",
                book_id=item.book_id,
                data={
                    "library_item_id": item.id,
                    "trash_path": target,
                    "kept_item_ids": keep_ids,
                },
            )
            result.trashed.append(
                TrashedOut(library_item_id=item.id, path=item.path, trash_path=target)
            )
        if result.trashed:
            # What stays is not a duplicate of the trashed folders any more (UP-24).
            await session.flush()
            await check_library(session, settings, now=utcnow())
        await session.commit()
    return result


def _is_there(root: Path, rel_path: str) -> bool:
    return (root / rel_path).exists()
