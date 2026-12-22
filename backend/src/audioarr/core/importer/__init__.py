"""Import a finished download into the library folder (Audiobookshelf layout).

Three steps, each usable on its own, none of them touches the database or the network:

1. ``analyze(source)``: which files are there, are they allowed, in which order (ffprobe).
2. ``plan_import(target, analysis, library_settings, library_scan)``: target folder from the
   name templates, existing folders reused, conflicts as problems. Changes nothing.
3. ``execute_import(plan)``: hardlink (or copy) via a work folder, then one rename into place,
   with ``metadata.json`` and cover. Repeatable, never modifies the download.

All three block on disk. From async code call them through ``asyncio.to_thread``.
Details: docs/import.md.
"""

from audioarr.core.importer.analysis import analyze
from audioarr.core.importer.executor import (
    WORK_FOLDER,
    ImportErrorCode,
    ImportFailedError,
    execute_import,
)
from audioarr.core.importer.ffprobe import FfprobeError, FfprobeNotFoundError
from audioarr.core.importer.models import (
    AudioFile,
    FileKind,
    ImportOutcome,
    ImportPlan,
    ImportProblem,
    ImportStatus,
    ImportTarget,
    OrderSource,
    PlannedCover,
    PlannedFile,
    ProblemCode,
    SourceAnalysis,
    SourceFacts,
    SourceFile,
    SourceImage,
    TransferMethod,
    TransferredFile,
)
from audioarr.core.importer.planner import plan_import

__all__ = [
    "WORK_FOLDER",
    "AudioFile",
    "FfprobeError",
    "FfprobeNotFoundError",
    "FileKind",
    "ImportErrorCode",
    "ImportFailedError",
    "ImportOutcome",
    "ImportPlan",
    "ImportProblem",
    "ImportStatus",
    "ImportTarget",
    "OrderSource",
    "PlannedCover",
    "PlannedFile",
    "ProblemCode",
    "SourceAnalysis",
    "SourceFacts",
    "SourceFile",
    "SourceImage",
    "TransferMethod",
    "TransferredFile",
    "analyze",
    "execute_import",
    "plan_import",
]
