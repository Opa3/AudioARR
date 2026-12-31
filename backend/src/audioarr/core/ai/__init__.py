"""Language model features: guard rails, limits and the log of all calls (UP-10).

See ``docs/ki.md``. Every feature asks through ``AiService.ask`` and only ever returns a
suggestion that a person confirms in the web UI.
"""

from audioarr.core.ai.guard import Data
from audioarr.core.ai.research import (
    FetcherFactory,
    Research,
    ResearchLimits,
    SearchFactory,
    WebResearch,
)
from audioarr.core.ai.service import (
    AiAnswer,
    AiAnswerError,
    AiCallError,
    AiError,
    AiLimitReachedError,
    AiNotConfiguredError,
    AiRequest,
    AiResult,
    AiService,
    AiUsage,
    ClientFactory,
    configured_model,
)

__all__ = [
    "AiAnswer",
    "AiAnswerError",
    "AiCallError",
    "AiError",
    "AiLimitReachedError",
    "AiNotConfiguredError",
    "AiRequest",
    "AiResult",
    "AiService",
    "AiUsage",
    "ClientFactory",
    "Data",
    "FetcherFactory",
    "Research",
    "ResearchLimits",
    "SearchFactory",
    "WebResearch",
    "configured_model",
]
