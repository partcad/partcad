#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`daemon.restart`: section 5.5 of `docs/design/server.md`, specifications 76 to 78.

The server's half first, in this process; then a client's, against two servers behind a stand-in for a load balancer;
and at the end `pc` and the executables. What a daemon of a user's own machine does is in `test_socket_server.py` and
`test_daemon_e2e.py`.
"""

import asyncio
import contextlib
import io
import json
import os
import plistlib
import re
import signal
import subprocess
import sys
import threading

import aiohttp
import pytest
import yaml
from balancer_harness import Balancer
from gateway_harness import SRC, Process, Running, User, a_daemon, until

from partcad_client import client as pc_client
from partcad_client import daemon
from partcad_client.remote import connect, cookies, credentials, line
from partcad_client.remote.config import parse
from partcad_client.remote.forwarder import Forwarder
from partcad_service_json_rpc.server import command
from partcad_service_json_rpc.server import server as server_module
from partcad_service_json_rpc.server.config import from_data
from partcad_service_json_rpc.server.service import templates
from partcad_utils import timeouts
from partcad_utils.framing import read_message, write_message
from partcad_utils.server_protocol import CLOSE_RESTARTING, FORBIDDEN, RESTARTING, RESTARTING_EVENT

TOKEN = "t" * 40
ROLES = {"administrator": ["token:admin"], "editor": ["token:ed"], "viewer": ["token:vi"]}


class Slow:
    """A method that says when it is asked, and ends when it is let; once it was, it answers at once."""

    def __init__(self, result="finished"):
        self.asked, self.finish, self.result = threading.Event(), threading.Event(), result
        self.times = 0

    def __call__(self, session, params):
        self.times += 1
        self.asked.set()
        assert self.finish.wait(60)
        return self.result

    async def running(self):
        assert await asyncio.to_thread(self.asked.wait, 30)


@pytest.fixture
def slow():
    made = Slow()
    yield made
    made.finish.set()


def _data(root, **more):
    listed = [{"name": "robot", "directory": root}]
    return {"workspaces": {"list": listed}, "roles": ROLES, "audit": {"node": "i-0123"}, **more}


# ---- the server (specifications 76 and 77)


def test_a_restart_is_the_server_s_administrator_s_to_ask_for(serving, connected, make_workspace):
    async def run():
        data = _data(make_workspace("robot"))
        # An administrator of a workspace is not one of the server.
        data["workspaces"]["list"][0]["access"] = {"administrator": ["token:ed", "token:admin"], "viewer": ["token:vi"]}
        async with serving(data) as running, aiohttp.ClientSession(trust_env=False) as http:

            async def posted(token):
                call = {"jsonrpc": "2.0", "id": 1, "method": "daemon.restart"}
                headers = {"Authorization": "Bearer " + token}
                async with http.post(running.url + "/v1/rpc/robot", json=call, headers=headers) as answer:
                    return answer.status, await answer.json()

            for name in ("ed", "vi"):
                token = running.token(name)
                for workspace in ("robot", None):
                    async with connected(running, token, workspace) as client:
                        refused = (await client.call("daemon.restart"))["error"]
                        assert refused["code"] == FORBIDDEN and "on this server" in refused["message"]
                status, said = await posted(token)
                assert (status, said["error"]["code"]) == (403, FORBIDDEN)
            assert not running.gateway.restart_asked.is_set()
            assert [line["method"] for line in running.lines("deny")] == ["daemon.restart"] * 6

            admin = running.token("admin")
            async with connected(running, admin) as client:
                # Whichever workspace there is or is none, and what is about the process stays refused.
                answered = (await client.call("daemon.restart"))["result"]
                assert answered == {"restarting": True, "node": "i-0123", "seconds": 5}
                await until(running.gateway.restart_asked.is_set)
            async with connected(running, admin, "robot") as client:
                for method in ("daemon.stop", "daemon.settings"):
                    assert "where it runs" in (await client.call(method, {}))["error"]["message"]
            [called] = [line for line in running.lines("call") if line["method"] == "daemon.restart"]
            assert called["principal"] == "token:admin" and called["outcome"] == "ok"
            running.gateway.restart_asked.clear()
            assert (await posted(admin))[1]["result"]["restarting"] is True
            await until(running.gateway.restart_asked.is_set)

    asyncio.run(run())


def test_everybody_is_told_and_what_there_is_time_for_is_finished(serving, connected, make_workspace, slow):
    async def run():
        root, arm = make_workspace("robot"), make_workspace("arm")
        data = _data(root, shutdown={"grace": 60})
        data["workspaces"]["list"].append({"name": "arm", "directory": arm})
        registry = {"list.all": slow, "info": lambda session, params: "served"}
        async with serving(data, registry) as running, aiohttp.ClientSession(trust_env=False) as http:
            admin, viewer = running.token("admin"), running.token("vi")
            async with (
                connected(running, admin) as asking,
                connected(running, viewer, "robot") as busy,
                connected(running, viewer, "arm") as idle,
            ):
                request = await busy.ask("list.all")
                await slow.running()
                # Behind it, in the same workspace, asked by somebody else.
                async with connected(running, admin, "robot") as behind:
                    waiting = await behind.ask("info")
                    await until(lambda: running.gateway.daemon.dispatch.counts()["waiting"] == 1)
                    assert (await asking.call("daemon.restart"))["result"]["node"] == "i-0123"
                    await until(running.gateway.restart_asked.is_set)
                    ending = asyncio.ensure_future(running.server.stop())

                    told = {"node": "i-0123", "seconds": 60, "retry": True}
                    # Whoever asked nothing is told as well, and let go at once.
                    for client in (asking, idle):
                        event = await client.message()
                        assert (event["method"], event["params"]) == (RESTARTING_EVENT, told)
                        assert await client.message() is None
                        assert client.ws.close_code == CLOSE_RESTARTING
                    # What waited for its turn is not made to wait for the end of what has it.
                    answer = await behind.answer(waiting)
                    assert answer["error"]["code"] == RESTARTING
                    # And that it waited, which it no longer does.
                    waited = [event["params"]["kind"] for event in behind.events if event["method"] == "log"]
                    assert waited == [timeouts.START, timeouts.END]
                    assert [event["method"] for event in behind.events if event["method"] != "log"] == [
                        RESTARTING_EVENT
                    ]
                    assert await behind.message() is None and behind.ws.close_code == CLOSE_RESTARTING
                assert (await http.get(running.url + "/readyz")).status == 503
                assert (await http.get(running.url + "/healthz")).status == 200
                with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
                    async with connected(running, viewer, "arm"):
                        pass
                assert refused.value.status == 503
                # What arrives, by either way there is.
                assert (await busy.call("info"))["error"]["code"] == RESTARTING
                call = {"jsonrpc": "2.0", "id": 5, "method": "info"}
                headers = {"Authorization": "Bearer " + viewer}
                async with http.post(running.url + "/v1/rpc/arm", json=call, headers=headers) as said:
                    assert said.status == 503 and (await said.json())["error"]["code"] == RESTARTING
                assert not ending.done()
                slow.finish.set()
                assert (await busy.answer(request))["result"] == "finished"
                assert await busy.message() is None and busy.ws.close_code == CLOSE_RESTARTING
                await asyncio.wait_for(ending, 30)
                assert running.server.idle
            [lost] = [line for line in running.lines("call") if line["method"] == "info"]
            assert (lost["outcome"], lost["code"]) == ("error", RESTARTING)

    asyncio.run(run())


def test_what_there_is_no_time_for_is_answered_so_once(serving, connected, make_workspace, slow, monkeypatch):
    monkeypatch.setattr(server_module, "STOP_SECONDS", 10)

    async def run():
        data = _data(make_workspace("robot"), shutdown={"grace": 1})
        async with serving(data, {"list.all": slow}) as running, aiohttp.ClientSession(trust_env=False) as http:
            viewer = running.token("vi")
            async with connected(running, viewer, "robot") as client:
                request = await client.ask("list.all")
                await slow.running()
                call = {"jsonrpc": "2.0", "id": 5, "method": "list.all"}
                headers = {"Authorization": "Bearer " + viewer}
                posted = asyncio.ensure_future(http.post(running.url + "/v1/rpc/robot", json=call, headers=headers))
                await until(lambda: running.gateway.daemon.dispatch.counts()["waiting"] == 1)
                [tunnel] = running.gateway.tunnels
                close, ended = tunnel.close, asyncio.Event()

                async def late(code=0, message=""):
                    """A client that is slow to be sent the last of it: open for as long as what ran takes to end."""
                    await until(lambda: not running.gateway.daemon.dispatch.counts()["running"])
                    ended.set()
                    await asyncio.sleep(0.1)
                    await close(code, message)

                monkeypatch.setattr(tunnel, "close", late)
                ending = asyncio.ensure_future(running.server.stop())
                async with await posted as said:
                    assert said.status == 503 and (await said.json())["error"]["code"] == RESTARTING
                assert not ending.done()
                answer = await client.answer(request)
                assert answer["error"]["code"] == RESTARTING
                # It ends after all, and there is nobody to be told.
                slow.finish.set()
                assert await client.message() is None and ended.is_set() and client.ws.close_code == CLOSE_RESTARTING
                await asyncio.wait_for(ending, 60)
            calls = [line for line in running.lines("call") if line["id"] == request]
            assert [(line["outcome"], line["code"]) for line in calls] == [("error", RESTARTING)]

    asyncio.run(run())


def test_a_call_over_http_is_answered_too_when_its_time_is_up(serving, make_workspace, slow, monkeypatch):
    monkeypatch.setattr(server_module, "STOP_SECONDS", 0.5)

    async def run():
        data = _data(make_workspace("robot"), shutdown={"grace": 0.5})
        async with serving(data, {"list.all": slow}) as running, aiohttp.ClientSession(trust_env=False) as http:
            call = {"jsonrpc": "2.0", "id": 5, "method": "list.all"}
            headers = {"Authorization": "Bearer " + running.token("vi")}
            posted = asyncio.ensure_future(http.post(running.url + "/v1/rpc/robot", json=call, headers=headers))
            await slow.running()
            ending = asyncio.ensure_future(running.server.stop())
            async with await posted as said:
                assert said.status == 503 and (await said.json())["error"]["code"] == RESTARTING
            slow.finish.set()
            await asyncio.wait_for(ending, 60)

    asyncio.run(run())


def test_what_waits_to_move_the_files_is_not_left_waiting(serving, connected, state_dir, slow):
    """A sync has a request of a workspace's turn to wait for, which nobody gets any more."""
    from test_workspaces import Upstream

    upstream = Upstream(state_dir)
    upstream.push(partcad_yaml="name: //robot\n")

    async def run():
        data = _data("", shutdown={"grace": 60})
        data["workspaces"]["list"] = [{"name": "robot", "git": {"url": upstream.url, "ref": "main"}}]
        async with serving(data, {"list.all": slow}) as running:
            async with connected(running, running.token("ed"), "robot") as client:
                request = await client.ask("list.all")
                await slow.running()
                upstream.push(arm_py="2\n")
                syncing = await client.ask("server.workspace.sync", {"name": "robot"})
                await until(lambda: running.gateway.daemon.dispatch.counts()["waiting"] == 1)
                ending = asyncio.ensure_future(running.server.stop())
                assert (await client.answer(syncing))["error"]["code"] == RESTARTING
                slow.finish.set()
                assert (await client.answer(request))["result"] == "finished"
                await asyncio.wait_for(ending, 30)

    asyncio.run(run())


