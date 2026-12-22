"""MyAnonamouse account guard (UP-21, AP-212 to AP-214): limits, ratio, wedges, warnings."""

from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import NotConfiguredError
from audioarr.core.crypto import SecretCipher
from audioarr.core.downloads import SeedProtectionRefusal, grab
from audioarr.core.mam import MIB, MamGuard
from audioarr.core.settings import DownloadSettings, MamSettings
from audioarr.db.models import Download, HistoryEvent, Release, Wish
from audioarr.integrations.base import IntegrationAuthError
from audioarr.integrations.trackers.myanonamouse import MamAccount

from ..fakes import FakeDownloadClient, FakeMamClient
from .test_downloads import QBT, _searched

type Sessions = async_sessionmaker[AsyncSession]

ACCOUNT = MamAccount(
    username="lesemaus",
    class_name="Power User",
    ratio=3.1,
    uploaded_bytes=3_100,
    downloaded_bytes=1_000,
    bonus_points=41_250,
    wedges=4,
    unsatisfied=8,
    unsatisfied_limit=100,
    hit_and_runs=0,
)


@pytest.fixture
def cipher(tmp_path: Path) -> SecretCipher:
    return SecretCipher.load_or_create(tmp_path / "secret.key")


class Setup:
    def __init__(self, session_factory: Sessions) -> None:
        self.settings = MamSettings(session_id=SecretStr("mam-session-0001"))
        self.client = FakeMamClient(ACCOUNT)
        self.saved: list[str] = []

        def build(settings: MamSettings) -> FakeMamClient:
            if settings.session_id is None:
                raise NotConfiguredError("MyAnonamouse", ["session_id"])
            return self.client

        async def save(value: str) -> None:
            self.saved.append(value)

        self.guard = MamGuard(
            session_factory=session_factory,
            settings=lambda: self.settings,
            client=build,
            save_session=save,
        )

    def change(self, **values: object) -> None:
        self.settings = self.settings.model_copy(update=values)


@pytest.fixture
def setup(session_factory: Sessions) -> Setup:
    return Setup(session_factory)


async def _release(
    session: AsyncSession, cipher: SecretCipher, **values: object
) -> tuple[Wish, Release]:
    wish, releases = await _searched(session, cipher)
    release = releases[0]
    release.freeleech = False
    release.attributes = {**release.attributes, "torrent_id": "123456"}
    for name, value in values.items():
        setattr(release, name, value)
    await session.commit()
    return wish, release


async def _reload(session: AsyncSession, wish_id: int, release_id: int) -> tuple[Wish, Release]:
    """After a rollback the objects are expired; load them again."""
    wish = await session.get(Wish, wish_id, populate_existing=True)
    release = await session.get(Release, release_id, populate_existing=True)
    assert wish is not None
    assert release is not None
    return wish, release


async def _events(session_factory: Sessions, event_type: str) -> list[str]:
    async with session_factory() as session:
        rows = await session.scalars(
            select(HistoryEvent.message).where(HistoryEvent.event_type == event_type)
        )
        return [message or "" for message in rows]


async def _grab(
    session: AsyncSession,
    cipher: SecretCipher,
    setup: Setup,
    wish: Wish,
    release: Release,
    *,
    automatic: bool = True,
    client: FakeDownloadClient | None = None,
) -> Download:
    download = await grab(
        session,
        release,
        wish,
        client or FakeDownloadClient(),
        cipher=cipher,
        client_settings=QBT,
        download_settings=DownloadSettings(),
        automatic=automatic,
        mam=setup.guard,
    )
    await session.commit()
    return download


async def test_refresh_reads_the_account_and_keeps_a_new_session(
    session_factory: Sessions, setup: Setup
) -> None:
    setup.client.renew_to = "mam-session-0002"

    result = await setup.guard.refresh()

    assert result["unsatisfied"] == 8
    assert setup.guard.account() == ACCOUNT
    assert setup.saved == ["mam-session-0002"]
    assert setup.client.closed == 1


async def test_without_a_session_nothing_is_asked(setup: Setup) -> None:
    setup.change(session_id=None)
    assert await setup.guard.refresh() == {"skipped": "not configured"}
    assert setup.guard.account() is None


async def test_an_invalid_session_is_a_warning_once_a_day(
    session_factory: Sessions, setup: Setup
) -> None:
    setup.client.error = IntegrationAuthError("MyAnonamouse: Sitzung ungültig")
    await setup.guard.refresh()
    await setup.guard.refresh()

    assert setup.guard.state.error == "MyAnonamouse: Sitzung ungültig"
    assert await _events(session_factory, "mam.session_invalid") == [
        "MyAnonamouse: Sitzung ungültig"
    ]


async def test_account_warnings(session_factory: Sessions, setup: Setup) -> None:
    setup.client.fake_account = ACCOUNT.model_copy(
        update={"unsatisfied": 96, "ratio": 1.2, "bonus_points": 99_000, "hit_and_runs": 1}
    )
    await setup.guard.refresh()
    await setup.guard.refresh()

    assert await _events(session_factory, "mam.unsatisfied_limit") == [
        "MyAnonamouse: 96 von 100 unbefriedigten Torrents. Automatische Downloads warten, bis "
        "Downloads ihre 72 Stunden geseedet haben."
    ]
    assert await _events(session_factory, "mam.ratio_low") == [
        "MyAnonamouse: Ratio 1,20 unter 1,50. AudioARR lädt von selbst nur noch Freeleech "
        "oder mit Wedge."
    ]
    (bonus,) = await _events(session_factory, "mam.bonus_cap")
    assert bonus.startswith("MyAnonamouse: 99.000 Bonuspunkte, bei 99.999 ist Schluss")
    assert len(await _events(session_factory, "mam.hit_and_run")) == 1

    # One more hit and run is news, even on the same day.
    setup.client.fake_account = setup.client.fake_account.model_copy(update={"hit_and_runs": 2})
    await setup.guard.refresh()
    assert len(await _events(session_factory, "mam.hit_and_run")) == 2


