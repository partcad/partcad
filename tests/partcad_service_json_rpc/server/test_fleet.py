#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a server is that is one of several: section 13.1 of `docs/design/server.md`, specifications 65 to 69."""

import asyncio
import json
import logging
import os
import shutil
import socket
import sys
import threading

import aiohttp
import pytest
from balancer_harness import COOKIE, Balancer
from gateway_harness import EXAMPLES, Process, until
from test_workspaces import Upstream

from partcad_service_json_rpc.server.config import ConfigError, from_data
from partcad_service_json_rpc.server.workspaces import Workspaces

FORBIDDEN, USAGE_ERROR = -32005, -32002
TOKEN = "t" * 40


@pytest.fixture
def upstream(state_dir):
    made = Upstream(state_dir)
    made.push(partcad_yaml="name: //robot\n", arm_py="1\n")
    return made


def _fleet(entry, **more):
    return {
        "roles": {"administrator": ["token:admin"], "editor": ["token:ed"], "viewer": ["token:vi"]},
        "workspaces": {"fixed": True, "list": [{"name": "robot", "readOnly": True, **entry}]},
        **more,
    }


def _moved_to(directory, name, text):
    """Whether the file is there with ``text``: git takes a file away before it writes the one that replaces it."""
    try:
        return _read(directory, name) == text
    except FileNotFoundError:
        return False


def _read(directory, name):
    with open(os.path.join(directory, name), encoding="utf-8") as f:
        return f.read()


# ---- the list, and who writes (specification 65)


def test_the_list_is_the_configuration_s_and_nobody_writes_into_a_workspace(serving, connected, upstream):
    registry = {name: lambda session, params: "served" for name in ("list.all", "render.inline", "render.objects")}

    async def run():
        async with serving(_fleet({"git": {"url": upstream.url, "ref": "main"}}), registry) as running:
            admin, editor = running.token("admin"), running.token("ed")
            async with connected(running, admin, "robot") as client:
                for method, params in (
                    ("server.workspace.add", {"name": "arm", "directory": "/srv/arm"}),
                    ("server.workspace.remove", {"name": "robot"}),
                ):
                    refused = (await client.call(method, params))["error"]
                    assert refused["code"] == USAGE_ERROR and "workspaces.fixed" in refused["message"]
                # An administrator, too, and by what would write rather than by who they are.
                refused = (await client.call("render.objects", {"type": "png"}))["error"]
                assert refused["code"] == FORBIDDEN and "read-only" in refused["message"]
                assert "'render.objects'" in refused["message"] and "administrator" not in refused["message"]
                for method in ("list.all", "render.inline"):
                    assert (await client.call(method))["result"] == "served"
                entry = (await client.call("server.workspace.list"))["result"]["workspaces"][0]
                assert entry["readOnly"] is True and entry["role"] == "administrator"
                pushed = upstream.push(arm_py="2\n")
            # The same, asked over plain HTTP.
            async with aiohttp.ClientSession(trust_env=False) as http:
                call = {"jsonrpc": "2.0", "id": 1, "method": "render.objects", "params": {"type": "png"}}
                headers = {"Authorization": "Bearer " + admin}
                async with http.post(running.url + "/v1/rpc/robot", json=call, headers=headers) as answer:
                    assert answer.status == 403 and "read-only" in (await answer.json())["error"]["message"]
            async with connected(running, editor, "robot") as client:
                moved = (await client.call("server.workspace.sync", {"name": "robot"}))["result"]
                assert moved["commit"] == pushed
            async with connected(running, running.token("vi"), "robot") as client:
                refused = (await client.call("server.workspace.sync", {"name": "robot"}))["error"]
                assert refused["code"] == FORBIDDEN
            assert {line["outcome"] for line in running.lines("call") if line["method"] == "render.objects"} == set()

    asyncio.run(run())