# ---- whatever keeps it running starts it again


def test_whatever_keeps_a_server_running_starts_it_again():
    """Each by the rule it has for the status a restart ends with; one that would take it for done would leave it down."""
    status = command.RESTART_EXIT_STATUS
    assert status not in (0, command.CONFIG_EXIT_STATUS)
    server = os.path.join(os.path.dirname(SRC), "server")
    units = [os.path.join(server, "service", "systemd", kind, "partcad-server.service") for kind in ("user", "system")]
    for path in units:
        with open(path, encoding="utf-8") as f:
            said = dict(line.split("=", 1) for line in f.read().splitlines() if line.startswith("Restart"))
        assert said["Restart"] == "on-failure" and said["RestartForceExitStatus"] == str(status)
        assert str(status) not in said["RestartPreventExitStatus"].split()
    for where in ("LaunchAgents", "LaunchDaemons"):
        with open(os.path.join(server, "service", "launchd", where, "org.partcad.server.plist"), "rb") as f:
            # Started again unless it ended well.
            assert plistlib.load(f)["KeepAlive"] == {"SuccessfulExit": False}
    with open(os.path.join(server, "compose", "compose.yaml"), encoding="utf-8") as f:
        [service] = [
            one for name, one in yaml.safe_load(f)["services"].items() if "partcad" in name or name == "server"
        ]
    assert service["restart"] in ("always", "unless-stopped")
    with open(os.path.join(server, "terraform", "modules", "vm-boot", "boot.sh.tftpl"), encoding="utf-8") as f:
        unit = re.search(
            r"\[Service\]\n((?:(?!\[Install\]).*\n)*?.*--name partcad-server(?:.*\n)*?)\[Install\]", f.read()
        )
    assert "\nRestart=always\n" in unit.group(1) and "RestartPreventExitStatus" not in unit.group(1)
    # A pod and a task are started again whatever they end with, unless somebody says otherwise.
    with open(os.path.join(server, "helm", "partcad-server", "templates", "statefulset.yaml"), encoding="utf-8") as f:
        assert "restartPolicy" not in f.read()
    with open(os.path.join(server, "terraform", "modules", "aws-ecs", "main.tf"), encoding="utf-8") as f:
        assert 'resource "aws_ecs_service"' in f.read()


