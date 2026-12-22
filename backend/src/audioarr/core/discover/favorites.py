"""Narrators a user follows (AP-176)."""

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.db.models import FavoriteNarrator

MAX_FAVORITES = 100


class TooManyFavoritesError(Exception):
    pass


def clean_name(name: str) -> str:
    return " ".join(name.split())


async def follow(session: AsyncSession, user_id: int, name: str) -> FavoriteNarrator:
    """Follow a narrator. Following one twice keeps the first entry. Flushes."""
    name = clean_name(name)
    existing = await session.scalar(
        select(FavoriteNarrator).where(
            FavoriteNarrator.user_id == user_id, FavoriteNarrator.name == name
        )
    )
    if existing is not None:
        return existing
    count = len(
        (
            await session.scalars(
                select(FavoriteNarrator.id).where(FavoriteNarrator.user_id == user_id)
            )
        ).all()
    )
    if count >= MAX_FAVORITES:
        raise TooManyFavoritesError(f"Höchstens {MAX_FAVORITES} Lieblingssprecher")
    favorite = FavoriteNarrator(user_id=user_id, name=name)
    session.add(favorite)
    await session.flush()
    return favorite


async def unfollow(session: AsyncSession, user_id: int, name: str) -> bool:
    """Stop following. ``False`` if the narrator was not followed."""
    result = await session.execute(
        delete(FavoriteNarrator).where(
            FavoriteNarrator.user_id == user_id, FavoriteNarrator.name == clean_name(name)
        )
    )
    return bool(getattr(result, "rowcount", 0))
