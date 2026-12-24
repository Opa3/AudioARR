"""The services AudioARR asks: what they are called and where they are set up.

Free of other imports, so both the checks (``core/system``) and the messages
(``core/notifications``) can use it.
"""

SERVICE_NAMES = {
    "prowlarr": "Prowlarr",
    "qbittorrent": "qBittorrent",
    "sabnzbd": "SABnzbd",
    "audiobookshelf": "Audiobookshelf",
    "searxng": "SearXNG",
    "filmarr": "Filmarr",
}


def settings_page(service: str) -> str:
    """The card of the service in the settings."""
    page = "/settings/ai" if service == "searxng" else "/settings/connections"
    return f"{page}#{service}-title"


def outage_page(service: str, *, refused: bool) -> str:
    """Where an outage is looked at: a service that refuses the access needs a change in the
    settings, one that does not answer is on the system page."""
    return settings_page(service) if refused and service in SERVICE_NAMES else "/system"