def test_a_server_ends_within_what_everybody_gives_it():
    """Its grace and `STOP_SECONDS`, which is all it takes: whoever keeps it running, and a client that waits, give more."""
    takes = server_module.STOP_SECONDS
    # The interpreter's own end, and whatever is between it and whoever is counting.
    more = 10
    assert templates.STOP_MARGIN >= takes + more
    server = os.path.join(os.path.dirname(SRC), "server")

    def read(*path):
        with open(os.path.join(server, *path), encoding="utf-8") as f:
            return f.read()

    modules = ("terraform", "modules")
    boot = read(*modules, "vm-boot", "boot.sh.tftpl")
    [docker] = re.findall(r"stop_seconds +=\s*local\.grace \+ (\d+)", read(*modules, "vm-boot", "main.tf"))
    [unit] = re.findall(r"^TimeoutStopSec=\$\{stop_seconds \+ (\d+)\}$", boot, re.MULTILINE)
    assert int(docker) >= takes + more and int(unit) >= more
    [pod] = re.findall(
        r"terminationGracePeriodSeconds: .*shutdownGrace\) (\d+)",
        read("helm", "partcad-server", "templates", "statefulset.yaml"),
    )
    assert int(pod) >= takes + more
    task = read(*modules, "aws-ecs", "main.tf")
    [stop], [grace] = re.findall(r"stopTimeout = (\d+)", task), re.findall(
        r"condition +=\s*local\.grace <= (\d+)", task
    )
    assert int(stop) - int(grace) >= takes + more
    [left] = re.findall(r"heartbeat_timeout +=\s*var\.drain_seconds \+ (\d+)", read(*modules, "aws-fleet", "main.tf"))
    assert int(left) >= int(docker) + int(unit)
    [notice] = re.findall(
        r"min\(var\.drain_seconds, local\.notice \* 60 - (\d+)\)", read(*modules, "azure-fleet", "main.tf")
    )
    assert int(notice) >= int(docker) + int(unit)
    compose = yaml.safe_load(read("compose", "compose.yaml"))["services"]
    [given] = [one["stop_grace_period"] for one in compose.values() if "stop_grace_period" in one]
    configured = from_data(yaml.safe_load(read("compose", "server.yaml")), "/x").grace
    assert int(given.rstrip("s")) >= configured + takes + more
    # Then it is started again, ten seconds later at the most ('RestartSec', 'ThrottleInterval', a pod's first
    # restart), and takes a while to listen.
    waits = [
        int(n) for n in re.findall(r"^RestartSec=(\d+)$", boot + templates.systemd_system(templates.Service()), re.M)
    ]
    waits += [plistlib.loads(templates.launchd(templates.Service()).encode("utf-8"))["ThrottleInterval"], 10]
    assert max(waits) == 10 and line.BEYOND_SECONDS >= takes + max(waits) + 30


