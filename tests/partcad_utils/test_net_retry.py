#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What says a download failed for the moment only, and what must not be taken for it."""

import pytest

from partcad_utils import net_retry


@pytest.mark.parametrize(
    "text",
    [
        # As CI met them: pip's traceback, pip's warnings before it found "nothing", and the Docker daemon.
        "pip._vendor.urllib3.exceptions.ReadTimeoutError: HTTPSConnectionPool(host='x', port=443): Read timed out.",
        "WARNING: Retrying after connection broken by 'ReadTimeoutError(\"...\")': /simple/sdf-fork/\n"
        "ERROR: No matching distribution found for sdf-fork",
        'httpReadSeeker: failed open: failed to do request: Get "https://ghcr.io/v2/x": EOF',
        "unexpected EOF",
        "('Connection broken: IncompleteRead(10 bytes read, 20 more expected)',)",
        "read tcp 10.0.0.1:4000->1.2.3.4:443: read: connection reset by peer",
        "read tcp 10.0.0.1:4000->1.2.3.4:443: i/o timeout",
        "net/http: TLS handshake timeout",
        "net/http: request canceled (Client.Timeout exceeded while awaiting headers)",
        "ERROR: HTTP error 503 while getting https://files.pythonhosted.org/x.whl",
        "502 Server Error: Bad Gateway for url: https://pypi.org/simple/x/",
        "received unexpected HTTP status: 503 Service Unavailable",
        "unexpected status from GET request to https://ghcr.io/v2/x: 502 Bad Gateway",
        "Tunnel connection failed: 503 Service Unavailable",
    ],
)
def test_what_may_pass(text):
    assert net_retry.says_passing(text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        None,
        "ERROR: No matching distribution found for nosuch==1",
        "connection broken by 'SSLError(CERTIFICATE_VERIFY_FAILED)'",
        "404 Client Error: Not Found for url: https://pypi.org/simple/x/",
        "manifest unknown",
        "unauthorized: authentication required",
        "no space left on device",
        # Nothing was reached, as on a machine with no network.
        "dial tcp: lookup ghcr.io: no such host",
        "dial tcp 1.2.3.4:443: i/o timeout",
        "net/http: request canceled while waiting for connection (Client.Timeout exceeded while awaiting headers)",
        "NewConnectionError: Failed to establish a new connection: [Errno 101] Network is unreachable",
        "Tunnel connection failed: 407 Proxy Authentication Required",
        # Python's own, from a package that does not build.
        "EOFError: EOF when reading a line",
        "SyntaxError: unexpected EOF while parsing",
    ],
)
def test_what_is_an_answer(text):
    assert not net_retry.says_passing(text)


def test_it_is_asked_for_again_so_many_times_and_says_why(monkeypatch):
    said = []
    monkeypatch.setattr(net_retry.pc_logging, "warning", lambda message, *args: said.append(message % args))
    why = "Retrying after 'ReadTimeoutError()'\nERROR: No matching distribution found for x\n"

    waits = [net_retry.again("Installing x", attempt, why) for attempt in range(net_retry.RETRIES + 1)]

    assert waits == [5, 15, 45, None]
    assert len(said) == net_retry.RETRIES
    # The reason, and not what pip concluded from it.
    assert "ReadTimeoutError" in said[0] and "No matching" not in said[0]


def test_a_caller_may_ask_for_fewer(monkeypatch):
    said = []
    monkeypatch.setattr(net_retry.pc_logging, "warning", lambda message, *args: said.append(message % args))
    assert [net_retry.again("Downloading x", attempt, "slow", 1) for attempt in range(2)] == [5, None]
    assert net_retry.again("Downloading x", 0, "gone", 0) is None
    assert len(said) == 1 and "(1/1)" in said[0]


def test_an_error_with_nothing_to_say_is_named(monkeypatch):
    said = []
    monkeypatch.setattr(net_retry.pc_logging, "warning", lambda message, *args: said.append(message % args))
    net_retry.again("Downloading x", 0, TimeoutError())
    assert "TimeoutError" in said[0]
