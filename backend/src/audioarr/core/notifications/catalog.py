"""Which history events become a notification, in which category, and over which channels.

The history (``core/history.py``) is the only source: whatever the rest of AudioARR records
there can be reported, without the rest knowing about notifications.
"""

from audioarr.core.settings import AppSettings, ChannelSettings
from audioarr.integrations.notify.base import Category, Channel

ADMIN_EVENTS: dict[str, dict[Category, str]] = {
    # A wish created by a portal user waits for approval; any other is activity.
    "wish.created": {
        Category.APPROVAL: "Wunsch wartet auf Freigabe",
        Category.ACTIVITY: "Neuer Wunsch",
    },
    "import.completed": {Category.AVAILABLE: "Hörbuch verfügbar"},
    "wish.found_in_library": {Category.AVAILABLE: "Schon in der Bibliothek"},
    "import.needs_attention": {Category.ATTENTION: "Import braucht eine Entscheidung"},
    "wish.needs_attention": {Category.ATTENTION: "Wunsch braucht einen Eingriff"},
    "import.failed": {Category.ERROR: "Import fehlgeschlagen"},
    "download.missing": {Category.ERROR: "Download verschwunden"},
    "download.failed": {Category.ERROR: "Usenet-Download fehlgeschlagen, es wird weiter gesucht"},
    "download.healed": {Category.ERROR: "Hängender Download ersetzt, es wird weiter gesucht"},
    # The services (``core/system/outages.py``). The network of a download client is noticed
    # by the look at its downloads (``jobs/pipeline.py``).
    "service.down": {Category.SERVICE: "Dienst ausgefallen"},
    "service.up": {Category.SERVICE: "Dienst wieder da"},
    "download_client.disconnected": {Category.SERVICE: "Download-Client ohne Netz"},
    "download_client.connected": {Category.SERVICE: "Download-Client wieder mit Netz"},
    "system.restore_failed": {Category.ERROR: "Wiederherstellung fehlgeschlagen"},
    "job.failed": {Category.ERROR: "Aufgabe fehlgeschlagen"},
    "release.grabbed": {Category.ACTIVITY: "Download gestartet"},
    "downloads.paused": {Category.ACTIVITY: "Downloads angehalten"},
    "downloads.resumed": {Category.ACTIVITY: "Downloads fortgesetzt"},
    "import.rejected": {Category.ACTIVITY: "Download unbrauchbar, es wird weiter gesucht"},
    "system.restored": {Category.ACTIVITY: "Sicherung eingespielt"},
    # E-book requests (docs/ebooks.md). Like wishes, they may wait for approval.
    "ebook.requested": {
        Category.APPROVAL: "E-Book-Wunsch wartet auf Freigabe",
        Category.ACTIVITY: "Neuer E-Book-Wunsch",
    },
    "ebook.grabbed": {Category.ACTIVITY: "E-Book-Download gestartet"},
    "ebook.done": {Category.AVAILABLE: "E-Book ist da"},
    "ebook.failed": {Category.ERROR: "E-Book fehlgeschlagen"},
    "report.created": {Category.REPORT: "Problem gemeldet"},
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


def channel_settings(settings: AppSettings) -> dict[Channel, ChannelSettings]:
    """The channels of the admins, in the order the settings show them."""
    return {
        Channel.PUSH: settings.admin_push,
        Channel.EMAIL: settings.email,
        Channel.MATRIX: settings.matrix,
        Channel.NTFY: settings.ntfy,
        Channel.WEBHOOK: settings.webhook,
    }


def admin_channels(settings: AppSettings, category: Category) -> list[Channel]:
    """The channels that are switched on and report ``category``."""
    return [
        channel
        for channel, chosen in channel_settings(settings).items()
        if chosen.enabled and category in chosen.groups
    ]
