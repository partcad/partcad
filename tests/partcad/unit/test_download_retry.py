#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A file or a tarball whose server fails for a moment is asked for again; one it does not have is not.

Over HTTP from a private loopback port, by a server that is told how to fail:
which exceptions 'aiohttp' and 'requests' make of a dropped connection or a body
that ends early is what the retry goes by, so nothing here stands in for them.
"""

import asyncio
import contextlib
import errno
import http.server
import io
import socket
import tarfile
import threading

import aiohttp
import pytest
import requests
import urllib3.exceptions
from http_server import _loopback_is_never_proxied

from partcad import file_factory_url, project_factory_tar
from partcad.file_factory_url import FileFactoryUrl
from partcad.project_factory_tar import ProjectFactoryTar
from partcad_utils import net_retry

QUERY = "?token=hunter2"


def _archive():
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        info = tarfile.TarInfo("partcad.yaml")
        # Not compressible, so that half of the archive ends inside this member.
        content = bytes((i * i * 7 + (i >> 3)) % 251 for i in range(200_000))
        info.size = len(content)
        tar.addfile(info, io.BytesIO(content))
    return data.getvalue()


BODY = _archive()


@contextlib.contextmanager
def _failing(failures):
    """Serve BODY after the 'failures' (a status, "drop", "truncate", "end" or "stall"), yielding '(url, what was asked for)'."""
    failures = list(failures)
    asked = []
    over = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            failure = failures.pop(0) if failures else None
            if isinstance(failure, int):
                self.send_error(failure)
                return
            if failure == "drop":
                self.close_connection = True
                return
            if failure == "redirect":
                # To a URL signed for whoever asked, which then fails.
                self.send_response(302)
                self.send_header("Location", "/signed?signature=hunter3")
                self.end_headers()
                return
            self.send_response(200)
            if failure != "end":
                self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            self.wfile.write(BODY[: len(BODY) // 2] if failure in ("truncate", "end", "stall") else BODY)
            if failure == "stall":
                over.wait(60)

        def log_message(self, format, *args):  # pylint: disable=redefined-builtin
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with _loopback_is_never_proxied():
            yield "http://127.0.0.1:%d/pkg.tar.gz%s" % (server.server_address[1], QUERY), asked
    finally:
        over.set()
        server.shutdown()
        server.server_close()
        thread.join()


class _File(FileFactoryUrl):
    def __init__(self, url):  # pylint: disable=super-init-not-called
        self.url = url


class _Tar(ProjectFactoryTar):
    def __init__(self):  # pylint: disable=super-init-not-called
        self.auth_user = self.auth_pass = self.import_rel_path = None


def _file(url, tmp_path):
    path = tmp_path / "file"
    asyncio.run(_File(url)._download(str(path)))
    assert path.read_bytes() == BODY


def _tar(url, tmp_path):
    cache = tmp_path / "cache"
    path = _Tar()._extract(url, cache_dir=str(cache))
    with tarfile.open(fileobj=io.BytesIO(BODY)) as tar:
        member = tar.extractfile("partcad.yaml")
        assert member is not None
        with open("%s/partcad.yaml" % path, "rb") as f:
            assert f.read() == member.read()
    # Nothing of the attempts that failed is left beside it.
    assert not [entry for entry in cache.rglob("*") if entry.name.endswith(".partial")]


@pytest.fixture
def warnings(monkeypatch):
    said = []
    monkeypatch.setattr(net_retry, "PATIENCE", 0)
    monkeypatch.setattr(net_retry.pc_logging, "warning", lambda message, *args: said.append(message % args))
    return said


@pytest.mark.parametrize("download", [_file, _tar])
@pytest.mark.parametrize("failure", [503, 429, "drop", "truncate"])
def test_a_download_that_failed_for_the_moment_is_asked_for_again(download, failure, tmp_path, warnings):
    with _failing([failure] * net_retry.RETRIES) as (url, asked):
        download(url, tmp_path)
    assert len(asked) == net_retry.RETRIES + 1
    # 'aiohttp' asks again by itself, once and at once, where a connection was dropped before any answer.
    assert 1 <= len(warnings) <= net_retry.RETRIES
    # What a URL carries to be let in is not for a log.
    assert not any("hunter2" in line for line in warnings), warnings


def test_an_archive_that_ends_early_with_no_length_to_miss_is_asked_for_again(tmp_path, warnings):
    """Only 'gzip' notices; a file of no known length cannot be told from a whole one."""
    with _failing(["end"]) as (url, asked):
        _tar(url, tmp_path)
    assert len(asked) == 2


@pytest.mark.parametrize("download", [_file, _tar])
def test_a_download_that_goes_quiet_part_of_the_way_is_asked_for_again(download, tmp_path, warnings, monkeypatch):
    monkeypatch.setattr(file_factory_url, "STALL_SECONDS", 2)
    monkeypatch.setattr(project_factory_tar, "READ_TIMEOUT", 2)
    with _failing(["stall"]) as (url, asked):
        download(url, tmp_path)
    assert len(asked) == 2


@pytest.mark.parametrize("download", [_file, _tar])
def test_what_a_redirect_was_signed_with_is_not_logged(download, tmp_path, warnings):
    """The error names the URL that failed, which is not the one that was asked for."""
    with _failing(["redirect", 503]) as (url, asked):
        download(url, tmp_path)
    assert asked[1].endswith("signature=hunter3")
    assert len(warnings) == 1 and "503" in warnings[0]
    assert "hunter" not in warnings[0], warnings


@pytest.mark.parametrize("download", [_file, _tar])
@pytest.mark.parametrize("status", [404, 403, 501])
def test_an_answer_about_the_file_is_taken_at_once(download, status, tmp_path, warnings):
    with _failing([status]) as (url, asked):
        with pytest.raises((aiohttp.ClientResponseError, RuntimeError), match=str(status)):
            download(url, tmp_path)
    assert len(asked) == 1
    assert not warnings


@pytest.mark.parametrize("download", [_file, _tar])
def test_one_that_goes_on_failing_is_given_up_on(download, tmp_path, warnings):
    with _failing([503] * 10) as (url, asked):
        with pytest.raises((aiohttp.ClientResponseError, RuntimeError), match="503"):
            download(url, tmp_path)
    assert len(asked) == net_retry.RETRIES + 1


@pytest.mark.parametrize("download", [_file, _tar])
def test_a_server_never_reached_is_reported_at_once(download, tmp_path, warnings):
    """What a machine with no network looks like: each file would only be reported later."""
    # The near end of a connection: a port that is held and that nothing listens on. One that is only bound will not
    # do, since macOS leaves a connection to it unanswered rather than refusing it.
    with _loopback_is_never_proxied(), socket.create_server(("127.0.0.1", 0)) as listener:
        with socket.create_connection(listener.getsockname()) as held:
            with pytest.raises((aiohttp.ClientError, RuntimeError)):
                download("http://127.0.0.1:%d/pkg.tar.gz" % held.getsockname()[1], tmp_path)
    assert not warnings


def _windows_gave_up():
    error = OSError(errno.EINVAL, "The semaphore timeout period has expired")
    error.winerror = 121
    return error


@pytest.mark.parametrize(
    "reason, retries",
    [
        (OSError(errno.ETIMEDOUT, "Operation timed out"), net_retry.UNANSWERED_RETRIES),
        (_windows_gave_up(), net_retry.UNANSWERED_RETRIES),
        (OSError(errno.ECONNREFUSED, "Connection refused"), 0),
        (socket.gaierror(socket.EAI_NONAME, "Name or service not known"), 0),
    ],
    ids=["the system gave up", "windows gave up", "refused", "unknown host"],
)
def test_a_connection_the_system_gave_up_on_is_told_from_a_refused_one(reason, retries):
    """'aiohttp' raises one error for all of them where the system's own limit is the shorter one."""
    error = aiohttp.ClientConnectorError(None, reason)  # pyright: ignore[reportArgumentType]
    assert file_factory_url._retries(error) == retries  # pylint: disable=protected-access