def test_one_that_reads_nothing_keeps_no_server(serving, connected, make_workspace, slow, monkeypatch):
    """Each thing a server lets go of has a time of its own, and all of them together have one."""
    monkeypatch.setattr(server_module, "STOP_SECONDS", 1.0)

    async def run():
        data = _data(make_workspace("robot"), shutdown={"grace": 0.2})
        async with serving(data, {"list.all": slow}) as running:
            async with connected(running, running.token("vi"), "robot") as client:
                await client.ask("list.all")
                await slow.running()

                async def never(code=0, message=""):
                    await asyncio.sleep(60)

                [tunnel] = running.gateway.tunnels
                monkeypatch.setattr(tunnel, "close", never)
                began = asyncio.get_running_loop().time()
                await asyncio.wait_for(running.server.stop(), 30)
                assert asyncio.get_running_loop().time() - began < 15
                # Which the process is told, for it to go without them.
                assert not running.server.idle

    asyncio.run(run())


# ---- a client (specification 78)


class Servers:
    """Two servers of one list and one token file, in this process, behind a balancer, and somebody who uses them."""

    def __init__(self, state_dir):
        self.state_dir = state_dir
        self.running = {}
        self.balancer = None
        self.home = os.path.join(state_dir, "c")
        self.local = os.path.join(state_dir, "home", "robot")
        os.makedirs(self.home)
        os.makedirs(self.local)

    async def start(self, name, registry, **more):
        from partcad_service_json_rpc.server.app import Gateway
        from partcad_service_json_rpc.server.audit import AuditLog
        from partcad_service_json_rpc.server.config import from_data
        from partcad_service_json_rpc.server.server import Server

        directory = os.path.join(self.state_dir, name)
        root = os.path.join(directory, "robot")
        os.makedirs(root, exist_ok=True)
        with open(os.path.join(root, "partcad.yaml"), "w", encoding="utf-8") as f:
            f.write("name: //robot\n")
        data = {
            **_data(root),
            "listen": [{"address": "127.0.0.1:0", "auth": ["token"]}],
            "diagnostics": {"listen": None},
            "auth": {"token": {"value": TOKEN}},
            "roles": {"editor": ["*"], "administrator": ["token:default"]},
            "shutdown": {"grace": 0.5},
            "audit": {"node": name},
            **more,
        }
        config = from_data(data, directory)
        os.makedirs(config.server_dir, mode=0o700, exist_ok=True)
        log = io.StringIO()
        gateway = Gateway(config, a_daemon(config, registry), log=AuditLog(stream=log))
        server = Server(gateway)
        await server.start()
        self.running[name] = made = Running(server, log)
        if self.balancer is not None:
            self.balancer.members[name] = made.url
        return made

    async def restart(self, name):
        """What the process does once it is asked: this one ends."""
        await self.running[name].server.stop()

    def remote(self):
        remote = parse("farm", {"url": self.balancer.url, "workspace": "robot"})
        credentials.save(self.home, remote, credentials.Credential(TOKEN))
        return remote

    async def asked(self, *calls):
        """What a client is answered for ``calls`` one after another, and what it was told meanwhile."""

        def ask():
            client = connect(self.remote(), self.local, self.home)
            told, answers = [], []
            try:
                for method, params in calls:
                    try:
                        answers.append(client.call(method, params, lambda *event: told.append(event)))
                    except pc_client.DaemonError as e:
                        answers.append(e)
                return answers, told
            finally:
                client.close()

        return await asyncio.wait_for(asyncio.to_thread(ask), 120)


