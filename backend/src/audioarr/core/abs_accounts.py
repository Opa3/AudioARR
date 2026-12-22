"""Link the people of AudioARR with their accounts in Audiobookshelf (AP-173).

Nobody logs in to Audiobookshelf through AudioARR: AudioARR reads the accounts with its own
admin token and keeps the id of the matching account in ``users.abs_user_id``. Recommendations
from the listening history (AP-175) need that link.

Which account belongs to whom, safest first:

1. The same user name, and Audiobookshelf knows the account from an OpenID login
   (``hasOpenIDLink``). Audiobookshelf logs in through the same Keycloak, so both names come
   from ``preferred_username``.
2. The same user name. Only an admin of Audiobookshelf creates local accounts.
3. The same e-mail address, if exactly one account has it.

Names and addresses compare without case. Deactivated accounts are never linked, and an account
belongs to one person at most. A link set by hand (``abs_link_manual``) stays as it is, also
"no link"; an automatic link follows the accounts and goes when its account is gone or
deactivated.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.history import record
from audioarr.db.models import User
from audioarr.integrations.library.base import AbsUser


@dataclass(slots=True)
class LinkResult:
    linked: list[str] = field(default_factory=list)
    """Logins that got an account now."""
    unlinked: list[str] = field(default_factory=list)
    """Logins whose account is gone."""
    accounts: int = 0
    """Accounts Audiobookshelf has."""

    def as_dict(self) -> dict[str, object]:
        return {"linked": self.linked, "unlinked": self.unlinked, "accounts": self.accounts}


def _key(value: str | None) -> str:
    return (value or "").strip().casefold()


def _by_name(user: User, accounts: Iterable[AbsUser]) -> AbsUser | None:
    login = _key(user.login)
    same = [
        account for account in accounts if account.is_active and _key(account.username) == login
    ]
    return next((account for account in same if account.has_openid_link), same[0] if same else None)


def _by_email(user: User, accounts: Iterable[AbsUser]) -> AbsUser | None:
    email = _key(user.email)
    if not email:
        return None
    same = [account for account in accounts if account.is_active and _key(account.email) == email]
    return same[0] if len(same) == 1 else None


def best_account(user: User, accounts: Iterable[AbsUser]) -> AbsUser | None:
    """The account that belongs to ``user`` by the rules above, ``None`` if none is safe."""
    accounts = list(accounts)
    return _by_name(user, accounts) or _by_email(user, accounts)


async def link_accounts(session: AsyncSession, accounts: Sequence[AbsUser]) -> LinkResult:
    """Link everyone without a link set by hand. Flushes, does not commit.

    A name is safer than an address, so everyone gets the account of the same name first; the
    addresses decide among the accounts left. Someone matched by neither keeps an account that
    is still there and active (it may have been renamed in Audiobookshelf).
    """
    result = LinkResult(accounts=len(accounts))
    by_id = {account.id: account for account in accounts}
    users = list(await session.scalars(select(User).order_by(User.id)))
    automatic = [user for user in users if not user.abs_link_manual]
    # An account belongs to one person at most; links set by hand come first.
    taken = {user.abs_user_id for user in users if user.abs_link_manual and user.abs_user_id}
    plan: dict[int, AbsUser] = {}

    def free() -> list[AbsUser]:
        return [account for account in accounts if account.id not in taken]

    for rule in (_by_name, _by_email):
        for user in automatic:
            if user.id not in plan and (target := rule(user, free())) is not None:
                plan[user.id] = target
                taken.add(target.id)
    for user in automatic:
        current = by_id.get(user.abs_user_id or "")
        keep = current is not None and current.is_active and current.id not in taken
        if user.id not in plan and current is not None and keep:
            plan[user.id] = current
            taken.add(current.id)

    for user in users:
        if user.abs_link_manual:
            current = by_id.get(user.abs_user_id or "")
            if current is not None:
                user.abs_username = current.username
            continue
        target = plan.get(user.id)
        if target is None and user.abs_user_id:
            result.unlinked.append(user.login)
            _record(session, user, None, how="automatisch")
        elif target is not None and target.id != user.abs_user_id:
            result.linked.append(user.login)
            _record(session, user, target, how="automatisch")
        user.abs_user_id = target.id if target else None
        user.abs_username = target.username if target else None
    await session.flush()
    return result


async def abs_user_id_for(session: AsyncSession, login: str) -> str | None:
    """Id of the Audiobookshelf account linked with ``login``, ``None`` without one."""
    return await session.scalar(select(User.abs_user_id).where(User.login == login))


async def set_link(
    session: AsyncSession, user: User, account: AbsUser | None, *, by: str | None
) -> None:
    """Link by hand, or ``None`` for no link at all. Flushes, does not commit."""
    user.abs_user_id = account.id if account else None
    user.abs_username = account.username if account else None
    user.abs_link_manual = True
    _record(session, user, account, how="von Hand", by=by)
    await session.flush()


async def clear_manual(session: AsyncSession, user: User, *, by: str | None) -> None:
    """Back to the rules: the link goes, and the next run of ``link_accounts`` decides.

    Flushes, does not commit.
    """
    user.abs_link_manual = False
    user.abs_user_id = None
    user.abs_username = None
    record(
        session,
        "user.abs_linked",
        f"{user.login}: Audiobookshelf-Konto wieder automatisch",
        actor=f"user:{by}" if by else "system",
        data={"login": user.login, "abs_user_id": None},
    )
    await session.flush()


def _record(
    session: AsyncSession, user: User, account: AbsUser | None, *, how: str, by: str | None = None
) -> None:
    message = (
        f"{user.login} mit Audiobookshelf-Konto „{account.username}“ verknüpft ({how})"
        if account
        else f"{user.login} ohne Audiobookshelf-Konto ({how})"
    )
    record(
        session,
        "user.abs_linked",
        message,
        actor=f"user:{by}" if by else "system",
        data={"login": user.login, "abs_user_id": account.id if account else None},
    )
