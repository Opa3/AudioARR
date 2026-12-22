import socket

from audioarr.healthcheck import check


def test_healthcheck_fails_when_nothing_listens() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]

    assert check(free_port, timeout=0.5) is False
