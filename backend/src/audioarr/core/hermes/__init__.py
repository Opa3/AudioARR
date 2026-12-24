"""A chat agent asks for audiobooks (``docs/hermes.md``).

Someone writes "get me book X" to an agent such as Hermes Agent, for example over Matrix. The
agent calls AudioARR's tools (``tools.py``, served at ``/mcp`` by ``api/mcp.py``): search the
catalog, request a book or a series, look how a request stands, answer a question, cancel.
AudioARR remembers which requests came that way (``follow.py``) and tells the agent's webhook
what becomes of them (``reports.py``): available, nothing found yet, a problem, or a question
such as "only the English edition exists, take it?".

Switched on in the settings, the agent may also decide what waits for an admin
(``decisions.py``): imports that stopped, ambiguous hits and folders, approvals, or put one off
until later. With another
switch it deletes audiobooks, after a question (``deletion.py``). While e-books are on, it asks for
those too (``ebooks.py``).
"""

from audioarr.core.hermes.base import ToolError, ToolSpec
from audioarr.core.hermes.decisions import Connections, decides, remind_put_off
from audioarr.core.hermes.follow import FOLLOW_EVENT, follow, followed_ids, is_followed, login_of
from audioarr.core.hermes.reports import (
    AGENT_RECIPIENT,
    NOT_FOUND_EVENT,
    Kind,
    Report,
    record_ebooks_not_found,
    record_not_found,
    report_for,
    test_payload,
    wanted,
)
from audioarr.core.hermes.tools import TOOLS, HermesTools

__all__ = [
    "AGENT_RECIPIENT",
    "FOLLOW_EVENT",
    "NOT_FOUND_EVENT",
    "TOOLS",
    "Connections",
    "HermesTools",
    "Kind",
    "Report",
    "ToolError",
    "ToolSpec",
    "decides",
    "follow",
    "followed_ids",
    "is_followed",
    "login_of",
    "record_ebooks_not_found",
    "record_not_found",
    "remind_put_off",
    "report_for",
    "test_payload",
    "wanted",
]
