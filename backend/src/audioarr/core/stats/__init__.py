"""The statistics page (UP-22, ``docs/statistik.md``): library, disks, requests, downloads,
imports, what is heard in Audiobookshelf, who takes how much space, traffic and how the disks
fill over time. Reads, apart from the daily disk value (``storage.sample_disks``)."""

from audioarr.core.stats.figures import (
    DiskFigures,
    DownloadFigures,
    ImportFigures,
    LibraryFigures,
    RequestFigures,
    disk_figures,
    download_figures,
    import_figures,
    last_months,
    library_figures,
    library_size,
    request_figures,
)
from audioarr.core.stats.listening import (
    ListeningFigures,
    ListeningStatsCache,
    listening_figures,
)
from audioarr.core.stats.space import SpaceFigures, space_figures
from audioarr.core.stats.storage import DiskTrend, disk_trends, sample_disks
from audioarr.core.stats.transfers import TransferFigures, transfer_figures

__all__ = [
    "DiskFigures",
    "DiskTrend",
    "DownloadFigures",
    "ImportFigures",
    "LibraryFigures",
    "ListeningFigures",
    "ListeningStatsCache",
    "RequestFigures",
    "SpaceFigures",
    "TransferFigures",
    "disk_figures",
    "disk_trends",
    "download_figures",
    "import_figures",
    "last_months",
    "library_figures",
    "library_size",
    "listening_figures",
    "request_figures",
    "sample_disks",
    "space_figures",
    "transfer_figures",
]
