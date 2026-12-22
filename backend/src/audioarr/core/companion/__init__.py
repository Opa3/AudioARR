"""What AudioARR and Filmarr share: settings entered once, and what a person heard or watched."""

from audioarr.core.companion.taste import Entry, Films, Offer, films_of
from audioarr.core.companion.taste import lines as taste_lines
from audioarr.core.companion.taste import offer as offer_taste
from audioarr.core.companion.transfer import (
    GROUPS,
    Group,
    Row,
    Shared,
    Status,
    TransferResult,
    apply,
    compare,
    offer,
)

__all__ = [
    "GROUPS",
    "Entry",
    "Films",
    "Group",
    "Offer",
    "Row",
    "Shared",
    "Status",
    "TransferResult",
    "apply",
    "compare",
    "films_of",
    "offer",
    "offer_taste",
    "taste_lines",
]
