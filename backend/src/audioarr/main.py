"""Application factory."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from audioarr import __version__
from audioarr.api.docs import mount_docs
from audioarr.api.headers import SecurityHeadersMiddleware
from audioarr.api.health import router as health_router
from audioarr.api.limits import BodyLimitMiddleware
from audioarr.api.mcp import McpEndpoint, agent_connections, mount_mcp
from audioarr.api.metrics import router as metrics_router
from audioarr.api.security import AuthMiddleware, PeerMiddleware
from audioarr.api.spa import SPA_FALLBACK, mount_spa
from audioarr.api.v1.router import router as api_v1_router
from audioarr.backup import InstanceLock, RestoreOutcome, apply_pending_restore
from audioarr.config import Settings, get_settings
from audioarr.connections import (
    Adapters,
    abs_credentials,
    build_identity_provider,
    build_metadata_provider,
    with_library_fallback,
)
from audioarr.core.adaptations import Adaptations
from audioarr.core.ai import AiService, WebResearch
from audioarr.core.auth import AuthService
from audioarr.core.companion.taste import films_of
from audioarr.core.crypto import SecretCipher
from audioarr.core.discover import ListeningHistory, OtherLanguages
from audioarr.core.ebooks.covers import EbookCovers
from audioarr.core.hermes import HermesTools
from audioarr.core.history import record
from audioarr.core.library.deletion import Deletions
from audioarr.core.live import LiveFeed
from audioarr.core.mam import MamGuard
from audioarr.core.notifications.push import ensure_vapid_keys
from audioarr.core.search import SearchBudget
from audioarr.core.settings import SettingsStore
from audioarr.core.stats import ListeningStatsCache
from audioarr.core.system import HealthChecks, ServiceReader, SetupChecker
from audioarr.core.updates import UpdateChecker, UpdateInstaller
from audioarr.db.base import utcnow
from audioarr.db.engine import create_engine, create_session_factory
from audioarr.db.migrate import upgrade_database
from audioarr.integrations.knowledge.wikidata import WikidataAdaptations
from audioarr.integrations.library.abs_events import AbsTaskProgress
from audioarr.integrations.metadata.apple_books import AppleBooks
from audioarr.integrations.metadata.covers import fetch_cover
from audioarr.jobs import (
    JobQueue,
    JobRegistry,
    JobWorker,
    register_backup_job,
    register_maintenance_jobs,
)
from audioarr.jobs import ai as ai_jobs
from audioarr.jobs.abs_access import AccountAccess
from audioarr.jobs.accounts import AccountLinks
from audioarr.jobs.chapters import ChapterDoctor
from audioarr.jobs.ebooks import EbookJobs, queue_ebook_search
from audioarr.jobs.full_check import FullCheck
from audioarr.jobs.importing import ImportRunner
from audioarr.jobs.kinds import queue_request_tags
from audioarr.jobs.library import LibrarySync
from audioarr.jobs.library_moves import LibraryMover
from audioarr.jobs.lists import ListRunner
from audioarr.jobs.m4b import M4bRunner
from audioarr.jobs.mam import register_mam_jobs
from audioarr.jobs.monitoring import Monitor
from audioarr.jobs.notify import NotificationRunner
from audioarr.jobs.pipeline import WishPipeline
from audioarr.jobs.questions import QuestionRunner
from audioarr.jobs.request_tags import RequesterTags
from audioarr.jobs.services import ServiceWatch
from audioarr.jobs.stats import register_stats_jobs
from audioarr.jobs.summary import SummaryRunner
from audioarr.jobs.trash import TrashEmptier
from audioarr.jobs.upgrades import UpgradeScanner
from audioarr.jobs.watchlist import WatchlistRunner
from audioarr.logbuffer import LogBuffer
from audioarr.logging import configure_logging

logger = logging.getLogger(__name__)


def _record_restore(session: AsyncSession, restore: RestoreOutcome) -> None:
    if restore.error is not None:
        record(
            session,
            "system.restore_failed",
            f"Wiederherstellung von {restore.backup} fehlgeschlagen, der alte Stand blieb: "
            f"{restore.error}",
            data={"backup": restore.backup},
        )
        return
    safety = restore.safety_backup.name if restore.safety_backup else None
    record(
        session,
        "system.restored",
        f"Sicherung {restore.backup} eingespielt"
        + (f", der vorige Stand liegt in {safety}" if safety else ""),
        data={"backup": restore.backup, "safety_backup": safety},
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level, settings.log_format)
        if "*" in settings.forwarded_allow_ips:
            logger.warning(
                "FORWARDED_ALLOW_IPS=* lets everyone choose the address that failed logins are "
                "counted for. Enter the address of the reverse proxy instead (docs/anmeldung.md)."
            )
        log_buffer = LogBuffer()
        log_buffer.install()
        app.state.logs = log_buffer
        logger.info("Starting AudioARR %s", __version__)

        settings.config_dir.mkdir(parents=True, exist_ok=True)
        # One AudioARR per config directory; ``audioarr restore`` checks the same lock.
        instance_lock = InstanceLock(settings.config_dir)
        instance_lock.acquire()
        try:
            restore = await asyncio.to_thread(apply_pending_restore, settings)
            migration = await asyncio.to_thread(
                upgrade_database, settings.database_path, settings.backup_dir
            )
        except BaseException:
            instance_lock.release()
            raise

        engine = create_engine(settings.database_path)
        session_factory = create_session_factory(engine)
        if restore is not None:
            async with session_factory() as session:
                _record_restore(session, restore)
                await session.commit()
        cipher = await asyncio.to_thread(SecretCipher.load_or_create, settings.secret_key_path)
        settings_store = SettingsStore(session_factory, cipher)
        await settings_store.load()
        auth = AuthService(settings_store, build_identity_provider, config_dir=settings.config_dir)
        await auth.start()
        await ensure_vapid_keys(settings_store)  # Web Push (AP-192)

        app.state.settings = settings
        app.state.engine = engine
        app.state.session_factory = session_factory
        app.state.cipher = cipher
        app.state.settings_store = settings_store
        app.state.auth = auth
        # Audible; when it fails, the search of Audiobookshelf answers instead (AP-033).
        metadata = with_library_fallback(
            build_metadata_provider(),
            lambda: settings_store.current.audiobookshelf,
            lambda: app.state.adapters,
        )
        app.state.metadata = metadata
        search_budget = SearchBudget()
        app.state.search_budget = search_budget
        app.state.listening = ListeningHistory()  # AP-175
        app.state.other_languages = OtherLanguages()
        adaptations = Adaptations(WikidataAdaptations())
        app.state.adaptations = adaptations
        ebook_covers = EbookCovers(AppleBooks(), session_factory)
        app.state.ebook_covers = ebook_covers
        app.state.listening_stats = ListeningStatsCache()  # AP-222
        adapters = Adapters()
        app.state.adapters = adapters

        job_registry = JobRegistry()
        jobs = JobQueue(session_factory, job_registry)
        register_maintenance_jobs(job_registry, jobs)
        register_backup_job(job_registry, settings)
        register_stats_jobs(job_registry, session_factory, settings_store)
        import_runner = ImportRunner(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=adapters,
            metadata=metadata,
            queue=jobs,
            fetch_cover=fetch_cover,
        )
        import_runner.register(job_registry)
        app.state.import_runner = import_runner
        # MyAnonamouse account and seed protection (UP-21). Adapters are read late, so tests
        # can swap ``app.state.adapters``.
        mam = MamGuard(
            session_factory=session_factory,
            settings=lambda: settings_store.current.myanonamouse,
            client=lambda mam_settings: app.state.adapters.mam(mam_settings),
            save_session=lambda value: settings_store.update("myanonamouse", {"session_id": value}),
        )
        register_mam_jobs(job_registry, mam)
        app.state.mam = mam
        pipeline = WishPipeline(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=adapters,
            cipher=cipher,
            budget=search_budget,
            queue=jobs,
            imports=import_runner,
            mam=mam,
            # Read late: the AI service is built further down, and tests swap both on app.state.
            metadata=lambda: app.state.metadata,
            ai=lambda: getattr(app.state, "ai", None),
        )
        pipeline.register(job_registry)
        app.state.pipeline = pipeline
        # E-book requests (docs/ebooks.md). Adapters are read late, so tests can swap
        # ``app.state.adapters``.
        EbookJobs(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=lambda: app.state.adapters,
            cipher=cipher,
            budget=search_budget,
            queue=jobs,
            mam=mam,
            covers=lambda: app.state.ebook_covers,
        ).register(job_registry)
        # Better releases for books below the cutoff of their profile (core/upgrades.py).
        # Adapters are read late, so tests can swap ``app.state.adapters``.
        upgrades = UpgradeScanner(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=lambda: app.state.adapters,
            budget=search_budget,
            queue=jobs,
        )
        upgrades.register(job_registry)
        app.state.upgrades = upgrades
        # Tools for a chat agent, served at /mcp (docs/hermes.md). Metadata, pipeline and
        # adapters are read late, so tests can swap them on app.state.
        app.state.hermes_tools = HermesTools(
            session_factory=session_factory,
            settings_store=settings_store,
            metadata=lambda: app.state.metadata,
            enqueue_search=lambda wish_ids, session=None: app.state.pipeline.enqueue_search(
                wish_ids, session=session
            ),
            queue_tags=lambda book_ids, session=None: queue_request_tags(
                jobs, book_ids, session=session
            ),
            connections=agent_connections(
                lambda: app.state.adapters,
                cipher=cipher,
                budget=search_budget,
                mam=mam,
                imports=import_runner,
            ),
            queue_ebooks=lambda request_ids, session=None: queue_ebook_search(
                jobs, request_ids, session=session
            ),
            # Read late: these are built further down, and tests swap them.
            health=lambda: app.state.health.report(),
            deletions=lambda: app.state.deletions,
        )
        mcp = McpEndpoint(settings_store=settings_store, tools=lambda: app.state.hermes_tools)
        # Reading the library and moving folders in it never overlap (UP-25).
        library_lock = asyncio.Lock()
        library_sync = LibrarySync(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=adapters,
            metadata=metadata,
            queue=jobs,
            lock=library_lock,
        )
        library_sync.register(job_registry)
        app.state.library_sync = library_sync
        library_mover = LibraryMover(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=adapters,
            queue=jobs,
            lock=library_lock,
        )
        library_mover.register(job_registry)
        app.state.library_mover = library_mover
        TrashEmptier(
            session_factory=session_factory, settings_store=settings_store, lock=library_lock
        ).register(job_registry)
        app.state.deletions = Deletions(
            session_factory, settings_store, lambda: app.state.library_mover.lock
        )
        account_links = AccountLinks(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=adapters,
            queue=jobs,
        )
        account_links.register(job_registry)
        app.state.account_links = account_links
        RequesterTags(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=adapters,
            queue=jobs,
        ).register(job_registry)
        AccountAccess(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=adapters,
            queue=jobs,
        ).register(job_registry)
        notifications = NotificationRunner(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=adapters,
            queue=jobs,
        )
        notifications.register(job_registry)
        app.state.notifications = notifications
        summaries = SummaryRunner(
            session_factory=session_factory,
            settings_store=settings_store,
            # Read late, so tests can swap ``app.state.adapters``.
            adapters=lambda: app.state.adapters,
            queue=jobs,
        )
        summaries.register(job_registry)
        app.state.summaries = summaries
        ai = AiService(
            session_factory=session_factory,
            settings_store=settings_store,
            client_factory=ai_jobs.client_factory(adapters),
        )
        research = WebResearch(
            settings_store=settings_store,
            search_factory=adapters.web_search,
            fetcher_factory=adapters.page_fetcher,
        )
        ai_jobs.register(
            job_registry,
            ai,
            session_factory=session_factory,
            metadata=metadata,
            research=research,
            library_settings=lambda: settings_store.current.library,
            discover_settings=lambda: settings_store.current.discover,
            catalog=lambda: app.state.metadata,
            queue=jobs,
            default_language=lambda: settings_store.current.general.default_language,
            # Read late, so tests can swap ``app.state.adapters``.
            listening=lambda abs_user_id: app.state.listening.of(
                abs_user_id,
                lambda: app.state.adapters.library_accounts(settings_store.current.audiobookshelf),
            ),
            films=films_of(lambda: app.state.adapters, lambda: settings_store.current.filmarr),
        )
        app.state.ai = ai
        app.state.research = research
        encode_progress = AbsTaskProgress(
            lambda: abs_credentials(settings_store.current.audiobookshelf)
        )
        m4b_runner = M4bRunner(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=adapters,
            metadata=metadata,
            queue=jobs,
            progress=encode_progress,
        )
        m4b_runner.register(job_registry)
        app.state.m4b = m4b_runner
        # Chapter marks of the library (docs/kapitel.md). Adapters and metadata are read when
        # a job runs, so tests can swap them on app.state.
        chapter_doctor = ChapterDoctor(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=lambda: app.state.adapters,
            metadata=lambda: app.state.metadata,
            queue=jobs,
        )
        chapter_doctor.register(job_registry)
        app.state.chapters = chapter_doctor
        full_check = FullCheck(
            session_factory=session_factory,
            queue=jobs,
            ai=ai,
            library_sync=library_sync,
            chapters=chapter_doctor,
            library_settings=lambda: settings_store.current.library,
        )
        full_check.register(job_registry)
        app.state.full_check = full_check
        monitor = Monitor(session_factory=session_factory, metadata=metadata, queue=jobs)
        monitor.register(job_registry)
        app.state.monitor = monitor
        watchlists = WatchlistRunner(
            session_factory=session_factory, settings_store=settings_store, queue=jobs
        )
        watchlists.register(job_registry)
        app.state.watchlists = watchlists
        questions = QuestionRunner(session_factory=session_factory, settings_store=settings_store)
        questions.register(job_registry)
        # Lists from Goodreads, Hardcover and Audible (UP-20). Adapters and metadata are read
        # when a sync runs, so tests can swap them on app.state.
        lists = ListRunner(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=lambda: app.state.adapters,
            cipher=cipher,
            metadata=lambda: app.state.metadata,
            queue=jobs,
        )
        lists.register(job_registry)
        app.state.lists = lists
        health = HealthChecks(
            settings=settings,
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=adapters,
            db_revision=migration.current_revision,
            mam=mam,
        )
        app.state.health = health
        # Outages of the services (core/system/outages.py). Checks and pipeline are read late,
        # so tests can swap them on app.state.
        ServiceWatch(
            session_factory=session_factory,
            settings_store=settings_store,
            health=lambda: app.state.health,
            clients=lambda: app.state.pipeline.client_healths,
        ).register(job_registry)
        # Register all other job handlers here, before the worker starts: a queued job whose
        # kind is unknown when the worker sees it is marked as failed.
        # Three checks of the library by the model run at once (``jobs/ai.py``); this leaves
        # room for downloads and imports beside them.
        job_worker = JobWorker(jobs, concurrency=7)
        await job_worker.start()
        await import_runner.resume_interrupted()
        app.state.job_registry = job_registry
        app.state.jobs = jobs
        app.state.job_worker = job_worker
        app.state.db_revision = migration.current_revision
        app.state.started_at = time.monotonic()
        # Shown on the system page after a move (AP-234), until the next start.
        app.state.restore_outcome = restore
        app.state.restored_at = utcnow()
        await notifications.start()
        live = LiveFeed(session_factory)
        await live.start()
        app.state.live = live
        app.state.setup_checker = SetupChecker(
            session_factory=session_factory,
            settings_store=settings_store,
            adapters=adapters,
            health=health,
        )
        app.state.service_reader = ServiceReader(settings_store=settings_store, adapters=adapters)
        app.state.update_checker = UpdateChecker(
            settings_store=settings_store, adapters=adapters, current=__version__
        )
        app.state.update_installer = UpdateInstaller(settings.arr_dir)
        await mcp.start()
        app.state.mcp = mcp
        try:
            yield
        finally:
            await mcp.stop()
            await live.stop()
            await app.state.health.aclose()
            await notifications.stop()
            await job_worker.stop()
            await m4b_runner.aclose()
            await encode_progress.aclose()
            await metadata.aclose()
            await adaptations.aclose()
            await ebook_covers.aclose()
            await engine.dispose()
            instance_lock.release()
            logger.info("AudioARR stopped")
            log_buffer.uninstall()

    app = FastAPI(
        title="AudioARR",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,  # our own page, see api.docs
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(AuthMiddleware)
    # In front of the login: X-Forwarded-For from FORWARDED_ALLOW_IPS, and before that the
    # address of the connection itself, for the login via proxy header (api.security).
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=settings.forwarded_allow_ips)
    app.add_middleware(PeerMiddleware)
    app.add_middleware(SecurityHeadersMiddleware, page=settings.static_dir / SPA_FALLBACK)
    app.include_router(health_router)
    app.include_router(metrics_router)
    app.include_router(api_v1_router, prefix="/api/v1")
    mount_mcp(app)
    mount_docs(app)
    mount_spa(app, settings.static_dir)
    return app
