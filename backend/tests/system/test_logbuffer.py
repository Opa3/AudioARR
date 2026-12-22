import logging

from audioarr.logbuffer import LogBuffer


def _logger(buffer: LogBuffer, name: str = "audioarr.buffer-test") -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    logger.handlers = [buffer]
    return logger


def test_keeps_the_newest_lines() -> None:
    buffer = LogBuffer(capacity=3)
    logger = _logger(buffer)
    for number in range(5):
        logger.warning("line %d", number)

    assert [line.message for line in buffer.lines()] == ["line 2", "line 3", "line 4"]
    assert [line.id for line in buffer.lines()] == [3, 4, 5]
    assert [line.message for line in buffer.lines(limit=1)] == ["line 4"]
    assert [line.message for line in buffer.lines(after=4)] == ["line 4"]
    assert buffer.counts() == {"WARNING": 3}


def test_level_filter_and_exceptions() -> None:
    buffer = LogBuffer()
    logger = _logger(buffer)
    logger.debug("ignored, below INFO")
    logger.info("info")
    try:
        raise ValueError("boom")
    except ValueError:
        logger.exception("failed")

    assert [line.message for line in buffer.lines()] == ["info", "failed"]
    errors = buffer.lines(min_level=logging.ERROR)
    assert [line.level for line in errors] == ["ERROR"]
    assert errors[0].exception is not None
    assert "ValueError: boom" in errors[0].exception


def test_skips_access_log() -> None:
    access = logging.getLogger("uvicorn.access")
    before = (access.level, access.propagate, list(access.handlers))
    buffer = LogBuffer()
    try:
        _logger(buffer, "uvicorn.access").info('127.0.0.1 - "GET / HTTP/1.1" 200')
    finally:
        access.level, access.propagate, access.handlers = before

    assert buffer.lines() == []
