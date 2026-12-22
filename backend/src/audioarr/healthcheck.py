"""Container healthcheck: ``python -m audioarr.healthcheck`` exits 0 if the app answers."""

import sys
import urllib.error
import urllib.request

from audioarr.config import get_settings


def check(port: int, timeout: float = 3.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=timeout) as reply:
            return bool(reply.status == 200)
    except (urllib.error.URLError, OSError):
        return False


if __name__ == "__main__":
    sys.exit(0 if check(get_settings().port) else 1)
