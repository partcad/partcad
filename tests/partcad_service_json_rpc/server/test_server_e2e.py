#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The executable, and a client that is no part of PartCAD.

What `test_gateway.py` holds over methods of its own, once as it is: `partcad-json-rpc --http` in a process of its own,
with PartCAD in it. No method asked for here needs a CAD sandbox.
"""

import asyncio
import json
import os
import re
import shutil
import signal
import time

import aiohttp
from gateway_harness import EXAMPLES, Caller, data_for

from partcad_utils import workspace_config
from partcad_utils.server_protocol import CLOSE_RESTARTING, RESTARTING


def test_a_package_is_served_by_a_real_server(server_process, state_dir):
    """What stage 2 proves itself by: the generated token, `rpc.discover`, a read, and the audit line of each."""
    root = os.path.join(state_dir, "robot")
    shutil.copytree(os.path.join(EXAMPLES, "produce_part_basic"), root)
    # What a user of this machine set for their own copy at that path is nothing to a server (specification 56).
    workspace_config.change(root, state_dir, {"country": "SE"})
    server = server_process(data_for(root))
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
                client.events.clear()
                await client.call("daemon.status.config", {})
                said = "".join(str(event["params"].get("message")) for event in client.events)
                assert "Configuration file" in said and "country" in said
                assert "country: SE" not in said and "this workspace" not in said
                outside = await client.call("context.create", {"url": "file:///"})
                assert "reads only its workspace" in outside["error"]["message"]
                return (await client.call("server.status"))["result"]

    status = asyncio.run(run())
    assert (status["connections"], status["contexts"]) == (1, 1)

    # Specification 48: that is all there is, and no daemon was started for the workspace.
    from partcad_client import daemon

    assert daemon.live_daemon_dirs(state_dir=state_dir) == []
    # What was logged is in the server's own directory as well, whoever was told of it.
    with open(os.path.join(state_dir, "server", "partcad.log"), encoding="utf-8") as f:
        assert "cube" in f.read()
    server.process.send_signal(signal.SIGTERM)
    assert server.process.wait(120) == 0
    lines = server.lines()
    assert [(line["event"], line.get("method"), line.get("outcome")) for line in lines] == [
        ("connect", None, None),
        ("call", "rpc.discover", "ok"),
        ("call", "context.create", "ok"),
        ("call", "list.objects", "ok"),
        ("call", "daemon.status.config", "ok"),
        ("call", "context.create", "error"),
        ("call", "server.status", "ok"),
        ("disconnect", None, None),
    ]
    assert {line["principal"] for line in lines} == {"token:default"}
    assert tokens[0] not in json.dumps(lines)


def test_sigterm_finishes_the_request_that_runs_and_exits(server_process, state_dir, make_workspace, slow_archive):
    """Specification 10, of the process: the signal, '/readyz', the answer, and the exit."""
    root = make_workspace("robot")
    with open(os.path.join(root, "partcad.yaml"), "a", encoding="utf-8") as f:
        f.write("dependencies:\n  slow:\n    type: tar\n    url: %s\n" % slow_archive.url)
    server = server_process(data_for(root, shutdown={"grace": 90}, auth={"token": {"value": "t" * 40}}))
    url = server.url()

    async def run():
        headers = {"Authorization": "Bearer " + "t" * 40}
        async with aiohttp.ClientSession(trust_env=False) as http:
            async with http.ws_connect(url + "/v1/connect/robot", headers=headers) as ws:
                client = Caller(ws)
                context = (await client.call("context.create", {}))["result"]["context"]
                request = await client.ask("list.packages", {"context": context, "recursive": True})
                assert await asyncio.to_thread(slow_archive.asked.wait, 60)
                assert (await http.get(url + "/readyz")).status == 200
                server.process.send_signal(signal.SIGTERM)
                deadline = time.monotonic() + 60
                while (await http.get(url + "/readyz")).status != 503:
                    assert time.monotonic() < deadline
                    await asyncio.sleep(0.05)
                assert server.process.poll() is None
                slow_archive.finish.set()
                assert "error" not in await client.answer(request)
                assert await client.message() is None

    asyncio.run(run())
    assert server.process.wait(60) == 0


def test_a_server_that_is_done_waiting_goes_though_something_still_runs(
    server_process, state_dir, make_workspace, slow_archive
):
    root = make_workspace("robot")
    with open(os.path.join(root, "partcad.yaml"), "a", encoding="utf-8") as f:
        f.write("dependencies:\n  slow:\n    type: tar\n    url: %s\n" % slow_archive.url)
    server = server_process(data_for(root, shutdown={"grace": 0}, auth={"token": {"value": "t" * 40}}))
    url = server.url()

    async def run():
        async with aiohttp.ClientSession(trust_env=False) as http:
            headers = {"Authorization": "Bearer " + "t" * 40}
            async with http.ws_connect(url + "/v1/connect/robot", headers=headers) as ws:
                client = Caller(ws)
                context = (await client.call("context.create", {}))["result"]["context"]
                request = await client.ask("list.packages", {"context": context, "recursive": True})
                assert await asyncio.to_thread(slow_archive.asked.wait, 60)
                server.process.send_signal(signal.SIGTERM)
                # Told that it was not finished, so that it can be asked elsewhere, and nothing more.
                assert (await client.answer(request))["error"]["code"] == RESTARTING
                while (message := await client.message()) is not None:
                    assert "id" not in message, message
                assert ws.close_code == CLOSE_RESTARTING

    asyncio.run(run())
    # The download never ends: nothing it is waiting for keeps the process.
    assert server.process.wait(60) == 0


def test_a_server_nobody_configured_serves_the_workspace_it_is_started_in(server_process, make_workspace):
    """Specification 49."""
    root = make_workspace("robot")
    server = server_process(None, address="127.0.0.1:0", cwd=root)
    url = server.url()
    assert url.startswith("http://127.0.0.1:")
    (token,) = re.findall(r"pc_[0-9a-f]{12}_\S+", server.said())

    async def run():
        async with aiohttp.ClientSession(trust_env=False) as http:
            open_to_all = {"/healthz", "/v1/info"}
            for path in ("/healthz", "/v1/info", "/v1/connect", "/v1/connect/default", "/v1/rpc/default"):
                method = http.post if "rpc" in path else http.get
                assert (await method(url + path, data=b"{}" if "rpc" in path else None)).status == (
                    200 if path in open_to_all else 401
                ), path
            headers = {"Authorization": "Bearer " + token}
            # What the service had before it asked anybody who they are.
            call = {"jsonrpc": "2.0", "id": 1, "method": "version"}
            assert (await http.post(url + "/rpc", json=call, headers=headers)).status == 404
            assert (await http.get(url + "/events", headers=headers)).status == 404
            answered = await http.post(url + "/v1/rpc/default", json=call, headers=headers)
            assert (await answered.json())["result"]["partcad"]
            async with http.ws_connect(url + "/v1/connect/default", headers=headers) as ws:
                client = Caller(ws)
                await client.call("package.load", {})
                return [event["params"]["root"] for event in client.events if event["method"] == "packageLoaded"]

    assert asyncio.run(run()) == ["//robot"]


def test_two_servers_do_not_share_a_state_directory(server_process, make_workspace):
    root = make_workspace("robot")
    first = server_process(data_for(root, auth={"token": {"value": "t" * 40}}))
    first.url()
    second = server_process(data_for(root, auth={"token": {"value": "t" * 40}}))
    assert second.process.wait(60) == 2
    assert "Another PartCAD server" in second.said() and "Traceback" not in second.said()


def test_a_socket_serves_this_user(server_process, state_dir, make_workspace):
    """The smallest service of a machine: a unix socket, `peer`, and nothing that listens on the network."""
    path = os.path.join(state_dir, "server", "server.sock")
    server = server_process({"listen": [{"address": "unix:" + path, "auth": ["peer"]}]})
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
