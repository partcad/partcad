#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A client of a server: the link `connect()` opens, and the forwarder `pc daemon start` does (`partcad_client.remote`).

Both ends in this process, with a gateway that is the real one and a worker that says what it was asked. What needs
the executables is in `test_remote_e2e.py`.
"""

import asyncio
import contextlib
import os
import socket
import threading

import pytest

from partcad_client import client as pc_client
from partcad_client import daemon
from partcad_client.client import RemoteError
from partcad_client.remote import connect, credentials, line, tunnel
from partcad_client.remote.config import parse
from partcad_client.remote.forwarder import Forwarder
from partcad_client.remote.status import report, whoami
from partcad_utils.framing import read_message, write_message

BLOB = bytes(range(256)) * 700


def _registry(asked):
    """What the worker does: records what reached it, and answers in its own paths."""

    def objects(session, params):
        asked.append(("list.objects", params))
        root = asked.root
        session.emitter.emit("log", {"level": "INFO", "message": "read %s/partcad.yaml" % root})
        return {"path": root + "/arm.py", "content": BLOB + root.encode()}

    return {"list.objects": objects, "add.object": lambda session, params: asked.append(("add.object", params))}


class Asked(list):
    root = ""


@pytest.fixture
def farm(serving, make_workspace, state_dir):
    """An async context manager: a server with the workspace `robot`, and what a client of it needs."""

    @contextlib.asynccontextmanager
    async def run(role="editor", **more):
        asked = Asked()
        asked.root = root = make_workspace("robot")
        data = {
            "workspaces": {"list": [{"name": "robot", "directory": root}, {"name": "other", "directory": root + "2"}]},
            "roles": {role: ["token:ana"]},
            **more,
        }
        os.mkdir(root + "2")
        async with serving(data, registry=_registry(asked)) as running:
            home = os.path.join(state_dir, "c")
            local = os.path.join(state_dir, "home", "ana", "robot")
            os.makedirs(home)
            os.makedirs(local)
            token = running.token("ana")
            remote = parse("farm", {"url": running.url, "workspace": "robot"})
            credentials.save(home, remote, credentials.Credential(token))
            yield running, remote, asked, home, local

    return run


def _in_a_thread(function, *args):
    # The server is on this loop, and a client blocks.
    return asyncio.wait_for(asyncio.get_running_loop().run_in_executor(None, function, *args), 120)


# ---- the link


def test_a_client_works_against_a_server_in_its_own_paths(farm):
    """Specification 26, of a whole exchange: a value, a log line, and an attachment nobody looked into."""

    async def run():
        async with farm() as (running, remote, asked, home, local):

            def ask():
                client = connect(remote, local, home)
                events = []
                try:
                    params = {"url": "file://" + local, "paths": [local + "/a", "/etc/passwd"], "kind": "parts"}
                    params["userConfig"] = {"offline": True, "git.auth": {"x": {"token": "s"}}, "pythonSandbox": "none"}
                    return client.call("list.objects", params, lambda *event: events.append(event)), events
                finally:
                    client.close()

            result, events = await _in_a_thread(ask)
            assert result == {"path": local + "/arm.py", "content": BLOB + asked.root.encode()}
            assert [p["message"] for m, p in events if m == "log"] == ["read %s/partcad.yaml" % local]
            [(_, params)] = asked
            assert params["url"] == "file://" + asked.root
            assert params["paths"] == [asked.root + "/a", "/etc/passwd"]
            # Whatever a server would do with them, they are not sent.
            assert params["userConfig"] == {"offline": True}
            assert [line["method"] for line in running.lines("call")] == ["list.objects"]

    asyncio.run(run())


def test_what_the_server_refuses_is_the_error_it_said(farm):
    async def run():
        async with farm(role="viewer") as (running, remote, asked, home, local):

            def ask():
                client = connect(remote, local, home)
                try:
                    with pytest.raises(pc_client.DaemonError) as refused:
                        client.call("add.object", {})
                    return refused.value
                finally:
                    client.close()

            assert "editor" in str(await _in_a_thread(ask)) and asked == []

    asyncio.run(run())


def test_a_server_that_does_not_answer_is_said_to_be_the_remote(farm, monkeypatch):
    """And not a daemon of this machine, whose log would be named. It is waited for first: it may have been upgraded."""
    monkeypatch.setattr(line, "BEYOND_SECONDS", 0.5)

    async def run():
        async with farm() as (running, remote, asked, home, local):

            def ask():
                client = connect(remote, local, home)
                try:
                    asyncio.run_coroutine_threadsafe(running.server.stop(), loop).result(60)
                    with pytest.raises(pc_client.DaemonError) as gone:
                        client.call("list.objects", {})
                    return str(gone.value)
                finally:
                    client.close()

            loop = asyncio.get_running_loop()
            said = await _in_a_thread(ask)
            assert "'farm' was stopped" in said and "no other took its place" in said and "cannot be reached" in said

    asyncio.run(run())


@pytest.mark.parametrize("failing", ["token", "workspace", "protocol", "port", "nobody"])
def test_a_server_that_cannot_be_used_says_why(farm, monkeypatch, failing):
    """Specification 30 for the protocol, and the other ways to be turned away: each names the remote and what to do."""
    expected = {
        "token": "pc remote login farm",
        "workspace": "no workspace 'nothing' for you",
        "protocol": "it speaks 1, and this PartCAD 2 to 3",
        "port": "cannot be reached",
        "nobody": "Nobody is logged in",
    }

    async def run():
        async with farm() as (running, remote, asked, home, local):
            if failing == "token":
                credentials.save(home, remote, credentials.Credential("pc_000000000000_wrong"))
            elif failing == "workspace":
                remote = remote._replace(workspace="nothing")
            elif failing == "protocol":
                for name, value in (("PROTOCOL", 3), ("PROTOCOL_MINIMUM", 2), ("PROTOCOL_MAXIMUM", 3)):
                    monkeypatch.setattr(tunnel, name, value)
            elif failing == "port":
                # Held, and not listening, for as long as it is meant to stay unanswered.
                silent = socket.socket()
                silent.bind(("127.0.0.1", 0))
                remote = parse("farm", {"url": "http://127.0.0.1:%d" % silent.getsockname()[1], "workspace": "robot"})
                credentials.save(home, remote, credentials.Credential("t"))
            elif failing == "nobody":
                credentials.forget(home, "farm")
            with pytest.raises(RemoteError) as refused:
                await _in_a_thread(connect, remote, local, home)
            assert expected[failing] in str(refused.value) and "farm" in str(refused.value)
            assert asked == []

    asyncio.run(run())


def test_what_a_server_says_of_itself_and_its_caller(farm):
    async def run():
        async with farm(role="viewer") as (running, remote, asked, home, local):
            assert (await _in_a_thread(whoami, remote, credentials.load(home, remote)))["id"] == "token:ana"
            with pytest.raises(RemoteError, match="does not take this credential, and it was not kept"):
                await _in_a_thread(whoami, remote, credentials.Credential("pc_000000000000_wrong"))
            lines, warnings = await _in_a_thread(report, remote, home)
            said = "\n".join(lines)
            assert "token:ana" in said and "robot (" in said and "viewer" in said and warnings == []
            _, warnings = await _in_a_thread(report, remote._replace(workspace="nothing"), home)
            assert warnings == ["the server has no workspace 'nothing' for you"]
            # Nobody's daemon was needed for any of it.
            assert asked == []

    asyncio.run(run())


def test_an_older_server_is_warned_of(farm, monkeypatch):
    from partcad_client.remote import status

    async def run():
        monkeypatch.setattr(status, "_version", lambda: "999.0.0")
        async with farm() as (running, remote, asked, home, local):
            _, warnings = await _in_a_thread(report, remote, home)
            assert len(warnings) == 1 and "older" in warnings[0]

    asyncio.run(run())


# ---- the forwarder


@contextlib.asynccontextmanager
async def _forwarding(remote, local, home, **options):
    forwarder = Forwarder(remote.name, local, home, **options)
    forwarder._remote = lambda: remote
    os.makedirs(daemon.workspace_dir(local, home), exist_ok=True)
    ready = asyncio.Event()
    serving = asyncio.ensure_future(forwarder.serve(ready.set))
    try:
        waiting = asyncio.ensure_future(ready.wait())
        await asyncio.wait({waiting, serving}, return_when=asyncio.FIRST_COMPLETED, timeout=60)
        waiting.cancel()
        if serving.done():
            serving.result()
        yield daemon.forwarder_endpoint(remote.name, local, home), serving
    finally:
        serving.cancel()
        await asyncio.gather(serving, return_exceptions=True)


def test_a_client_of_the_daemon_s_protocol_is_served_through_the_forwarder(farm):
    """Specification 27: what the editor extension does with the endpoint, and what stopping it tells the server."""

    async def run():
        async with farm() as (running, remote, asked, home, local):
            async with _forwarding(remote, local, home) as (endpoint, serving):
                assert endpoint.endswith("remote-farm.socket")
                assert os.stat(endpoint).st_mode & 0o777 == 0o600

                def ask():
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                        connection.settimeout(60)
                        connection.connect(endpoint)
                        stream = connection.makefile("rwb")
                        request = {"jsonrpc": "2.0", "id": 7, "method": "list.objects", "params": {"path": local}}
                        write_message(stream, request, accept_attachments=True)
                        said = []
                        while True:
                            said.append(read_message(stream))
                            if said[-1] is None or "id" in said[-1]:
                                return said

                log, answer = await _in_a_thread(ask)
                assert log["params"]["message"] == "read %s/partcad.yaml" % local
                assert answer["id"] == 7
                assert answer["result"] == {"path": local + "/arm.py", "content": BLOB + asked.root.encode()}
                assert asked == [("list.objects", {"path": asked.root})]
                assert daemon.live_forwarders(home) == [endpoint]
                before = [line for line in running.lines() if line["event"] == "call"]
                assert await _in_a_thread(daemon.stop_forwarder, endpoint)
                await asyncio.wait_for(asyncio.shield(serving), 60)
                assert not os.path.exists(endpoint) and daemon.live_forwarders(home) == []
                assert not await _in_a_thread(daemon.stop_forwarder, endpoint)
                assert [line for line in running.lines() if line["event"] == "call"] == before
                assert "daemon.stop" not in running.log.getvalue()

    asyncio.run(run())


def test_each_connection_to_a_forwarder_is_one_of_the_server_s(farm):
    async def run():
        async with farm() as (running, remote, asked, home, local):
            async with _forwarding(remote, local, home) as (endpoint, serving):

                def ask(hold):
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                        connection.settimeout(60)
                        connection.connect(endpoint)
                        stream = connection.makefile("rwb")
                        write_message(stream, {"jsonrpc": "2.0", "id": 1, "method": "add.object", "params": {}})
                        # The one served second is told first that it waits.
                        while "method" in (answer := read_message(stream)):
                            pass
                        assert "result" in answer
                        hold.wait(60)

                together = threading.Barrier(3)
                await asyncio.gather(
                    _in_a_thread(ask, together), _in_a_thread(ask, together), _in_a_thread(together.wait, 60)
                )
                # The one that was tried before the endpoint was said, and one for each.
                assert len(running.lines("connect")) == 3
                # A client that only looks whether anything listens opens none.
                opened = len(running.lines("connect"))
                for _ in range(3):
                    assert daemon.live_forwarders(home) == [endpoint]
                assert len(running.lines("connect")) == opened

    asyncio.run(run())


def test_a_server_that_went_away_is_said_to_the_forwarder_s_client(farm):
    async def run():
        async with farm() as (running, remote, asked, home, local):
            async with _forwarding(remote, local, home) as (endpoint, serving):
                await running.server.stop()

                def ask():
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                        connection.settimeout(60)
                        connection.connect(endpoint)
                        stream = connection.makefile("rwb")
                        write_message(stream, {"jsonrpc": "2.0", "id": 1, "method": "list.objects", "params": {}})
                        return read_message(stream), read_message(stream)

                answer, end = await _in_a_thread(ask)
                assert "farm" in answer["error"]["message"] and "cannot be reached" in answer["error"]["message"]
                assert end is None

    asyncio.run(run())


def test_a_forwarder_nobody_uses_ends_and_a_second_makes_way(farm):
    async def run():
        async with farm() as (running, remote, asked, home, local):
            async with _forwarding(remote, local, home) as (endpoint, serving):
                with pytest.raises(RemoteError, match="another forwarder"):
                    async with _forwarding(remote, local, home):
                        pass
                assert os.path.exists(endpoint)
                asyncio.get_running_loop()
            async with _forwarding(remote, local, home, idle_seconds=0.2) as (endpoint, serving):
                await asyncio.wait_for(asyncio.shield(serving), 60)
                assert not os.path.exists(endpoint)

    asyncio.run(run())


def test_a_forwarder_of_a_server_that_refuses_never_listens(farm):
    async def run():
        async with farm() as (running, remote, asked, home, local):
            credentials.save(home, remote, credentials.Credential("pc_000000000000_wrong"))
            with pytest.raises(RemoteError, match="pc remote login farm"):
                async with _forwarding(remote, local, home):
                    pass
            assert daemon.live_forwarders(home) == []

    asyncio.run(run())