@pytest.fixture
def servers(state_dir, monkeypatch):
    monkeypatch.setattr(server_module, "STOP_SECONDS", 0.5)
    monkeypatch.setattr(line, "AGAIN_SECONDS", 0.05)

    @contextlib.asynccontextmanager
    async def run(**registries):
        made = Servers(state_dir)
        for name, registry in registries.items():
            await made.start(name, registry)
        try:
            async with Balancer({name: one.url for name, one in made.running.items()}).serving() as made.balancer:
                yield made
        finally:
            for one in made.running.values():
                await one.server.stop()

    return run


def _lines(told):
    return [params["message"] for event, params in told if event == "log" and params.get("kind") == "log"]


def test_a_request_is_asked_of_another_server(servers, slow):
    async def run():
        async with servers(one={"list.all": slow}, two={"list.all": lambda session, params: "by two"}) as farm:
            asking = asyncio.ensure_future(farm.asked(("list.all", {})))
            await slow.running()

            def kept():
                with open(cookies.path_of(farm.home, "farm"), encoding="utf-8") as f:
                    return json.load(f)

            assert kept()["cookies"][0]["value"] == "one"
            await farm.restart("one")
            answers, told = await asking
            assert answers == ["by two"]
            [said] = _lines(told)
            assert "'farm'" in said and "(one)" in said
            # None of it is what a client is to make sense of.
            assert RESTARTING_EVENT not in [event for event, _ in told]
            # Led there by no cookie of the first's, and by one of its own from then on.
            assert farm.balancer.sent[-1] == ("two", None)
            assert kept()["cookies"][0]["value"] == "two"
            assert slow.times == 1

    asyncio.run(run())


def test_what_is_finished_in_time_is_not_asked_twice(servers, slow):
    async def run():
        there = []
        async with servers(one={"list.all": slow}, two={"list.all": there.append}) as farm:
            farm.running["one"].gateway.config.grace = 60
            asking = asyncio.ensure_future(farm.asked(("list.all", {})))
            await slow.running()
            ending = asyncio.ensure_future(farm.restart("one"))
            await until(lambda: farm.running["one"].gateway.draining)
            slow.finish.set()
            answers, told = await asking
            await ending
            assert answers == ["finished"] and _lines(told) == [] and there == []

    asyncio.run(run())


