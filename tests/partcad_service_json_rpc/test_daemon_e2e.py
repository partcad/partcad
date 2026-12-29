#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""End-to-end test of the socket daemon started by the real executable."""

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import pytest

import partcad_service_json_rpc
from partcad_utils import workspace
from partcad_utils.framing import read_message, write_message

if not hasattr(socket, "AF_UNIX"):
    pytest.skip("AF_UNIX not available on this platform", allow_module_level=True)


@pytest.fixture
def short_dirs():
    # AF_UNIX socket paths cap at ~108 chars; pytest's tmp_path is far too deep,
    # so use a short HOME/workspace under /tmp for a realistic path length.
    home = tempfile.mkdtemp(prefix="pch", dir="/tmp")
    workdir = tempfile.mkdtemp(prefix="pcw", dir="/tmp")
    try:
        yield home, workdir
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(workdir, ignore_errors=True)


def _run_launcher(workdir, env):
    return subprocess.run(
        [sys.executable, "-m", "partcad_service_json_rpc", "--socket"],
        cwd=workdir,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_socket_daemon_starts_reuses_and_stops(short_dirs):
    home, workdir = short_dirs
    src_root = os.path.dirname(os.path.dirname(partcad_service_json_rpc.__file__))
    env = dict(
        os.environ,
        HOME=home,
        PYTHONPATH=src_root + os.pathsep + os.environ.get("PYTHONPATH", ""),
    )

    # First launch starts a detached daemon and prints its socket path.
    first = _run_launcher(workdir, env)
    assert first.returncode == 0, first.stderr
    sock = first.stdout.strip()
    assert sock.endswith("/socket")
    assert os.path.exists(sock)
    # It says where it listens before it has built the session it answers from,
    # which took 4 s on an idle machine that had not run it before.
    assert workspace.is_alive(sock, timeout=60)

    try:
        # Second launch finds the live daemon and prints the same path (no new one).
        second = _run_launcher(workdir, env)
        assert second.stdout.strip() == sock
    finally:
        # Tell the daemon to stop and confirm it goes away.
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.connect(sock)
        stream = client.makefile("rwb")
        write_message(stream, {"jsonrpc": "2.0", "id": 1, "method": "daemon.stop"})
        read_message(stream)
        client.close()

    # Up to 30 s, polled: a daemon that has been told to stop goes as soon as it
    # can, and on a busy runner that can be longer than the 5 s this allowed.
    for _ in range(300):
        if not workspace.is_alive(sock):
            break
        time.sleep(0.1)
    assert not workspace.is_alive(sock)
