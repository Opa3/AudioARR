"""Fields of ``/auth/me`` about role and permissions (AP-180), for exact comparisons."""

ADMIN_RIGHTS = {"role_id": None, "permissions": ["admin"]}
"""Local admin, API key, Audiobookshelf and proxy logins."""
KEYCLOAK_ADMIN_RIGHTS = {"role_id": "admin", "permissions": ["admin"]}
USER_RIGHTS = {"role_id": "user", "permissions": ["request", "request_series", "report_issues"]}
"""A Keycloak login with the built-in role ``user``."""
