"""The hint that a new release of AudioARR is out (``docs/updates.md``)."""

from audioarr.core.updates.checker import (
    SERVICE,
    Release,
    UpdateChecker,
    UpdateReading,
    UpdateState,
    UpdateStatus,
    classify,
    image_name,
    parse_releases,
    parse_version,
)

__all__ = [
    "SERVICE",
    "Release",
    "UpdateChecker",
    "UpdateReading",
    "UpdateState",
    "UpdateStatus",
    "classify",
    "image_name",
    "parse_releases",
    "parse_version",
]
