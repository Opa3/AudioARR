"""Which history events become a notification, and in which category.

The history (``core/history.py``) is the only source: whatever the rest of AudioARR records
there can be reported, without the rest knowing about notifications.
"""

from audioarr.core.settings import NotificationSettings
from audioarr.integrations.notify.base import Category

ADMIN_EVENTS: dict[str, dict[Category, str]] = {
    # A wish created by a portal user waits for approval (attention); any other is activity.
    "wish.created": {
        Category.ATTENTION: "Wunsch wartet auf Freigabe",
        Category.ACTIVITY: "Neuer Wunsch",
    },
    "import.completed": {Category.AVAILABLE: "Hörbuch verfügbar"},
    "wish.found_in_library": {Category.AVAILABLE: "Schon in der Bibliothek"},
    "import.needs_attention": {Category.ATTENTION: "Import braucht eine Entscheidung"},
    "import.failed": {Category.ERROR: "Import fehlgeschlagen"},
    "download.missing": {Category.ERROR: "Download verschwunden"},
    "download.failed": {Category.ERROR: "Usenet-Download fehlgeschlagen, es wird weiter gesucht"},
    "download.healed": {Category.ERROR: "Hängender Download ersetzt, es wird weiter gesucht"},
    "download_client.unreachable": {Category.ERROR: "Download-Client nicht erreichbar"},
    "download_client.reachable": {Category.ERROR: "Download-Client wieder erreichbar"},
    "download_client.disconnected": {Category.ERROR: "Download-Client ohne Netz"},
    "download_client.connected": {Category.ERROR: "Download-Client wieder mit Netz"},
    "system.restore_failed": {Category.ERROR: "Wiederherstellung fehlgeschlagen"},
    "job.failed": {Category.ERROR: "Aufgabe fehlgeschlagen"},
    "release.grabbed": {Category.ACTIVITY: "Download gestartet"},
    "downloads.paused": {Category.ACTIVITY: "Downloads angehalten"},
    "downloads.resumed": {Category.ACTIVITY: "Downloads fortgesetzt"},
    "import.rejected": {Category.ACTIVITY: "Download unbrauchbar, es wird weiter gesucht"},
    "system.restored": {Category.ACTIVITY: "Sicherung eingespielt"},
    # E-book requests (docs/ebooks.md). Like wishes, one that waits for approval is attention.
    "ebook.requested": {
        Category.ATTENTION: "E-Book-Wunsch wartet auf Freigabe",
        Category.ACTIVITY: "Neuer E-Book-Wunsch",
    },
    "ebook.grabbed": {Category.ACTIVITY: "E-Book-Download gestartet"},
    "ebook.done": {Category.AVAILABLE: "E-Book ist da"},
    "ebook.failed": {Category.ERROR: "E-Book fehlgeschlagen"},
    "report.created": {Category.ATTENTION: "Problem gemeldet"},
    "report.commented": {Category.ACTIVITY: "Antwort auf eine Problem-Meldung"},
    # MyAnonamouse: seed time and account (UP-21, docs/mam.md)
    "download.seed_risk": {Category.ERROR: "Hit & Run droht"},
    "download.seed_safe": {Category.ERROR: "Hit & Run abgewendet"},
    "download.resumed": {Category.ACTIVITY: "Seeden fortgesetzt"},
    "seeding.offline": {Category.ERROR: "Seed-Zeit läuft nicht weiter"},
    "mam.hit_and_run": {Category.ERROR: "MyAnonamouse meldet Hit & Run"},
    "mam.session_invalid": {Category.ERROR: "MyAnonamouse-Sitzung ungültig"},
    "mam.unsatisfied_limit": {Category.ATTENTION: "MyAnonamouse: zu viele unbefriedigte Torrents"},
    "mam.ratio_low": {Category.ATTENTION: "MyAnonamouse: Ratio zu niedrig"},
    "mam.bonus_cap": {Category.ATTENTION: "MyAnonamouse: Bonuspunkte fast am Limit"},
}
"""Event type → the categories it can fall into, with the title of the message."""

REQUESTER_EVENTS = frozenset(
    {"wish.approved", "wish.rejected", "import.completed", "wish.found_in_library"}
)
"""Events the person who wished something hears about by e-mail (AP-152)."""


def admin_categories(event_type: str) -> frozenset[Category]:
    return frozenset(ADMIN_EVENTS.get(event_type, {}))


def category_enabled(settings: NotificationSettings, category: Category) -> bool:
    return {
        Category.AVAILABLE: settings.on_available,
        Category.ATTENTION: settings.on_attention,
        Category.ERROR: settings.on_error,
        Category.ACTIVITY: settings.on_activity,
        Category.TEST: True,
    }[category]