@pytest.mark.parametrize("download", [_file, _tar])
def test_a_connection_nobody_answered_in_time_is_tried_once_more(download, tmp_path, warnings, monkeypatch):
    """Raised here rather than met: which address leaves a connection unanswered is up to the machine."""
    asked = []

    async def unanswered(url):
        asked.append(url)
        raise aiohttp.ConnectionTimeoutError("Connection timeout to host %s" % url)

    def unanswered_tar(_self, url, _staging):
        asked.append(url)
        raise requests.ConnectTimeout("Connection to %s timed out. (connect timeout=60)" % url)

    monkeypatch.setattr(file_factory_url, "_fetch", unanswered)
    monkeypatch.setattr(ProjectFactoryTar, "_fetch", unanswered_tar)
    with pytest.raises((aiohttp.ClientError, RuntimeError)):
        download("https://example.com/pkg.tar.gz" + QUERY, tmp_path)
    assert len(asked) == 1 + net_retry.UNANSWERED_RETRIES
    assert len(warnings) == net_retry.UNANSWERED_RETRIES and "hunter2" not in warnings[0], warnings


@pytest.mark.parametrize(
    "reason, retries",
    [
        (urllib3.exceptions.ConnectTimeoutError("timed out"), net_retry.UNANSWERED_RETRIES),
        (urllib3.exceptions.NewConnectionError(None, "Connection refused"), 0),
    ],
    ids=["unanswered", "refused"],
)
def test_a_proxy_that_did_not_answer_is_told_from_one_that_refused(reason, retries):
    """'requests' raises a 'ProxyError' for both: what it was raised from is what tells them apart."""
    error = requests.exceptions.ProxyError("Unable to connect to proxy")
    error.__context__ = urllib3.exceptions.ProxyError("Unable to connect to proxy", reason)
    error.__context__.__cause__ = reason
    assert project_factory_tar._retries(error) == retries  # pylint: disable=protected-access