def test_what_was_added_before_the_list_was_fixed_is_not_served(state_dir, make_workspace, caplog):
    config = from_data({"workspaces": {"list": [{"name": "robot", "directory": make_workspace("robot")}]}}, state_dir)
    os.makedirs(config.server_dir)
    Workspaces(config, turn=None).add({"name": "arm", "directory": make_workspace("arm")})
    config.workspaces_fixed = True
    with caplog.at_level(logging.WARNING):
        assert [one.name for one in Workspaces(config, turn=None)] == ["robot"]
    assert "workspaces.fixed" in caplog.text
    config.workspaces_fixed = False
    assert [one.name for one in Workspaces(config, turn=None)] == ["robot", "arm"]


def test_every_line_says_which_server_wrote_it(serving, connected, make_workspace):
    root = make_workspace("robot")

    async def ask(name, **more):
        async with serving(_fleet({"directory": root}, **more)) as running:
            async with connected(running, running.token(name)) as client:
                await client.call("server.info")
                node = (await client.call("server.info"))["result"]["node"]
            assert {line["node"] for line in running.lines()} == {node} and running.lines("connect")
            return node

    assert asyncio.run(ask("admin", audit={"node": "i-0123"})) == "i-0123"
    assert asyncio.run(ask("vi")) == socket.gethostname()


# ---- a branch, followed (specification 66)


def test_a_workspace_nobody_writes_into_is_moved_between_two_requests(serving, connected, upstream, monkeypatch):
    from partcad_service_json_rpc.server import app

    monkeypatch.setattr(app, "REFRESH_LOOK_SECONDS", 0.02)
    go, begun = threading.Event(), threading.Event()

    def look(session, params):
        begun.set()
        assert go.wait(60)
        return "looked"

    async def run():
        data = _fleet({"git": {"url": upstream.url, "ref": "main", "refresh": 10}})
        async with serving(data, registry={"list.all": look, "bom": lambda session, params: "served"}) as running:
            workspace = running.gateway.workspaces.get("robot")
            async with connected(running, running.token("vi"), "robot") as client:
                assert (await client.call("bom"))["result"] == "served"
                asked = await client.ask("list.all")
                await until(begun.is_set)
                workspace.refresh = 0.05
                upstream.push(arm_py="2\n")
                await asyncio.sleep(0.5)
                # Not under a request that may be reading it.
                assert _read(workspace.directory, "arm.py") == "1\n"
                go.set()
                assert (await client.answer(asked))["result"] == "looked"
                # And with the client there still.
                await until(lambda: _moved_to(workspace.directory, "arm.py", "2\n"))
                # What a script left behind keeps it at no commit for ever.
                with open(os.path.join(workspace.directory, "left.txt"), "w", encoding="utf-8") as f:
                    f.write("by a script")
                upstream.push(arm_py="3\n")
                await until(lambda: _moved_to(workspace.directory, "arm.py", "3\n"))
                assert not os.path.exists(os.path.join(workspace.directory, "left.txt"))
                assert (await client.call("bom"))["result"] == "served"

    try:
        asyncio.run(run())
    finally:
        go.set()


def test_one_that_waits_for_its_turn_holds_up_no_other(serving, connected, upstream, monkeypatch):
    from partcad_service_json_rpc.server import app

    monkeypatch.setattr(app, "REFRESH_LOOK_SECONDS", 0.02)
    go, begun = threading.Event(), threading.Event()

    def look(session, params):
        begun.set()
        assert go.wait(60)

    async def run():
        data = _fleet({"git": {"url": upstream.url, "refresh": 10}})
        data["workspaces"]["list"].append({**data["workspaces"]["list"][0], "name": "arm"})
        async with serving(data, registry={"list.all": look, "bom": lambda session, params: "served"}) as running:
            token = running.token("vi")
            robot, arm = (running.gateway.workspaces.get(name) for name in ("robot", "arm"))
            async with connected(running, token, "robot") as client, connected(running, token, "arm") as other:
                await other.call("bom")
                asked = await client.ask("list.all")
                await until(begun.is_set)
                robot.refresh = arm.refresh = 0.05
                upstream.push(arm_py="2\n")
                await until(lambda: _moved_to(arm.directory, "arm.py", "2\n"))
                assert _read(robot.directory, "arm.py") == "1\n"
                go.set()
                await client.answer(asked)
                await until(lambda: _moved_to(robot.directory, "arm.py", "2\n"))

    try:
        asyncio.run(run())
    finally:
        go.set()