def test_a_request_that_writes_is_not_repeated(servers, slow):
    async def run():
        there = []
        two = {"add.object": lambda session, params: there.append(params), "list.all": lambda session, params: "by two"}
        async with servers(one={"add.object": slow}, two=two) as farm:
            asking = asyncio.ensure_future(farm.asked(("add.object", {"name": "arm"}), ("list.all", {})))
            await slow.running()
            await farm.restart("one")
            (refused, listed), _ = await asking
            assert refused.code == RESTARTING and there == []
            assert "'add.object'" in str(refused) and "(one)" in str(refused) and "run it again" in str(refused)
            # The connection is as good as it was.
            assert listed == "by two"

    asyncio.run(run())


def test_nothing_is_asked_a_third_time(servers, slow):
    second, third = Slow(), []

    async def run():
        async with servers(
            one={"list.all": slow}, two={"list.all": second}, three={"list.all": lambda s, p: third.append(p)}
        ) as farm:
            asking = asyncio.ensure_future(farm.asked(("list.all", {})))
            await slow.running()
            await farm.restart("one")
            await second.running()
            await farm.restart("two")
            [refused], told = await asking
            assert refused.code == RESTARTING and "so was the one asked after it (two)" in str(refused)
            assert third == []

    try:
        asyncio.run(run())
    finally:
        second.finish.set()


def test_the_next_server_is_told_what_the_first_was(servers, slow):
    """Its log, and the package the client loaded -- which it may know by another name."""

    def one(name, listing):
        said = []

        def create(session, params):
            said.append(params["url"])
            return {"context": name}

        def listed(session, params):
            assert params["context"] == name, params
            return listing(session, params)

        return said, {"context.create": create, "list.all": listed}

    async def run():
        first, registry = one("first", slow)
        second, other = one("second", lambda session, params: "by two")
        async with servers(one=registry, two=other) as farm:

            def ask():
                client = connect(farm.remote(), farm.local, farm.home)
                try:
                    client.tell_level(10)
                    context = client.call("context.create", {"url": "file://" + farm.local})["context"]
                    return context, client.call("list.all", {"context": context})
                finally:
                    client.close()

            asking = asyncio.ensure_future(asyncio.to_thread(ask))
            await slow.running()
            await farm.restart("one")
            assert await asyncio.wait_for(asking, 60) == ("first", "by two")
            # Each in its own paths.
            for name, said in (("one", first), ("two", second)):
                assert said == ["file://" + os.path.join(farm.state_dir, name, "robot")]
            methods = [entry["method"] for entry in farm.running["two"].lines("call")]
            assert methods[:3] == ["log.mode", "context.create", "list.all"]

    asyncio.run(run())


def test_one_server_alone_is_waited_for(servers, slow):
    async def run():
        async with servers(one={"list.all": slow}) as farm:
            asking = asyncio.ensure_future(farm.asked(("list.all", {})))
            await slow.running()
            await farm.restart("one")
            await asyncio.sleep(0.3)
            assert not asking.done()
            await farm.start("one", {"list.all": lambda session, params: "again"})
            answers, told = await asking
            assert answers == ["again"] and len(_lines(told)) == 1
            # The wait is announced, as every long one is, so that no client gives up on it.
            kinds = [params["kind"] for event, params in told if event == "log"]
            assert kinds == ["log", "timeout_start", "timeout_end"]

    asyncio.run(run())


def test_whoever_comes_while_a_server_ends_is_taken_elsewhere(servers, slow):
    """By a balancer that has not noticed, whose cookie leads back to the one that takes nobody."""

    async def run():
        def by(name):
            return lambda session, params: "by " + name

        async with servers(
            one={"list.all": slow, "info": by("one")}, two={"list.all": by("two"), "info": by("two")}
        ) as farm:
            farm.running["one"].gateway.config.grace = 60
            farm.balancer.notices = False
            asking = asyncio.ensure_future(farm.asked(("list.all", {})))
            await slow.running()
            ending = asyncio.ensure_future(farm.restart("one"))
            await until(lambda: farm.running["one"].gateway.draining)
            farm.balancer.sent.clear()
            assert (await farm.asked(("info", {})))[0] == ["by two"]
            # Kept there from then on.
            farm.balancer.sent.clear()
            assert (await farm.asked(("info", {})))[0] == ["by two"]
            assert farm.balancer.sent == [("two", "two")]
            slow.finish.set()
            assert (await asking)[0] == ["finished"]
            await ending

    asyncio.run(run())


