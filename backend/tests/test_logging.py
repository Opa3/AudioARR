import json
import logging

import pytest

from audioarr.logging import configure_logging, redact, register_secret


def test_registered_secret_is_masked() -> None:
    register_secret("s3cr3t-api-key")

    assert redact("GET /search?apikey=s3cr3t-api-key") == "GET /search?apikey=***"


def test_short_values_are_not_registered() -> None:
    register_secret("ab")

    assert redact("abc") == "abc"


def test_log_output_never_contains_secret(capsys: pytest.CaptureFixture[str]) -> None:
    register_secret("hunter2-token")
    configure_logging("INFO", "text")

    logging.getLogger("test").info("connecting with %s", "hunter2-token")

    output = capsys.readouterr().out
    assert "hunter2-token" not in output
    assert "connecting with ***" in output


def test_json_format_is_valid_json_and_redacted(capsys: pytest.CaptureFixture[str]) -> None:
    register_secret("hunter2-token")
    configure_logging("INFO", "json")

    logging.getLogger("test").warning("token=%s", "hunter2-token")

    record = json.loads(capsys.readouterr().out)
    assert record["level"] == "WARNING"
    assert record["message"] == "token=***"