async def test_automatic_downloads_stop_below_the_account_limit(
    session: AsyncSession, cipher: SecretCipher, setup: Setup
) -> None:
    setup.client.fake_account = ACCOUNT.model_copy(update={"unsatisfied": 95})
    await setup.guard.refresh()
    wish, release = await _release(session, cipher)

    wish_id, release_id = wish.id, release.id

    with pytest.raises(SeedProtectionRefusal, match="95 von 100 unbefriedigten Torrents"):
        await _grab(session, cipher, setup, wish, release)
    await session.rollback()

    # A pick by hand is never refused.
    wish, release = await _reload(session, wish_id, release_id)
    download = await _grab(session, cipher, setup, wish, release, automatic=False)
    assert download.id is not None


async def test_without_a_session_the_own_downloads_count(
    session: AsyncSession, cipher: SecretCipher, setup: Setup
) -> None:
    setup.change(session_id=None, unsatisfied_limit=6, unsatisfied_reserve=5)
    wish, release = await _release(session, cipher)
    await _grab(session, cipher, setup, wish, release, automatic=False)

    unsatisfied = await setup.guard.unsatisfied(session, release.created_at)
    assert (unsatisfied.count, unsatisfied.limit, unsatisfied.from_account) == (1, 6, False)
    plan_refused = False
    try:
        await setup.guard.plan(session, release, automatic=True, now=release.created_at)
    except Exception as exc:  # SeedProtectionError
        plan_refused = "1 von 6" in str(exc)
    assert plan_refused


async def test_a_wedge_for_large_releases(
    session: AsyncSession, cipher: SecretCipher, setup: Setup
) -> None:
    setup.change(wedge_min_size_mb=500)
    await setup.guard.refresh()
    wish, release = await _release(session, cipher, size_bytes=800 * MIB)
    client = FakeDownloadClient()

    download = await _grab(session, cipher, setup, wish, release, client=client)

    assert setup.client.downloads == [("123456", True)]
    assert client.added[0].torrent_file is not None
    assert download.freeleech_wedge
    assert setup.guard.account() is not None
    assert setup.guard.state.account is not None
    assert setup.guard.state.account.wedges == 3
    message = await session.scalar(
        select(HistoryEvent.message).where(HistoryEvent.event_type == "release.grabbed")
    )
    assert message is not None
    assert message.startswith("Download gestartet (mit Freeleech-Wedge)")


@pytest.mark.parametrize(
    ("values", "account"),
    [
        ({"freeleech": True}, ACCOUNT),
        ({"size_bytes": 100 * MIB}, ACCOUNT),
        ({}, ACCOUNT.model_copy(update={"wedges": 0})),
        ({"attributes": {"source": "myanonamouse", "torrent_id": "1", "vip": True}}, ACCOUNT),
    ],
    ids=["freeleech", "small", "no wedges", "vip"],
)
async def test_no_wedge_where_it_does_not_fit(
    session: AsyncSession,
    cipher: SecretCipher,
    setup: Setup,
    values: dict[str, object],
    account: MamAccount,
) -> None:
    setup.change(wedge_min_size_mb=500)
    setup.client.fake_account = account
    await setup.guard.refresh()
    values = {"size_bytes": 800 * MIB, **values}
    _wish, release = await _release(session, cipher, **values)

    plan = await setup.guard.plan(session, release, automatic=True, now=release.created_at)
    assert not plan.use_wedge


async def test_low_ratio_downloads_freeleech_or_with_a_wedge_only(
    session: AsyncSession, cipher: SecretCipher, setup: Setup
) -> None:
    setup.client.fake_account = ACCOUNT.model_copy(update={"ratio": 1.1})
    await setup.guard.refresh()
    wish, release = await _release(session, cipher)

    plan = await setup.guard.plan(session, release, automatic=True, now=release.created_at)
    assert plan.use_wedge and plan.wedge_required

    wish_id, release_id = wish.id, release.id
    setup.change(wedge_when_ratio_low=False)
    with pytest.raises(SeedProtectionRefusal, match="Ratio 1,10 unter 1,50"):
        await _grab(session, cipher, setup, wish, release)
    await session.rollback()

    _wish, release = await _reload(session, wish_id, release_id)
    release.freeleech = True
    plan = await setup.guard.plan(session, release, automatic=True, now=release.created_at)
    assert not plan.use_wedge


async def test_a_failed_wedge_falls_back_unless_it_was_the_condition(
    session: AsyncSession, cipher: SecretCipher, setup: Setup
) -> None:
    setup.change(wedge_min_size_mb=500)
    await setup.guard.refresh()
    setup.client.error = IntegrationAuthError("MyAnonamouse: Sitzung ungültig")
    wish, release = await _release(session, cipher, size_bytes=800 * MIB)
    client = FakeDownloadClient()

    download = await _grab(session, cipher, setup, wish, release, client=client)

    assert not download.freeleech_wedge
    assert client.added[0].torrent_file is None

    # At a low ratio the wedge was the condition: no download without it.
    setup.client.error = None
    await setup.guard.refresh()
    setup.client.fake_account = ACCOUNT.model_copy(update={"ratio": 1.0})
    await setup.guard.refresh()
    setup.change(wedge_min_size_mb=None)
    setup.client.error = IntegrationAuthError("MyAnonamouse: Sitzung ungültig")
    plan = await setup.guard.plan(session, release, automatic=True, now=release.created_at)
    assert plan.wedge_required
