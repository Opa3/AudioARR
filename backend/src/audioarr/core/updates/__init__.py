"""The hint that a new release of AudioARR is out, and the way to have ``arr`` install it
(``docs/updates.md``)."""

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
from audioarr.core.updates.installer import (
    InstallerBusyError,
    InstallerUnavailableError,
    InstallJob,
    InstallJobState,
    InstallState,
    InstallStep,
    UpdateInstaller,
)

__all__ = [
    "SERVICE",
    "InstallJob",
    "InstallJobState",
    "InstallState",
    "InstallStep",
    "InstallerBusyError",
    "InstallerUnavailableError",
    "Release",
    "UpdateChecker",
    "UpdateInstaller",
    "UpdateReading",
    "UpdateState",
    "UpdateStatus",
    "classify",
    "image_name",
    "parse_releases",
    "parse_version",
]
