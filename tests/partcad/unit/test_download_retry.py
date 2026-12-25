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
import http.server
import io
import tarfile
import threading

import aiohttp
import pytest
from http_server import _loopback_is_never_proxied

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
    """Serve BODY after the 'failures' (a status, "drop" or "truncate"), yielding '(url, what was asked for)'."""
    failures = list(failures)
    asked = []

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
            self.send_response(200)
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            self.wfile.write(BODY[: len(BODY) // 2] if failure == "truncate" else BODY)

        def log_message(self, format, *args):  # pylint: disable=redefined-builtin
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with _loopback_is_never_proxied():
            yield "http://127.0.0.1:%d/pkg.tar.gz%s" % (server.server_address[1], QUERY), asked
    finally:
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
    with _loopback_is_never_proxied():
        with pytest.raises((aiohttp.ClientError, RuntimeError)):
            download("http://127.0.0.1:1/pkg.tar.gz", tmp_path)
    assert not warnings