def test_a_server_that_does_not_come_back_is_an_error(servers, slow, monkeypatch):
    monkeypatch.setattr(line, "BEYOND_SECONDS", 0.2)

    async def run():
        async with servers(one={"list.all": slow}) as farm:
            asking = asyncio.ensure_future(farm.asked(("list.all", {})))
            await slow.running()
            await farm.restart("one")
            [refused], _ = await asking
            assert "was stopped (one), and no other took its place" in str(refused)

    asyncio.run(run())


def test_whoever_gives_up_waits_for_no_server(servers, slow):
    async def run():
        async with servers(one={"list.all": slow}) as farm:
            told = threading.Event()

            def ask():
                client = connect(farm.remote(), farm.local, farm.home)
                try:
                    write_message(client._write, {"jsonrpc": "2.0", "id": 1, "method": "list.all"})
                    while (message := read_message(client._read)).get("id") != 1:
                        if "timeout_start" in json.dumps(message):
                            client._cancel(1)
                            told.set()
                    return message
                finally:
                    client.close()

            asking = asyncio.ensure_future(asyncio.to_thread(ask))
            await slow.running()
            await farm.restart("one")
            answer = await asyncio.wait_for(asking, 60)
            assert answer["error"]["code"] == -32800 and told.is_set()

    asyncio.run(run())


# `pc`, in a process of its own; and what it was told is said, for the test to know what it waits for.
ASKING = """
from partcad_client.remote import connect
from partcad_client.remote.config import parse

home, local, url = sys.argv[1:]
connect(parse("farm", {"url": url, "workspace": "robot"}), local, home).call(
    "list.all", {}, lambda method, params: print(params.get("kind"), flush=True)
)
"""


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
@pytest.mark.parametrize("stopped", [False, True], ids=["an answer", "another server"])
@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM"])
def test_a_signal_nothing_was_interrupted_by_ends_the_wait_for(servers, name, stopped):
    """Whatever the link waits for, and as long as that takes; `test_lost_signals.py` has the other ways a client waits."""
    from signal_harness import child

    from partcad_utils import interruption

    asked, told, finish = threading.Event(), threading.Event(), threading.Event()

    def waits(session, params):
        interruption.current().register(told.set)
        asked.set()
        assert finish.wait(60)

    async def run():
        async with servers(one={"list.all": waits}) as farm:
            remote = farm.remote()
            with child(ASKING, farm.home, farm.local, remote.url) as pc:
                assert await asyncio.to_thread(asked.wait, 30)
                if stopped:
                    await farm.restart("one")
                    line = b""
                    while line != b"timeout_start\n":
                        line = await asyncio.wait_for(asyncio.to_thread(pc.process.stdout.readline), 30)
                        assert line, "it ended"
                    told.clear()
                await asyncio.to_thread(pc.signal, name)
                code, _, err = await asyncio.to_thread(pc.ended)
                assert code == -getattr(signal, name), err
                # Nobody is there to be told where it waits for another.
                assert stopped or await asyncio.to_thread(told.wait, 30)

    try:
        asyncio.run(run())
    finally:
        finish.set()


def test_an_editor_sees_a_request_that_took_longer(servers, slow):
    """Through the forwarder: two requests at once, one that the first server finishes and one it is too late for."""

    async def run():
        two = {"info": lambda session, params: "by two"}
        async with servers(one={"list.all": slow}, two=two) as farm:
            farm.running["one"].gateway.config.grace = 60
            forwarder = Forwarder("farm", farm.local, farm.home)
            remote = farm.remote()
            forwarder._remote = lambda: remote
            os.makedirs(daemon.workspace_dir(farm.local, farm.home), exist_ok=True)
            ready = asyncio.Event()
            serving = asyncio.ensure_future(forwarder.serve(ready.set))
            await asyncio.wait_for(ready.wait(), 60)
            reader, writer = await asyncio.open_unix_connection(
                daemon.forwarder_endpoint("farm", farm.local, farm.home)
            )

            def say(request_id, method):
                out = io.BytesIO()
                write_message(out, {"jsonrpc": "2.0", "id": request_id, "method": method, "params": {}})
                writer.write(out.getvalue())

            async def answers():
                while True:
                    head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 60)
                    length = int(re.search(rb"Content-Length: *(\d+)", head).group(1))
                    message = json.loads(await reader.readexactly(length))
                    if "id" in message:
                        return message["id"], message["result"]

            say(1, "list.all")
            await slow.running()
            ending = asyncio.ensure_future(farm.restart("one"))
            await until(lambda: farm.running["one"].gateway.draining)
            say(2, "info")
            # Not made to wait for what the first still finishes.
            assert await answers() == (2, "by two")
            slow.finish.set()
            assert await answers() == (1, "finished")
            await ending
            say(3, "info")
            assert await answers() == (3, "by two")
            writer.close()
            serving.cancel()
            await asyncio.gather(serving, return_exceptions=True)

    asyncio.run(run())