# ---- before the first caller (specification 68)


async def _ready(url):
    async with aiohttp.ClientSession(trust_env=False) as http, http.get(url + "/readyz") as answer:
        return answer.status


@pytest.mark.parametrize("how", ["finished", "out of time", "failed"])
def test_a_server_is_ready_once_it_is_warm(serving, make_workspace, caplog, how):
    go, asked = threading.Event(), []

    def warm_up(session, params):
        asked.append(params["url"])
        assert go.wait(60)
        return {"problems": ["there is no Python"] if how == "failed" else []}

    root = make_workspace("robot")

    async def run():
        warmup = {"workspaces": ["robot"], "timeout": 1 if how == "out of time" else 60}
        data = _fleet({"directory": root}, warmup=warmup)
        async with serving(data, registry={"server.warmup": warm_up}) as running:
            await until(lambda: asked)
            if how != "out of time":
                assert await _ready(running.url) == 503
                async with aiohttp.ClientSession(trust_env=False) as http:
                    async with http.get(running.url + "/healthz") as answer:
                        assert answer.status == 200
                go.set()
            await until(lambda: not running.gateway.warming)
            assert await _ready(running.url) == 200
            go.set()

    try:
        with caplog.at_level(logging.INFO, logger="partcad_service_json_rpc.server"):
            asyncio.run(run())
    finally:
        go.set()
    assert asked == ["file://" + os.path.realpath(root)]
    said = caplog.text
    assert ("still being made ready: robot" in said) == (how == "out of time")
    assert ("warmed up robot" in said) == (how != "out of time")
    assert ("'robot' could not be made ready: there is no Python" in said) == (how == "failed")


def test_what_is_warmed_up_is_a_workspace_there_is(state_dir, make_workspace):
    data = _fleet({"directory": make_workspace("robot")}, warmup={"workspaces": ["robot", "arm"]})
    with pytest.raises(ConfigError, match="'warmup' names no workspace of the list: arm"):
        from_data(data, state_dir)


@pytest.mark.cad
def test_warming_up_loads_the_workspace_and_has_its_sandbox(server_process, state_dir, user, monkeypatch):
    """With the real thing: what is there when it says it is ready, and a client finds as it is."""
    # This interpreter, which has what a wrapper needs: nothing is installed.
    monkeypatch.setenv("PC_PYTHON_SANDBOX", "none")
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    root = os.path.join(state_dir, "srv")
    shutil.copytree(os.path.join(EXAMPLES, "produce_part_basic"), root)
    data = {
        "listen": [{"address": "127.0.0.1:0", "auth": ["token"]}],
        "diagnostics": {"listen": None},
        "auth": {"token": {"value": TOKEN}},
        **_fleet({"directory": root}, roles={"viewer": ["*"], "administrator": ["token:default"]}),
        "warmup": {"workspaces": ["robot"]},
    }
    server = server_process(data)
    url = server.url()

    async def ready():
        while await _ready(url) != 200:
            assert server.process.poll() is None, server.said()
            await asyncio.sleep(0.1)

    asyncio.run(asyncio.wait_for(ready(), 200))
    user.pc("remote", "add", "farm", url, "--workspace", "robot")
    user.pc("remote", "login", "farm", stdin=TOKEN + "\n")
    user.env["PC_REMOTE"] = "farm"
    assert "cube" in user.pc("list", "parts")
    said = server.said()
    assert "could not be made ready" not in said and "Traceback" not in said
    # What would be written there is brought here, where it can be.
    there = sorted(os.listdir(root))
    made = os.path.join(user.home, "made")
    os.mkdir(made)
    user.pc("design", "export", "-t", "step", "-O", made, "cube_01")
    user.pc("render", "-t", "step", "cylinder_01", cwd=user.root)
    for path in (os.path.join(made, "cube_01.step"), os.path.join(user.root, "cylinder_01.step")):
        with open(path, "rb") as f:
            assert f.read().startswith(b"ISO-10303-21;")
    # A run over a package as well, where it is said where to; without that it is refused, whoever asks.
    said = user.pc("design", "export", "-t", "brep", "-r", fails=True)
    assert "read-only here" in said and "say where with '-O'" in said
    several = os.path.join(user.home, "several")
    os.mkdir(several)
    said = user.pc("design", "export", "-t", "brep", "-r", "-O", several)
    assert {"cube_01.brep", "cylinder_01.brep"} <= set(os.listdir(several)), said
    # Or built, for the cache, and written nowhere.
    assert "none written" in user.pc("design", "export", "-t", "brep", "-r", "--build-only")
    assert sorted(os.listdir(root)) == there


