#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for starting the daemon (the non-forking parts).

Where the socket lives and whether anything answers on it is
`partcad_utils.workspace`, tested there; stopping and enumerating daemons is
`partcad_client.daemon`, tested there. What is left here is the service's
own half: `ensure_daemon` reusing a daemon that is already serving. Its
Windows branch is `test_daemon_windows.py`, which is a separate module because
the AF_UNIX guard below skips this one on the platform that branch is about.
"""

import os
import pathlib
import shutil
import socket
import tempfile
import threading
import time

import pytest

from partcad_service_json_rpc import daemon
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.methods import build_registry
from partcad_service_json_rpc.transport.socket_server import SocketServer
from partcad_utils.workspace import EndpointError

if not hasattr(socket, "AF_UNIX"):
    pytest.skip("AF_UNIX not available on this platform", allow_module_level=True)


@pytest.fixture
def socket_dir():
    """A directory short enough to hold an AF_UNIX socket path.

    ``sun_path`` is 104 bytes on macOS and 108 on Linux; pytest's ``tmp_path``
    spends most of that before the socket name is appended, so binding under it
    fails with "AF_UNIX path too long". Defined per-module because this package
    and ``partcad`` both have a ``tests`` package, so two ``tests.conftest``
    modules would collide in a run that collects both.
    """
    path = tempfile.mkdtemp(prefix="pcs", dir="/tmp")
    try:
        yield pathlib.Path(path)
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _wait_until_listening(path, timeout=5.0):
    """Block until the server at ``path`` accepts connections.

    ``serve_unix()`` creates the socket *file* at bind() and only accepts after
    listen(), so waiting for the file to exist returns too early and the next
    connect is refused - a race a loaded CI runner loses (ECONNREFUSED on both
    Linux and macOS). Probing with a real connect is the only signal that means
    "ready".
    """
    deadline = time.monotonic() + timeout
    while True:
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.connect(path)
            return
        except (ConnectionRefusedError, FileNotFoundError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)
        finally:
            probe.close()


def _serve(path, registry):
    server = SocketServer(Session(), registry)
    threading.Thread(target=server.serve_unix, args=(path,), daemon=True).start()
    _wait_until_listening(path)
    return server


def test_ensure_daemon_keeps_a_daemon_too_busy_to_answer(monkeypatch, capsys):
    """A daemon serves one request at a time; one that is busy is not one that is gone.

    Replacing it is how thirteen clients started at once came to be served by
    three daemons for one workspace. Here nothing ever answers, and the launcher
    still hands out the socket rather than unlinking it and starting another.
    """
    import shutil
    import tempfile

    home = tempfile.mkdtemp(prefix="pch", dir="/tmp")
    state = os.path.join(home, ".partcad")
    root = "/some/root"
    sock = daemon.socket_path(root, state)
    os.makedirs(os.path.dirname(sock), exist_ok=True)
    busy = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    busy.bind(sock)
    busy.listen(8)
    started = []
    monkeypatch.setattr(daemon, "_serve_detached", lambda *args: started.append(args))
    try:
        returned = daemon.ensure_daemon(lambda: Session(), root_path=root, liveness_timeout=0.2, state_dir=state)
        assert returned == sock
        assert capsys.readouterr().out.strip() == sock
        assert started == []
        assert os.path.exists(sock)
    finally:
        busy.close()
        shutil.rmtree(home, ignore_errors=True)


def test_ensure_daemon_starts_nothing_where_no_daemon_can_serve(monkeypatch):
    """A state directory no daemon can live in is refused, not replaced by another."""
    started = []
    monkeypatch.setattr(daemon, "_serve_detached", lambda *args: started.append(args))
    with pytest.raises(EndpointError, match="too long"):
        daemon.ensure_daemon(lambda: Session(), root_path="/some/root", state_dir="/" + "x" * 120)
    assert started == []


def test_ensure_daemon_returns_existing_socket_when_alive(monkeypatch, capsys):
    # A short HOME under /tmp keeps the AF_UNIX socket path under ~108 chars
    # (pytest's tmp_path is far too deep once the workspace subdirs are added).
    import shutil
    import tempfile

    home = tempfile.mkdtemp(prefix="pch", dir="/tmp")
    state = os.path.join(home, ".partcad")
    root = "/some/root"
    sock = daemon.socket_path(root, state)
    os.makedirs(os.path.dirname(sock), exist_ok=True)
    server = _serve(sock, build_registry())
    try:
        returned = daemon.ensure_daemon(lambda: Session(), root_path=root, state_dir=state)
        assert returned == sock
        assert capsys.readouterr().out.strip() == sock  # path printed to stdout
    finally:
        server.stop()
        shutil.rmtree(home, ignore_errors=True)


# ---- what the daemon writes, through the descriptor of its directory ---------


@pytest.fixture
def directory(tmp_path):
    from partcad_utils.workspace import DaemonDir

    opened = DaemonDir(os.open(str(tmp_path), os.O_RDONLY), str(tmp_path))
    yield opened
    opened.close()


def test_the_pid_file_is_written_through_the_directory(directory, tmp_path):
    daemon._write_pid(directory)
    assert (tmp_path / "pid").read_text() == str(os.getpid())


def test_a_pid_file_that_is_a_link_is_not_written_through(directory, tmp_path):
    victim = tmp_path.parent / ("%s-victim" % tmp_path.name)
    victim.write_text("precious")
    os.symlink(str(victim), str(tmp_path / "pid"))
    daemon._write_pid(directory)  # refused, and not fatal: the pid file only helps a waiter
    assert victim.read_text() == "precious"
    # Nor is the link removed as if it were this daemon's pid file.
    daemon._cleanup(directory)
    assert os.path.islink(str(tmp_path / "pid"))


def test_the_daemon_s_output_goes_to_daemon_log_in_its_directory(directory, tmp_path, monkeypatch):
    import sys

    class Stream:
        def __init__(self, fd):
            self.fd = fd

        def fileno(self):
            return self.fd

    # Under pytest the standard streams are captured and have no descriptors;
    # what is checked is which ones would be replaced, with what.
    for index, name in enumerate(("stdin", "stdout", "stderr")):
        monkeypatch.setattr(sys, name, Stream(1000 + index))
    duplicated = []
    monkeypatch.setattr(daemon.os, "dup2", lambda fd, fd2: duplicated.append(fd2))
    daemon._redirect_std_fds(directory)
    assert (tmp_path / "daemon.log").exists()
    assert duplicated == [1000, 1001, 1002]


def test_the_socket_is_bound_private_without_a_chmod(monkeypatch):
    """A `chmod` of the socket's path follows whatever is at it by then; the mode is set by the umask instead."""
    home = tempfile.mkdtemp(prefix="pch", dir="/tmp")
    state = os.path.join(home, ".partcad")
    root = "/some/root"
    started = []
    monkeypatch.setattr(daemon, "_serve_detached", lambda *args: started.append(args))
    chmod = os.chmod

    def no_chmod_of_the_socket(path, *args, **kwargs):
        if os.fspath(path).endswith("socket"):
            pytest.fail("chmod(%r)" % (path,))
        return chmod(path, *args, **kwargs)

    monkeypatch.setattr(daemon.os, "chmod", no_chmod_of_the_socket)
    try:
        sock = daemon.ensure_daemon(lambda directory: Session(), root_path=root, state_dir=state)
        assert os.stat(sock).st_mode & 0o777 == 0o600
        server_sock, _, directory = started[0][:3]
        server_sock.close()
        # The launcher's copy of the directory is closed once it returns.
        with pytest.raises(OSError):
            os.fstat(directory.fd)
    finally:
        shutil.rmtree(home, ignore_errors=True)
