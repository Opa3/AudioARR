"""Notifications: which history events are reported, to whom, and with which text (AP-120,
AP-152). Sending happens in ``jobs/notify.py``; the channels are in ``integrations/notify``.
"""

from audioarr.core.notifications.catalog import (
    ADMIN_EVENTS,
    REQUESTER_EVENTS,
    admin_categories,
    admin_channels,
    channel_settings,
)
from audioarr.core.notifications.messages import (
    AdminMessage,
    RequesterMail,
    admin_message,
    link_base,
    requester_mail,
)

__all__ = [
    "ADMIN_EVENTS",
    "REQUESTER_EVENTS",
    "AdminMessage",
    "RequesterMail",
    "admin_categories",
    "admin_channels",
    "admin_message",
    "channel_settings",
    "link_base",
    "requester_mail",
]
