"""Questions of requests as a job (``core/questions.py``).

questions.check:  open questions ──> reason gone ──> obsolete
                                 ──> open for 7 days ──> one reminder (history
                                     ``wish.question_reminded``, push "Frage an dich")
                  requests ──> a reason AudioARR sees by itself ──> a question
                               (``portal.ask_automatically``, history ``wish.asked``)

Runs at start and every hour.
"""

import logging
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.hermes.follow import answering_login
from audioarr.core.questions import ask_by_itself, close_obsolete, remind_due
from audioarr.core.settings import SettingsStore
from audioarr.db.base import utcnow
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

logger = logging.getLogger(__name__)

QUESTIONS_CHECK = "questions.check"
CHECK_EVERY = timedelta(hours=1)


class QuestionRunner:
    def __init__(
        self, *, session_factory: async_sessionmaker[AsyncSession], settings_store: SettingsStore
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store

    def register(self, registry: JobRegistry) -> None:
        registry.register(QUESTIONS_CHECK, self.run, max_attempts=2, concurrency=1)
        registry.add_recurring(
            QUESTIONS_CHECK, QUESTIONS_CHECK, every=CHECK_EVERY, run_at_start=True
        )

    async def run(self, context: JobContext) -> JobResult:
        now = utcnow()
        asked = 0
        settings = self._store.current
        async with self._sessions() as session:
            closed = await close_obsolete(session, now=now, general=settings.general)
            reminded = await remind_due(session, now=now)
            # Before asking: what follows reads many requests and must not hold the write lock.
            await session.commit()
            if settings.portal.ask_automatically:
                asked = await ask_by_itself(
                    session,
                    general=settings.general,
                    now=now,
                    agent=answering_login(settings.hermes),
                )
                await session.commit()
        if closed or reminded or asked:
            logger.info("Questions: %d obsolete, %d reminded, %d asked", closed, reminded, asked)
        return {"obsolete": closed, "reminded": reminded, "asked": asked}
