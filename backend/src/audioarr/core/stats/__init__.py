"""The statistics page (UP-22, ``docs/statistik.md``): library, disks, requests, downloads,
imports and what is heard in Audiobookshelf. Only reads."""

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

__all__ = [
    "DiskFigures",
    "DownloadFigures",
    "ImportFigures",
    "LibraryFigures",
    "ListeningFigures",
    "ListeningStatsCache",
    "RequestFigures",
    "disk_figures",
    "download_figures",
    "import_figures",
    "last_months",
    "library_figures",
    "library_size",
    "listening_figures",
    "request_figures",
]
