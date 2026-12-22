"""Own feed and the other app's feed, put together for the page (``docs/gesamtuebersicht.md``).

The same module reads the same in Filmarr (``filmarr/core/dashboard/merge.py``): the page
looks alike in both apps, only "own" and "other" swap.
"""

from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel

from audioarr.core.dashboard.feed import Feed, FeedItem, FeedSection

SHOWN = 12
"""Items per column of the page; ``total`` says how many there are."""

type App = Literal["audioarr", "filmarr"]
type SortKey = tuple[float, float, str]


class DashboardItem(FeedItem):
    app: App
    """Which app it comes from."""
    href: str
    """Where a click leads: a path of this app (``external`` false), or the full address of the
    other app (``external`` true)."""
    external: bool


class Column(BaseModel):
    total: int
    items: list[DashboardItem]


class OtherApp(BaseModel):
    app: App
    state: Literal["ok", "not_set_up", "unreachable", "refused", "outdated", "invalid"]
    """``refused``: the key is wrong. ``outdated``: it answers, but its version does not know the
    overview yet. ``invalid``: it answers with something that is no feed."""
    message: str | None = None
    """What went wrong, in English, from the connection."""
    version: str | None = None
    url: str | None = None
    """Its start page, for a link."""


class Dashboard(BaseModel):
    enabled: bool
    new_days: int
    stuck: Column
    loading: Column
    recent: Column
    other: OtherApp | None = None
    """Only while the page is switched on."""


def empty_column() -> Column:
    return Column(total=0, items=[])


def merge(own: Feed, other: Feed | None, *, other_url: str | None) -> tuple[Column, Column, Column]:
    """The three columns with both apps in one list, each in the order that suits it: what
    waits longest first, what is furthest first, what is newest first."""
    return (
        _column(own, other, other_url, "stuck", _waiting_longest),
        _column(own, other, other_url, "loading", _furthest),
        _column(own, other, other_url, "recent", _newest),
    )


def _waiting_longest(item: DashboardItem) -> SortKey:
    return (item.at.timestamp(), 0.0, item.id)


def _furthest(item: DashboardItem) -> SortKey:
    # The one closest to done first; those without a number last, then the oldest first.
    progress = item.progress if item.progress is not None else -1.0
    return (-progress, item.at.timestamp(), item.id)


def _newest(item: DashboardItem) -> SortKey:
    return (-item.at.timestamp(), 0.0, item.id)


def _column(
    own: Feed,
    other: Feed | None,
    other_url: str | None,
    name: Literal["stuck", "loading", "recent"],
    key: Callable[[DashboardItem], SortKey],
) -> Column:
    own_section: FeedSection = getattr(own, name)
    items = [_item(item, own.app, href=item.path, external=False) for item in own_section.items]
    total = own_section.total
    if other is not None:
        other_section: FeedSection = getattr(other, name)
        base = (other_url or "").rstrip("/")
        items += [
            _item(item, other.app, href=f"{base}{item.path}", external=True)
            for item in other_section.items
        ]
        total += other_section.total
    # An id that comes twice (a mistake of the other app) counts once, the first.
    unique: dict[tuple[App, str], DashboardItem] = {}
    for item in items:
        unique.setdefault((item.app, item.id), item)
    return Column(total=total, items=sorted(unique.values(), key=key)[:SHOWN])


def _item(item: FeedItem, app: App, *, href: str, external: bool) -> DashboardItem:
    return DashboardItem(**item.model_dump(), app=app, href=href, external=external)
