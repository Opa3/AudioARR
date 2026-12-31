"""ORM models.

Every model module must be imported here. Alembic's autogenerate and the test suite only see
tables that are reachable from this package.
"""

from audioarr.db.base import Base
from audioarr.db.models.access import BookUnlock
from audioarr.db.models.acquisition import Download, Release, ReleaseBlock
from audioarr.db.models.ai import AiCall
from audioarr.db.models.catalog import Author, Book, BookAuthor, Edition, Series, SeriesBook
from audioarr.db.models.chapters import ChapterCheck
from audioarr.db.models.discover import AiRecommendation, DismissedRecommendation, FavoriteNarrator
from audioarr.db.models.ebooks import EbookCover, EbookFollower, EbookRequest
from audioarr.db.models.enums import (
    AudioFormat,
    DownloadStage,
    EbookStatus,
    FallbackState,
    HermesAccess,
    ImportStatus,
    JobStatus,
    Mp3Policy,
    QuestionAnswer,
    QuestionReason,
    QuestionState,
    WishStatus,
    WishVersion,
)
from audioarr.db.models.history import HistoryEvent
from audioarr.db.models.jobs import Job, JobSchedule
from audioarr.db.models.library import (
    ImportJob,
    LibraryCheck,
    LibraryItem,
    LibraryMove,
    UpgradeCheck,
)
from audioarr.db.models.lists import (
    ImportList,
    ImportListItem,
    ListAction,
    ListItemState,
    ListSourceKind,
)
from audioarr.db.models.m4b import ACTIVE_M4B_STATUSES, M4bConversion, M4bStatus
from audioarr.db.models.notifications import NotificationCursor, NotificationDelivery
from audioarr.db.models.personal import NotificationPreference, PushSubscription, WishFollower
from audioarr.db.models.questions import WishQuestion
from audioarr.db.models.reports import (
    ProblemReport,
    ProblemReportMessage,
    ReportReason,
    ReportStatus,
)
from audioarr.db.models.requests import QualityProfile, Wish
from audioarr.db.models.services import ServiceState
from audioarr.db.models.settings import Setting
from audioarr.db.models.snoozes import DecisionSnooze
from audioarr.db.models.stats import DiskDay, TransferDay
from audioarr.db.models.users import User
from audioarr.db.models.watchlist import SeriesFollow, WatchlistItem

__all__ = [
    "ACTIVE_M4B_STATUSES",
    "AiCall",
    "AiRecommendation",
    "AudioFormat",
    "Author",
    "Base",
    "Book",
    "BookAuthor",
    "BookUnlock",
    "ChapterCheck",
    "DecisionSnooze",
    "DiskDay",
    "DismissedRecommendation",
    "Download",
    "DownloadStage",
    "EbookCover",
    "EbookFollower",
    "EbookRequest",
    "EbookStatus",
    "Edition",
    "FallbackState",
    "FavoriteNarrator",
    "HermesAccess",
    "HistoryEvent",
    "ImportJob",
    "ImportList",
    "ImportListItem",
    "ImportStatus",
    "Job",
    "JobSchedule",
    "JobStatus",
    "LibraryCheck",
    "LibraryItem",
    "LibraryMove",
    "ListAction",
    "ListItemState",
    "ListSourceKind",
    "M4bConversion",
    "M4bStatus",
    "Mp3Policy",
    "NotificationCursor",
    "NotificationDelivery",
    "NotificationPreference",
    "ProblemReport",
    "ProblemReportMessage",
    "PushSubscription",
    "QualityProfile",
    "QuestionAnswer",
    "QuestionReason",
    "QuestionState",
    "Release",
    "ReleaseBlock",
    "ReportReason",
    "ReportStatus",
    "Series",
    "SeriesBook",
    "SeriesFollow",
    "ServiceState",
    "Setting",
    "TransferDay",
    "UpgradeCheck",
    "User",
    "WatchlistItem",
    "Wish",
    "WishFollower",
    "WishQuestion",
    "WishStatus",
    "WishVersion",
]