def test_two_messages_are_each_written_whole():
    """Two servers can be saying something at once, one of them a file in pieces."""
    written = []
    one = line.Line("farm", "/x", None, written.append, None, lambda why: None)
    a, b = "a", "b"
    one._pass(a, b"A1")
    one._pass(b, b"B1")
    one._pass(b, b"B2")
    one._over(b)
    one._say({"x": 1})
    one._pass(b, b"B3")
    one._pass(a, b"A2")
    assert written == [b"A1", b"A2"]
    one._over(a)
    assert written[2:4] == [b"B1", b"B2"] and b'{"x"' in written[4].replace(b" ", b"") + written[4]
    assert written[5:] == [b"B3"]
    one._pass(a, b"A3")
    one._over(b)
    assert written[5:] == [b"B3", b"A3"]


# ---- the programs


@pytest.mark.parametrize("how", ["daemon.restart", "SIGTERM"])
def test_a_server_ends_and_another_answers(state_dir, slow_archive, how):
    """Specifications 78 and 89, as it is: two servers, a balancer, and a command running on the one that ends."""
    root = os.path.join(state_dir, "srv")
    os.makedirs(root)
    with open(os.path.join(root, "partcad.yaml"), "w", encoding="utf-8") as f:
        f.write("dependencies:\n  slow:\n    type: tar\n    url: %s\n" % slow_archive.url)
    user = User(state_dir)
    tokens = os.path.join(state_dir, "tokens")
    made = {name: user.pc("server", "token", "add", name, "--file", tokens).split()[0] for name in ("ad", "vi")}
    processes = {}

    def start(name):
        directory = os.path.join(state_dir, name)
        os.makedirs(directory, exist_ok=True)
        entry = {"name": "robot", "directory": root, "readOnly": True}
        processes[name] = Process(
            directory,
            {
                "listen": [{"address": "127.0.0.1:0", "auth": ["token"]}],
                "diagnostics": {"listen": None},
                "auth": {"token": {"file": tokens}},
                "roles": {"administrator": ["token:ad"], "viewer": ["token:vi"]},
                "workspaces": {"fixed": True, "list": [entry]},
                "audit": {"node": name},
                "shutdown": {"grace": 1},
            },
        )
        return processes[name].url()

    async def run():
        def pc(token, *args, **how):
            user_env = dict(user.env, PC_REMOTE="farm", PC_REMOTE_TOKEN=made[token])
            result = subprocess.run(
                [sys.executable, "-m", "partcad_cli.click.command", "--no-ansi", *args],
                cwd=user.root,
                env=user_env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=240,
            )
            return result.returncode, result.stdout

        async with Balancer({name: start(name) for name in ("one", "two")}).serving() as balancer:
            user.pc("remote", "add", "farm", balancer.url, "--workspace", "robot")
            asking = asyncio.ensure_future(asyncio.to_thread(pc, "vi", "list", "packages", "-r"))
            assert await asyncio.to_thread(slow_archive.asked.wait, 60)
            if how == "SIGTERM":
                # A machine that leaves its fleet, and every upgrade: it is not to be started again.
                processes["one"].process.terminate()
                assert await asyncio.to_thread(processes["one"].process.wait, 60) == 0
            else:
                status, said = await asyncio.to_thread(pc, "vi", "daemon", "restart")
                assert status != 0 and "administrator" in said
                status, said = await asyncio.to_thread(pc, "ad", "daemon", "restart")
                assert status == 0 and "(one)" in said and "1 s to finish" in said
                assert await asyncio.to_thread(processes["one"].process.wait, 60) == command.RESTART_EXIT_STATUS
                assert "status 75" in processes["one"].said()
            slow_archive.finish.set()
            status, said = await asking
            assert status == 0, said
            assert said.count("is stopping (one)") == 1 and "Traceback" not in said
            assert balancer.sent[-1][0] == "two"
            # And what keeps it running has started it again.
            balancer.members["one"] = start("one")
            status, said = await asyncio.to_thread(pc, "vi", "remote", "status")
            assert status == 0 and "machine:    two" in said

    try:
        asyncio.run(run())
    finally:
        for process in processes.values():
            process.process.kill()
            process.process.wait()
