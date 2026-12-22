"""Each person sees only their own books in Audiobookshelf (``audiobookshelf.only_own_books``).

Audiobookshelf can limit an account to the books with selected tags (``accessAllTags`` false,
``itemTagsSelected``). With the setting on, AudioARR gives the linked account
(``users.abs_user_id``, AP-173) of every person who is not an admin of AudioARR the permission
for their own tag, "Angefragt von anna" (``core/library/request_tags.py``). The job
``users.limit_abs`` (``jobs/abs_access.py``) does it.

- Accounts of admins and of the root of Audiobookshelf and accounts nobody is linked to are
  never limited. So is an account that sees every book except some tags: an admin of
  Audiobookshelf chose that. A deactivated account stays as it is, limited or not, also when
  its automatic link goes with the deactivation (``core/abs_accounts.py``): once it is active
  again it is linked again and the setting counts; if the person has another account by then,
  AudioARR frees the old one.
- Only a link AudioARR is sure of counts: one an admin set by hand, to the account with the
  person's user name, or to the account AudioARR limits already (renamed since). An account
  linked by its e-mail address alone may belong to someone else (Keycloak lets people change
  their address), so AudioARR leaves it as it is.
- An account an admin limited to other tags keeps them, AudioARR adds its own.
- Before AudioARR limits an account, what it started or finished counts as unlocked
  (``core/library/unlocks.py``), and the person's books and every item the account listened
  to get the tag, also an item AudioARR knows no book of: nobody loses a book they were
  listening to. Only once every one of them carries the tag is the account limited. Later runs
  give the tag again to what the account listened to, should it go missing.
- The text of the tag changed: the new tag takes the place of the old one in the permission,
  once the person's books carry it.
- AudioARR takes back only what it set (``users.abs_limited_tag``, ``abs_limited_account``):
  switched off, the person became an admin of AudioARR, the account an admin of Audiobookshelf,
  or the link went (not by a deactivation) or moved to another account, AudioARR takes its tag
  out of the permission again, and an account it limited from seeing every book sees every
  book again. A tag an admin put into the permission by hand stays, also the person's own. Tags
  on books stay.
- The permission counts for every library of Audiobookshelf, podcasts too: a limited account
  sees only items with its tag there as well.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from audioarr.integrations.library.base import AbsUser

LIMITED_TYPES = frozenset({"user", "guest"})
"""Account types AudioARR limits. Never ``admin`` or ``root``."""


@dataclass(frozen=True, slots=True)
class TagAccess:
    """A permission to set: every book, or only books with one of ``tags``."""

    all_tags: bool
    tags: tuple[str, ...] = ()


def may_limit(account: AbsUser) -> bool:
    """AudioARR may limit this account at all."""
    return account.is_active and account.type in LIMITED_TYPES


def _key(value: str | None) -> str:
    return (value or "").strip().casefold()


def sure_link(account: AbsUser, login: str, *, manual: bool, limited_before: bool) -> bool:
    """The account is the person's for sure: an admin linked it by hand, it has their user
    name, or AudioARR limits it for them already (``limited_before``; renamed since).
    ``core/abs_accounts.py`` links by e-mail address too, which a person may set to anyone's in
    Keycloak."""
    return manual or limited_before or (_key(account.username) == _key(login) != "")


def limited(account: AbsUser, tag: str, before: str | None = None) -> TagAccess | None:
    """The permission that limits ``account`` to books with ``tag`` (and the tags an admin
    gave it), ``None`` when it has that already or must stay as it is.

    ``before``: the tag AudioARR limited the account to so far, if the text of the tag changed
    since; it makes way for the new one.
    """
    if account.access_all_tags:
        return TagAccess(all_tags=False, tags=(tag,))
    if account.tags_denied:
        return None
    tags = [other for other in account.tags if other != before or other == tag]
    if tag not in tags:
        tags.append(tag)
    if tags == account.tags:
        return None
    return TagAccess(all_tags=False, tags=tuple(tags))


def freed(account: AbsUser, ours: Iterable[str | None]) -> TagAccess | None:
    """The permission without AudioARR's tags ``ours``, ``None`` when it has none of them."""
    if account.access_all_tags or account.tags_denied:
        return None
    mine = {tag for tag in ours if tag}
    rest = tuple(other for other in account.tags if other not in mine)
    if len(rest) == len(account.tags):
        return None
    return TagAccess(all_tags=not rest, tags=rest)


def owned_tag(
    account: AbsUser, change: TagAccess | None, tag: str, owned: str | None
) -> str | None:
    """What ``users.abs_limited_tag`` holds once ``change`` (from ``limited``) is set: ``tag``
    if AudioARR limits the account to it, else ``None``.

    ``owned``: the tag AudioARR limited the account to so far. Without a change, AudioARR keeps
    its limit while the account still has the tag, and never takes over a limit an admin set:
    taking that back later would open the account.
    """
    if change is not None:
        return tag if not change.all_tags and tag in change.tags else None
    if owned is None or account.access_all_tags or account.tags_denied:
        return None
    return tag if tag in account.tags else None
