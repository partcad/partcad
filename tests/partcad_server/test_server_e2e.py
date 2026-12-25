#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The executable, a real daemon behind it, and a client that is no part of PartCAD.

What `test_gateway.py` holds with stand-ins, once as it is: `partcad-server` in a process of its own, configured by a
file, with a worker it starts itself. No method asked for here needs a CAD sandbox.
"""

import asyncio
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

import aiohttp
import pytest
from gateway_harness import Caller, Workers

import partcad_utils
from partcad_server.config import from_data
from partcad_server.workers import WorkerPool

SRC = os.path.dirname(os.path.dirname(os.path.abspath(partcad_utils.__file__)))
EXAMPLES = os.path.join(os.path.dirname(SRC), "examples")


class Process:
    """`partcad-server`, run: where it listens and what it said."""

    def __init__(self, state_dir, data, *flags):
        self.config = os.path.join(state_dir, "server.yaml")
        with open(self.config, "w", encoding="utf-8") as f:
            json.dump(data, f)
        env = dict(os.environ, PYTHONPATH=SRC, PC_TELEMETRY_TYPE="none")
        self.audit = os.path.join(state_dir, "audit.jsonl")
        self.stderr = os.path.join(state_dir, "stderr")
        with open(self.audit, "wb") as out, open(self.stderr, "wb") as err:
            self.process = subprocess.Popen(
                [sys.executable, "-m", "partcad_server", "--config", self.config, "--internal-state-dir", state_dir]
                + list(flags),
                stdout=out,
                stderr=err,
                env=env,
            )

    def said(self):
        with open(self.stderr, encoding="utf-8") as f:
            return f.read()

    def url(self):
        return self.listening(r"http://\S+")

    def listening(self, where=r"\S+"):
        """Where it listens, once it does."""
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            found = re.search(r"listening on (%s)" % where, self.said())
            if found:
                return found.group(1)
            assert self.process.poll() is None, self.said()
            time.sleep(0.05)
        raise AssertionError("the server did not start:\n" + self.said())

    def lines(self):
        with open(self.audit, encoding="utf-8") as f:
            return [json.loads(line) for line in f]


@pytest.fixture
def server_process(state_dir):
    started = []

    def start(data, *flags):
        started.append(Process(state_dir, data, *flags))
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


def _data(root, **more):
    return {
        "listen": [{"address": "127.0.0.1:0", "auth": ["token"]}],
        "workspaces": {"list": [{"name": "robot", "directory": root}]},
        "diagnostics": {"listen": None},
        **more,
    }


def test_a_package_is_served_through_a_gateway_by_a_real_daemon(server_process, state_dir):
    """What stage 2 proves itself by: the generated token, `rpc.discover`, a read, and the audit line of each."""
    root = os.path.join(state_dir, "robot")
    shutil.copytree(os.path.join(EXAMPLES, "produce_part_basic"), root)
    server = server_process(_data(root))
    url = server.url()
    tokens = re.findall(r"pc_[0-9a-f]{12}_\S+", server.said())
    assert len(tokens) == 1

    async def run():
        headers = {"Authorization": "Bearer " + tokens[0]}
        async with aiohttp.ClientSession(trust_env=False) as http:
            async with http.ws_connect(url + "/v1/connect/robot", headers=headers, timeout=120) as ws:
                client = Caller(ws)
                discovered = (await client.call("rpc.discover"))["result"]["methods"]
                assert "list.objects" in {method["name"] for method in discovered}
                # The client's own sandbox is not the server's to take.
                created = await client.call(
                    "context.create", {"userConfig": {"pythonSandbox": "none", "country": "NL"}}
                )
                context = created["result"]["context"]
                await client.call("list.objects", {"context": context, "kind": "parts"})
                logged = "".join(
                    str(event["params"].get("message")) for event in client.events if event["method"] == "log"
                )
                assert "cube" in logged and "cylinder" in logged
                outside = await client.call("context.create", {"url": "file:///"})
                assert "reads only its workspace" in outside["error"]["message"]
                return [entry["workspace"] for entry in (await client.call("server.status"))["result"]["workers"]]

    assert asyncio.run(run()) == ["robot"]

    # The worker is that workspace's daemon, in the server's own state directory,
    # and goes with the server.
    from partcad_client import daemon

    assert daemon.live_daemon_dirs(state_dir=state_dir)
    server.process.send_signal(signal.SIGTERM)
    assert server.process.wait(120) == 0
    assert daemon.live_daemon_dirs(state_dir=state_dir) == []
    lines = server.lines()
    assert [(line["event"], line.get("method"), line.get("outcome")) for line in lines] == [
        ("connect", None, None),
        ("call", "rpc.discover", "ok"),
        ("call", "context.create", "ok"),
        ("call", "list.objects", "ok"),
        ("call", "context.create", "error"),
        ("call", "server.status", "ok"),
        ("disconnect", None, None),
    ]
    assert {line["principal"] for line in lines} == {"token:default"}
    assert tokens[0] not in json.dumps(lines)


def test_sigterm_finishes_the_request_that_runs_and_exits(server_process, state_dir, make_workspace):
    """Specification 10, of the process: the signal, '/readyz', the answer, and the exit."""
    root = make_workspace("robot")
    release, started = threading.Event(), threading.Event()

    def slow(session, params):
        started.set()
        release.wait(100)
        return "finished"

    data = _data(root, shutdown={"grace": 90}, auth={"token": {"value": "t" * 40}})
    # The worker is this test's own, there before the server is, under the policy the server will ask it for.
    workers = Workers(state_dir, {"list.all": slow})
    workers.start(root, WorkerPool(from_data(data, state_dir))._policy_file(root))
    server = server_process(data)
    url = server.url()

    async def run():
        headers = {"Authorization": "Bearer " + "t" * 40}
        loop = asyncio.get_running_loop()
        async with aiohttp.ClientSession(trust_env=False) as http:
            async with http.ws_connect(url + "/v1/connect/robot", headers=headers) as ws:
                client = Caller(ws)
                request = await client.ask("list.all")
                assert await loop.run_in_executor(None, started.wait, 60)
                assert (await http.get(url + "/readyz")).status == 200
                server.process.send_signal(signal.SIGTERM)
                deadline = time.monotonic() + 60
                while (await http.get(url + "/readyz")).status != 503:
                    assert time.monotonic() < deadline
                    await asyncio.sleep(0.05)
                assert server.process.poll() is None
                release.set()
                assert (await client.answer(request))["result"] == "finished"
                assert await client.message() is None

    try:
        asyncio.run(run())
        assert server.process.wait(60) == 0
    finally:
        release.set()
        workers.stop_all()


def test_two_servers_do_not_share_a_state_directory(server_process, make_workspace):
    root = make_workspace("robot")
    first = server_process(_data(root, auth={"token": {"value": "t" * 40}}))
    first.url()
    second = server_process(_data(root, auth={"token": {"value": "t" * 40}}))
    assert second.process.wait(60) == 2
    assert "Another PartCAD server" in second.said() and "Traceback" not in second.said()


def test_a_socket_serves_this_user_with_no_configuration(server_process, state_dir, make_workspace):
    """A service with no configuration: a unix socket, `peer`, and nothing that listens on the network."""
    server = server_process({})
    path = os.path.join(state_dir, "server", "server.sock")
    deadline = time.monotonic() + 60
    while "listening on" not in server.said():
        assert server.process.poll() is None and time.monotonic() < deadline, server.said()
        time.sleep(0.05)
    assert "listening on unix:" + path in server.said() and "http" not in server.said()
    assert os.stat(path).st_mode & 0o777 == 0o660

    async def run():
        async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path)) as http:
            async with http.ws_connect("http://localhost/v1/connect") as ws:
                info = (await Caller(ws).call("server.info"))["result"]
        assert info["principal"]["auth"] == "peer" and info["role"] == "administrator"

    asyncio.run(run())
    server.process.terminate()
    assert server.process.wait(60) == 0
    assert not os.path.exists(path)