# ---- two of them, and a balancer (specifications 67 and 69)


def test_a_client_keeps_its_server_and_loses_nothing_with_it(state_dir, user):
    root = os.path.join(state_dir, "srv")
    shutil.copytree(os.path.join(EXAMPLES, "produce_part_basic"), root)
    servers = {}
    try:
        for name in ("one", "two"):
            directory = os.path.join(state_dir, name)
            os.makedirs(directory)
            data = {
                "listen": [{"address": "127.0.0.1:0", "auth": ["token"]}],
                "diagnostics": {"listen": None},
                "auth": {"token": {"file": os.path.join(state_dir, "tokens")}},
                "audit": {"node": name},
                **_fleet({"directory": root}),
            }
            servers[name] = Process(directory, data)
        made = user.pc("server", "token", "add", "ed", "--file", os.path.join(state_dir, "tokens"))
        token = next(word for word in made.split() if word.startswith("pc_"))
        asyncio.run(_two_servers(user, token, servers))
    finally:
        for server in servers.values():
            server.process.kill()
            server.process.wait()


async def _two_servers(user, token, servers):
    def pc(*args, **how):
        return asyncio.to_thread(user.pc, *args, **how)

    async with Balancer({name: server.url() for name, server in servers.items()}).serving() as balancer:
        await pc("remote", "add", "farm", balancer.url, "--workspace", "robot")
        # A cookie is where a request is sent, and no login.
        async with aiohttp.ClientSession(trust_env=False) as http:
            headers = {"Cookie": COOKIE + "=two", "Upgrade": "websocket", "Connection": "Upgrade"}
            headers.update({"Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "MDEyMzQ1Njc4OWFiY2RlZg=="})
            async with http.get(balancer.url + "/v1/connect/robot", headers=headers) as answer:
                assert answer.status == 401
        balancer.sent.clear()
        await pc("remote", "login", "farm", stdin=token + "\n")
        user.env["PC_REMOTE"] = "farm"
        # Somebody this balancer has sent to the second, whichever is the first it would choose.
        path = os.path.join(user.state_dir, "remotes", "farm", "cookies.json")
        await pc("list", "parts")
        with open(path, encoding="utf-8") as f:
            kept = json.load(f)
        assert [one["name"] for one in kept["cookies"]] == [COOKIE] and os.stat(path).st_mode & 0o777 == 0o600
        kept["cookies"][0]["value"] = "two"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(kept, f)
        balancer.sent.clear()
        parts = await pc("list", "parts")
        assert "cube" in parts
        said = await pc("remote", "status")
        assert "machine:    two" in said and "read-only" in said
        assert {member for member, _ in balancer.sent} == {"two"}

        servers["two"].process.kill()
        servers["two"].process.wait()
        balancer.sent.clear()
        assert _lines(await pc("list", "parts")) == _lines(parts)
        assert balancer.sent[0] == ("one", "two")
        # And stays there, though the other is back.
        balancer.members["two"] = "http://127.0.0.1:1"
        await pc("list", "parts")
        assert balancer.sent[-1] == ("one", "one")


def _lines(said):
    """What a command answered, without when and how long."""
    return [line for line in said.splitlines() if "INFO:" not in line and "DONE" not in line]
