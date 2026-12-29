#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A server in the test's own process, on a loopback port: see `gateway_harness.py`.

State directories are short on purpose: a socket's path has a limit of some
hundred bytes, which pytest's own temporary directories reach.
"""

import contextlib
import io
import os
import shutil
import socket
import subprocess
import tempfile

import aiohttp
import pytest
from gateway_harness import Caller, Process, Running, User, a_daemon, end_what_runs_in

# Where no server runs: it refuses to on Windows whatever Python has there ('command.run'),
# and needs a unix socket anywhere.
NO_SERVER_HERE = os.name == "nt" or not hasattr(socket, "AF_UNIX")

if NO_SERVER_HERE:
    # Which 'test_config.py' says. What runs a server, keeps its repositories or installs it
    # as a service is for the platforms it runs on: a script that 'sh' runs, a file that is
    # its owner's alone, a unit of systemd's.
    collect_ignore = [
        "test_gateway.py",
        "test_server_e2e.py",
        "test_remote_link.py",
        "test_remote_e2e.py",
        "test_login.py",
        "test_fleet.py",
        "test_tutorial.py",
        "test_restart.py",
        "test_workspaces.py",
        "test_service.py",
    ]


@pytest.fixture
def state_dir():
    directory = os.path.realpath(tempfile.mkdtemp(prefix="pcs-"))
    yield directory
    # Whoever ran `pc` in it, and whether the test passed: a daemon outlives the command that
    # started it, and one whose directory is gone is one nothing finds again.
    end_what_runs_in(directory)
    shutil.rmtree(directory, ignore_errors=True)


@pytest.fixture
def make_workspace(state_dir):
    """Makes a workspace directory called what it is asked for, and answers its path."""

    def make(name):
        root = os.path.join(state_dir, "ws", name)
        os.makedirs(root)
        with open(os.path.join(root, "partcad.yaml"), "w", encoding="utf-8") as f:
            f.write("name: //%s\n" % name)
        return root

    return make


@pytest.fixture
def serving(state_dir):
    """An async context manager running a server on a loopback port over what the test configures."""
    if NO_SERVER_HERE:
        pytest.skip("a server refuses to run here at all")
    from partcad_service_json_rpc.server.app import Gateway
    from partcad_service_json_rpc.server.audit import AuditLog
    from partcad_service_json_rpc.server.config import from_data
    from partcad_service_json_rpc.server.server import Server

    @contextlib.asynccontextmanager
    async def run(data, registry=None):
        data = {
            "listen": [{"address": "127.0.0.1:0", "auth": ["token"]}],
            "diagnostics": {"listen": None},
            "shutdown": {"grace": 5},
            **data,
        }
        config = from_data(data, state_dir)
        os.makedirs(config.server_dir, mode=0o700, exist_ok=True)
        log = io.StringIO()
        gateway = Gateway(config, a_daemon(config, registry), log=AuditLog(stream=log))
        server = Server(gateway)
        await server.start()
        try:
            yield Running(server, log)
        finally:
            await server.stop()

    return run


@pytest.fixture
def connected():
    """An async context manager: a tunnel to a workspace of a running server, as the holder of a token."""

    @contextlib.asynccontextmanager
    async def connect(running, token, workspace=None, headers=None):
        url = running.url + "/v1/connect" + ("" if workspace is None else "/" + workspace)
        async with aiohttp.ClientSession(trust_env=False) as session:
            headers = {"Authorization": "Bearer " + token, **(headers or {})}
            async with session.ws_connect(url, headers=headers, max_msg_size=0) as ws:
                yield Caller(ws)

    return connect


@pytest.fixture
def server_process(state_dir):
    """Starts `partcad-json-rpc --http` as a process of its own with the configuration it is given, and ends it with the test."""
    if NO_SERVER_HERE:
        pytest.skip("a server refuses to run here at all")
    started = []

    def start(data, *flags, **how):
        started.append(Process(state_dir, data, *flags, **how))
        return started[-1]

    yield start
    for server in started:
        if server.process.poll() is None:
            server.process.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                server.process.wait(60)
        if server.process.poll() is None:
            server.process.kill()
            server.process.wait()


@pytest.fixture
def user(state_dir):
    return User(state_dir)
