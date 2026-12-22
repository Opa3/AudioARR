"""Blocklist: releases that failed and are not downloaded again (AP-047)."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from audioarr.api.deps import CurrentUserDep, SessionDep
from audioarr.core.blocklist import block_release, unblock
from audioarr.db.models import Book, Release, ReleaseBlock

router = APIRouter()


class BlockCreate(BaseModel):
    release_id: int
    reason: str = Field(default="Von Hand gesperrt", min_length=1, max_length=500)


class BlockOut(BaseModel):
    id: int
    title: str
    """Release name as the indexer lists it."""
    indexer_name: str
    reason: str
    wish_id: int | None
    book_id: int | None
    book_title: str | None
    release_id: int | None
    download_id: int | None
    created_by: str
    created_at: datetime


def _out(block: ReleaseBlock, titles: dict[int, str]) -> BlockOut:
    return BlockOut(
        id=block.id,
        title=block.title,
        indexer_name=block.indexer_name,
        reason=block.reason,
        wish_id=block.wish_id,
        book_id=block.book_id,
        book_title=titles.get(block.book_id) if block.book_id else None,
        release_id=block.release_id,
        download_id=block.download_id,
        created_by=block.created_by,
        created_at=block.created_at,
    )


@router.get("")
async def list_blocks(
    session: SessionDep,
    wish_id: int | None = None,
    book_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[BlockOut]:
    """Newest first."""
    query = select(ReleaseBlock)
    if wish_id is not None:
        query = query.where(ReleaseBlock.wish_id == wish_id)
    if book_id is not None:
        query = query.where(ReleaseBlock.book_id == book_id)
    query = query.order_by(ReleaseBlock.created_at.desc(), ReleaseBlock.id.desc())
    blocks = list(await session.scalars(query.limit(limit).offset(offset)))
    book_ids = {block.book_id for block in blocks if block.book_id}
    titles = {
        book.id: book.title
        for book in await session.scalars(select(Book).where(Book.id.in_(book_ids)))
    }
    return [_out(block, titles) for block in blocks]


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_block(body: BlockCreate, session: SessionDep, user: CurrentUserDep) -> BlockOut:
    """Block a search hit by hand, for example a fake. Blocking it again changes nothing."""
    release = await session.get(Release, body.release_id)
    if release is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Release {body.release_id} gibt es nicht")
    block = await block_release(session, release, body.reason, by=user.name)
    await session.commit()
    book = await session.get(Book, block.book_id) if block.book_id else None
    return _out(block, {book.id: book.title} if book else {})


@router.delete("/{block_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_block(block_id: int, session: SessionDep, user: CurrentUserDep) -> None:
    """Allow the release again. The next search can pick it."""
    block = await session.get(ReleaseBlock, block_id)
    if block is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Sperre {block_id} gibt es nicht")
    await unblock(session, block, by=user.name)
    await session.commit()
