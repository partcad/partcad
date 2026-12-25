#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The gateway as a client meets it: endpoints, tunnels, workers, roles, the audit log, and how it stops.

Each test runs a server on a loopback port with stand-ins for its workers (see `conftest.py`).
The specifications named here are those of section 19 of `docs/design/server.md`.
"""

import asyncio
import json
import os
import threading
import time

import aiohttp
import pytest
from gateway_harness import RawWorker, Workers

from partcad_server import relay
from partcad_server.app import FAILURES, Gateway
from partcad_server.config import from_data
from partcad_server.workers import WorkerPool
from partcad_utils.framing import encode_message
from partcad_utils.server_protocol import (
    CLOSE_CREDENTIAL_EXPIRED,
    FORBIDDEN,
    PROTOCOL_HEADER,
    SERVER_VERSION_HEADER,
    WORKSPACE_ROOT_HEADER,
)

ROLES = {"administrator": ["token:admin"], "editor": ["token:editor"], "viewer": ["token:viewer"]}


def _config(*roots, **more):
    listed = [{"name": os.path.basename(root), "directory": root} for root in roots]
    return {"workspaces": {"list": listed}, "roles": ROLES, **more}


def _http():
    return aiohttp.ClientSession(trust_env=False)


def _bearer(token):
    return {"Authorization": "Bearer " + token}


# ---- what is answered to anybody


def test_health_and_info_ask_for_no_credential_and_name_no_workspace(serving, make_workspace):
    """Specification 11."""

    async def run():
        async with serving(_config(make_workspace("secret-project"))) as running, _http() as http:
            for path in ("/healthz", "/readyz", "/v1/info"):
                response = await http.get(running.url + path)
                text = await response.text()
                assert response.status == 200, path
                assert "secret-project" not in text and "token:" not in text
            info = await (await http.get(running.url + "/v1/info")).json()
            assert info["protocol"] == {"minimum": 1, "maximum": 1}
            assert info["auth"] == [{"type": "token"}]
            # A probe asks for health by an address, or by a name of its own.
            response = await http.get(running.url + "/healthz", headers={"Host": "10.1.2.3:8017"})
            assert response.status == 200
            assert running.lines() == []

    asyncio.run(run())


def test_not_ready_when_no_worker_could_be_started(serving, make_workspace, monkeypatch):
    async def run():
        async with serving(_config(make_workspace("robot"))) as running, _http() as http:
            monkeypatch.setattr(running.gateway, "not_ready", lambda: "/var/lib/partcad cannot be written")
            response = await http.get(running.url + "/readyz")
            assert response.status == 503
            assert "/var/lib" not in await response.text()

    asyncio.run(run())


# ---- credentials, names and origins


def test_no_credential_is_read_from_a_query_string(serving, make_workspace, capfd, caplog):
    """Specification 3."""

    async def run():
        async with serving(_config(make_workspace("robot"))) as running, _http() as http:
            token = running.token("admin")
            for name in ("token", "access_token", "authorization"):
                for path in ("/v1/connect/robot", "/v1/connect"):
                    response = await http.get(running.url + path, params={name: token})
                    assert response.status == 401
                response = await http.post(running.url + "/v1/rpc/robot", params={name: token}, json={})
                assert response.status == 401
                assert "Bearer" in response.headers["WWW-Authenticate"]
            return token, running.log.getvalue()

    with caplog.at_level("DEBUG"):
        token, log = asyncio.run(run())
    said = capfd.readouterr()
    for text in (log, said.out, said.err, caplog.text):
        assert token not in text and token.split("_", 2)[2] not in text
    assert "auth_failure" in log


def test_a_page_and_another_name_are_refused_before_a_credential_is_looked_at(serving, make_workspace):
    async def run():
        data = _config(make_workspace("robot"), allowedOrigins=["https://cad.example.com"], serverNames=["farm"])
        async with serving(data) as running, _http() as http:
            token = running.token("admin")
            url = running.url + "/v1/rpc/robot"
            call = {"jsonrpc": "2.0", "id": 1, "method": "server.info"}

            async def status(**headers):
                return (await http.post(url, json=call, headers={**_bearer(token), **headers})).status

            assert await status() == 200
            for origin in ("https://evil.example.com", "null", "http://localhost:8017", "https://cad.example.com.evil"):
                assert await status(Origin=origin) == 403
            assert await status(Origin="https://cad.example.com") == 200
            for host in ("evil.example.com", "127.0.0.1.nip.io:8017", "10.0.0.4", "farm.evil.example.com"):
                assert await status(Host=host) == 403
            for host in ("farm", "FARM:8017", "localhost", "127.0.0.1:1"):
                assert await status(Host=host) == 200
            assert (await http.get(running.url + "/healthz", headers={"Origin": "https://x"})).status == 403

    asyncio.run(run())


def test_ten_wrong_tokens_and_the_address_is_turned_away(serving, make_workspace):
    async def run():
        async with serving(_config(make_workspace("robot"))) as running, _http() as http:
            token = running.token("admin")
            url = running.url + "/v1/rpc/robot"
            call = {"jsonrpc": "2.0", "id": 1, "method": "server.info"}
            # Nobody guesses with nothing: a scanner behind the load balancer everybody comes
            # by is not how to turn everybody away.
            for _ in range(FAILURES * 2):
                assert (await http.post(url, json=call)).status == 401
            assert (await http.post(url, json=call, headers=_bearer(token))).status == 200
            # A token of ours that is wrong, and what is no token of ours: 'auth.token.value' can be anything.
            wrong = ["pc_%s_%s" % ("0" * 12, "A" * 32), "a-guess"]
            for number in range(FAILURES):
                assert (await http.post(url, json=call, headers=_bearer(wrong[number % 2]))).status == 401
            # The right one too: whether it is right is what is being asked.
            response = await http.post(url, json=call, headers=_bearer(token))
            assert response.status == 429 and int(response.headers["Retry-After"]) > 0

    asyncio.run(run())


def test_an_address_is_a_proxy_s_word_only_where_the_proxy_is_trusted(serving, make_workspace):
    """What is rate-limited and recorded, and what a client can write itself, are not the same."""

    async def run(trusted):
        listen = [{"address": "127.0.0.1:0", "auth": ["token"], "trustedProxies": trusted}]
        async with serving(_config(make_workspace("robot-%d" % len(trusted)), listen=listen)) as running:
            async with _http() as http:
                headers = {"X-Forwarded-For": "6.6.6.6, 10.0.0.9, 10.9.0.1"}
                await http.post(running.url + "/v1/rpc/robot", json={}, headers=headers)
            return running.lines("auth_failure")[0]["source"]

    assert asyncio.run(run([])) == "127.0.0.1"
    # The last one that is no trusted proxy: what is before it is the client's.
    assert asyncio.run(run(["127.0.0.1", "10.9.0.0/16"])) == "10.0.0.9"


# ---- the tunnel


def test_the_upgrade_says_what_a_client_has_to_know_first(serving, connected, make_workspace):
    async def run():
        root = make_workspace("robot")
        async with serving(_config(root)) as running:
            token = running.token("viewer")
            async with connected(running, token, "robot", headers={PROTOCOL_HEADER: "1"}) as client:
                headers = client.ws._response.headers
                assert headers[WORKSPACE_ROOT_HEADER] == root
                assert headers[PROTOCOL_HEADER] == "1" and headers[SERVER_VERSION_HEADER]
                assert await client.call("rpc.discover") == {"jsonrpc": "2.0", "id": 1, "result": {"methods": []}}

    asyncio.run(run())


@pytest.mark.parametrize("said", ["2", "0", "x", "-1", "1.0", ""])
def test_a_protocol_this_server_does_not_speak_is_answered_with_the_ones_it_does(serving, make_workspace, said):
    async def run():
        async with serving(_config(make_workspace("robot"))) as running, _http() as http:
            headers = {**_bearer(running.token("viewer")), PROTOCOL_HEADER: said}
            response = await http.get(running.url + "/v1/connect/robot", headers=headers)
            assert response.status == 426
            assert (await response.json())["protocol"] == {"minimum": 1, "maximum": 1}

    asyncio.run(run())


def test_a_forwarded_frame_arrives_byte_for_byte_both_ways(serving, connected, make_workspace, state_dir):
    """Specification 6: spacing, key order, headers and attachments included."""

    async def run():
        root = make_workspace("robot")
        raw = RawWorker(state_dir)
        workers = Workers(state_dir, {})
        async with serving(_config(root), workers=workers) as running:
            policy = running.gateway.pool._policy_file(root)
            await raw.listen(root, policy)
            async with connected(running, running.token("viewer"), "robot") as client:
                body = '{ "params":{"b":2,"a":"\\u00e9é"} ,"method" : "list.all","id":7,"jsonrpc":"2.0"}'.encode(
                    "utf-8"
                )
                sent = b"Content-Length: %d\r\nAttachment-Lengths: 4,0\r\nAccept-Attachments: 1\r\n\r\n" % len(body)
                sent += body + b"\x00\r\n\xff"
                sent += b"".join(encode_message({"jsonrpc": "2.0", "method": "log.mode", "params": {"level": 10}}))
                # In pieces that say nothing of where a frame ends.
                for at in range(0, len(sent), 11):
                    await client.ws.send_bytes(sent[at : at + 11])
                await raw.has(len(sent))
                assert raw.received == sent

                answered = b'Content-Length: 34\r\n\r\n{"jsonrpc":"2.0","method":"log"  }'
                answered += b"".join(
                    encode_message({"jsonrpc": "2.0", "id": 7, "result": {"f": os.urandom(300000)}}, attachments=True)
                )
                raw.writer.write(answered)
                got = b""
                while len(got) < len(answered):
                    got += (await client.ws.receive(timeout=20)).data
                assert got == answered
        assert workers.started == []

    asyncio.run(run())


def test_an_answer_of_the_gateway_s_is_never_inside_one_of_the_worker_s(serving, connected, make_workspace, state_dir):
    async def run():
        root = make_workspace("robot")
        raw = RawWorker(state_dir)
        async with serving(_config(root), workers=Workers(state_dir, {})) as running:
            await raw.listen(root, running.gateway.pool._policy_file(root))
            async with connected(running, running.token("viewer"), "robot") as client:
                await client.send({"jsonrpc": "2.0", "id": 1, "method": "list.all"})
                await raw.has(1)
                frame = b"".join(encode_message({"jsonrpc": "2.0", "id": 1, "result": "x" * 5000}))
                raw.writer.write(frame[:1000])
                assert (await client.ws.receive(timeout=20)).data == frame[:1000][: frame.find(b"\r\n\r\n") + 4]
                # Asked in the middle of the worker's answer, and answered after it.
                await client.send({"jsonrpc": "2.0", "id": 2, "method": "server.info"})
                await client.send({"jsonrpc": "2.0", "id": 3, "method": "design.render"})
                await asyncio.sleep(0.3)
                raw.writer.write(frame[1000:])
                client.received = frame[: frame.find(b"\r\n\r\n") + 4]
                assert (await client.message())["id"] == 1
                assert {(await client.message())["id"], (await client.message())["id"]} == {2, 3}

    asyncio.run(run())


def test_what_is_not_the_protocol_ends_the_tunnel(serving, connected, make_workspace):
    async def run():
        root = make_workspace("robot")
        data = _config(root, limits={"maxRequestSize": 2048})
        async with serving(data) as running:
            token = running.token("viewer")
            for sent, code in (
                (b"GET / HTTP/1.1\r\n\r\n", relay.CLOSE_PROTOCOL_ERROR),
                (b"Content-Length: 1\r\n\r\n{", relay.CLOSE_PROTOCOL_ERROR),
                (b"Content-Length: 4096\r\n\r\n", relay.CLOSE_TOO_LARGE),
            ):
                async with connected(running, token, "robot") as client:
                    await client.ws.send_bytes(sent)
                    assert await client.message() is None
                    assert client.ws.close_code == code
            async with connected(running, token, "robot") as client:
                await client.ws.send_str("{}")
                assert await client.message() is None
            # A batch, and an answer, are messages: they are answered, and go nowhere.
            async with connected(running, token, "robot") as client:
                await client.send([{"jsonrpc": "2.0", "id": 1, "method": "adhoc.convert"}])
                assert (await client.message())["error"]["code"] == relay.INVALID_REQUEST
                await client.send({"jsonrpc": "2.0", "id": 5, "result": 1})
                assert (await client.message())["error"]["code"] == relay.INVALID_REQUEST

    asyncio.run(run())


# ---- which role may call what


def test_a_method_nobody_classified_is_refused_to_all_but_an_administrator(serving, connected, make_workspace):
    """Specification 5."""
    asked = []
    registry = {"brand.new": lambda session, params: asked.append(1) or "done"}

    async def run():
        async with serving(_config(make_workspace("robot")), registry) as running:
            for name in ("viewer", "editor"):
                async with connected(running, running.token(name), "robot") as client:
                    assert (await client.call("brand.new"))["error"]["code"] == FORBIDDEN
            assert asked == []
            async with connected(running, running.token("admin"), "robot") as client:
                assert (await client.call("brand.new"))["result"] == "done"

    asyncio.run(run())


def test_a_viewer_s_call_of_an_editor_s_method_never_reaches_the_worker(serving, connected, make_workspace):
    """Specification 21."""
    seen = []
    methods = ("comment.add", "design.render", "cae.analyze", "daemon.reset", "list.all")
    registry = {name: lambda session, params, name=name: seen.append(name) or "done" for name in methods}

    async def run():
        async with serving(_config(make_workspace("robot")), registry) as running:
            async with connected(running, running.token("viewer"), "robot") as client:
                for method, params in (
                    ("comment.add", {}),
                    ("design.render", {}),
                    ("design.render", {"inline": True, "output_dir": "/x"}),
                    ("cae.analyze", {}),
                    ("daemon.reset", {}),
                    ("daemon.stop", {}),
                    ("daemon.settings", {"settings": []}),
                ):
                    answer = await client.call(method, params)
                    assert answer["error"]["code"] == FORBIDDEN == -32005, method
                # And a notification, which is owed no answer, does nothing either.
                await client.send({"jsonrpc": "2.0", "method": "comment.add", "params": {}})
                await client.send({"jsonrpc": "2.0", "method": "daemon.stop"})
                assert (await client.call("list.all"))["result"] == "done"
                assert (await client.call("cae.analyze", {"inline": True}))["result"] == "done"
                assert seen == ["list.all", "cae.analyze"]
            async with connected(running, running.token("editor"), "robot") as client:
                assert (await client.call("comment.add"))["result"] == "done"
                assert (await client.call("daemon.reset"))["error"]["code"] == FORBIDDEN
            assert len(running.lines("deny")) == 10

    asyncio.run(run())


def test_who_holds_no_role_on_a_workspace_neither_sees_it_nor_reaches_it(serving, connected, make_workspace):
    """Specification 22."""

    async def run():
        open_root, closed = make_workspace("open"), make_workspace("closed")
        data = _config(open_root, closed)
        data["workspaces"]["list"][1]["access"] = {"viewer": ["token:editor"]}
        async with serving(data) as running, _http() as http:
            tokens = {name: running.token(name) for name in ("viewer", "editor", "stranger")}

            async def listed(name):
                async with connected(running, tokens[name]) as client:
                    answer = await client.call("server.workspace.list")
                    return {entry["name"]: entry["role"] for entry in answer["result"]["workspaces"]}

            assert await listed("viewer") == {"open": "viewer"}
            assert await listed("editor") == {"open": "editor", "closed": "viewer"}
            assert await listed("stranger") == {}
            texts = set()
            for name in ("closed", "nothing-of-this-name"):
                for request in (http.get, http.post):
                    path = "/v1/connect/" if request == http.get else "/v1/rpc/"
                    body = {} if request == http.get else {"json": {"jsonrpc": "2.0", "id": 1, "method": "list.all"}}
                    response = await request(
                        running.url + path + name,
                        headers=(
                            {
                                **_bearer(tokens["viewer"]),
                                "Connection": "Upgrade",
                                "Upgrade": "websocket",
                                "Sec-WebSocket-Version": "13",
                                "Sec-WebSocket-Key": "AAAAAAAAAAAAAAAAAAAAAA==",
                            }
                            if request == http.get
                            else _bearer(tokens["viewer"])
                        ),
                        **body,
                    )
                    assert response.status == 404
                    texts.add(await response.text())
            # Whether it is there is not theirs to know.
            assert len(texts) == 1
            assert {line["workspace"] for line in running.lines("deny")} == {"closed", "nothing-of-this-name"}

    asyncio.run(run())


# ---- the gateway's own methods


def test_a_method_of_the_server_s_never_reaches_a_worker(serving, connected, make_workspace):
    """Specification 7."""
    seen = []
    registry = {name: lambda session, params: seen.append(1) for name in ("server.info", "server.anything")}

    async def run():
        async with serving(_config(make_workspace("robot")), registry) as running, _http() as http:
            token = running.token("admin")
            async with connected(running, token, "robot") as client:
                info = (await client.call("server.info"))["result"]
                assert info["principal"]["id"] == "token:admin" and info["role"] == "administrator"
                assert (await client.call("server.anything"))["error"]["code"] == relay.METHOD_NOT_FOUND
                status = (await client.call("server.status"))["result"]
                assert status["workers"] == [{"workspace": "robot", "connections": 1}]
            for method in ("server.info", "server.anything"):
                call = {"jsonrpc": "2.0", "id": 1, "method": method}
                await http.post(running.url + "/v1/rpc/robot", json=call, headers=_bearer(token))
            assert seen == []
            # And with no workspace there is nothing else to ask.
            async with connected(running, running.token("viewer")) as client:
                assert (await client.call("server.info"))["result"]["roles"] == {"robot": "viewer"}
                assert (await client.call("list.all"))["error"]["code"] == relay.METHOD_NOT_FOUND
                assert (await client.call("server.status"))["error"]["code"] == FORBIDDEN

    asyncio.run(run())


# ---- one call over HTTP


def test_one_call_over_http_is_answered_without_its_events_and_with_files_as_base64(serving, make_workspace):
    def render(session, params):
        session.emitter.emit("log", {"kind": "log", "levelno": 20, "message": "working"})
        return {"content": b"\x00\x01", "big": "y" * params.get("size", 0)}

    async def run():
        async with serving(_config(make_workspace("robot")), {"render.inline": render}) as running, _http() as http:
            token = running.token("viewer")

            async def post(body, **headers):
                url = running.url + "/v1/rpc/robot"
                return await http.post(url, data=json.dumps(body), headers={**_bearer(token), **headers})

            for size in (0, 500000):
                response = await post({"jsonrpc": "2.0", "id": 3, "method": "render.inline", "params": {"size": size}})
                assert response.status == 200
                assert await response.json() == {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "result": {"content": "AAE=", "big": "y" * size},
                }
            response = await post({"jsonrpc": "2.0", "id": 4, "method": "comment.add"})
            assert response.status == 403 and (await response.json())["error"]["code"] == FORBIDDEN
            response = await post({"jsonrpc": "2.0", "id": 5, "method": "list.all"})
            assert (await response.json())["error"]["code"] == relay.METHOD_NOT_FOUND
            for body in ([], {"jsonrpc": "2.0", "method": "list.all"}, {"id": 1}, 5):
                assert (await post(body)).status == 400
            outcomes = [(line["method"], line["outcome"]) for line in running.lines("call")]
            assert outcomes == [("render.inline", "ok")] * 2 + [("list.all", "error")]
            assert not running.gateway.connections

    asyncio.run(run())


# ---- workers


def test_a_workspace_is_one_worker_however_many_connect(serving, connected, make_workspace):
    """Specification 8."""

    async def run():
        one, two = make_workspace("one"), make_workspace("two")
        workers = Workers(os.path.dirname(os.path.dirname(one)), {"info": lambda session, params: id(session)})
        async with serving(_config(one, two), workers=workers) as running:
            token = running.token("viewer")
            async with connected(running, token, "one") as a, connected(running, token, "one") as b:
                async with connected(running, token, "two") as c:
                    first, second, other = [(await client.call("info"))["result"] for client in (a, b, c)]
            assert first == second != other
            assert sorted(workers.started) == sorted([one, two])

    asyncio.run(run())


def test_connections_that_arrive_at_once_start_one_worker(serving, connected, make_workspace):
    async def run():
        root = make_workspace("robot")
        workers = Workers(os.path.dirname(os.path.dirname(root)), {})
        async with serving(_config(root), workers=workers) as running:
            token = running.token("viewer")

            async def ask():
                async with connected(running, token, "robot") as client:
                    await client.call("rpc.discover")

            await asyncio.gather(*(ask() for _ in range(8)))
            assert workers.started == [root]

    asyncio.run(run())


def test_an_idle_worker_is_stopped_and_one_in_use_is_not(serving, connected, make_workspace):
    """Specification 9."""

    async def run():
        idle, used = make_workspace("idle"), make_workspace("used")
        workers = Workers(os.path.dirname(os.path.dirname(idle)), {})
        async with serving(_config(idle, used, workers={"idleTimeout": 0.5}), workers=workers) as running:
            token = running.token("viewer")
            async with connected(running, token, "used") as client:
                async with connected(running, token, "idle"):
                    pass
                deadline = time.monotonic() + 30
                while workers.stopped != [idle] and time.monotonic() < deadline:
                    await asyncio.sleep(0.05)
                assert workers.stopped == [idle]
                assert (await client.call("rpc.discover"))["result"]
            # And it is started again for who asks for it next.
            async with connected(running, token, "idle") as client:
                assert (await client.call("rpc.discover"))["result"]
            assert workers.started == [used, idle, idle]

    asyncio.run(run())


def test_over_the_limit_an_idle_worker_makes_room_and_only_then_is_a_connection_refused(
    serving, connected, make_workspace
):
    """Specification 9."""

    async def run():
        roots = [make_workspace(name) for name in ("a", "b", "c")]
        workers = Workers(os.path.dirname(os.path.dirname(roots[0])), {})
        async with serving(_config(*roots, workers={"max": 2}), workers=workers) as running, _http() as http:
            token = running.token("viewer")
            async with connected(running, token, "a"):
                pass
            async with connected(running, token, "b"):
                # 'a' has nobody, and goes.
                async with connected(running, token, "c") as client:
                    assert workers.stopped == [roots[0]]
                    assert (await client.call("rpc.discover"))["result"]
                    # Now both are in use.
                    with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
                        async with connected(running, token, "a"):
                            pass
                    assert refused.value.status == 503
                    assert int(refused.value.headers["Retry-After"]) > 0
                    call = {"jsonrpc": "2.0", "id": 1, "method": "list.all"}
                    response = await http.post(running.url + "/v1/rpc/a", json=call, headers=_bearer(token))
                    assert response.status == 503 and "Retry-After" in response.headers
                    assert workers.stopped == [roots[0]]
            async with connected(running, token, "a") as client:
                assert (await client.call("rpc.discover"))["result"]

    asyncio.run(run())


def test_a_daemon_that_is_not_a_worker_is_never_forwarded_to(serving, connected, make_workspace):
    """One the server's own user started has no policy: it builds what it is asked with whatever it is sent."""
    asked = []

    async def run():
        root = make_workspace("robot")
        workers = Workers(
            os.path.dirname(os.path.dirname(root)), {"list.all": lambda session, params: asked.append(1) or "done"}
        )
        workers.start(root, "", settings=["--quiet"])

        async with serving(_config(root), workers=workers) as running:
            token = running.token("admin")
            # The launcher is asked for one that is, and here it is not given.
            start, running.gateway.pool._start = workers.start, lambda root, policy: workers._servers[root]._path
            with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
                async with connected(running, token, "robot"):
                    pass
            assert refused.value.status == 502 and asked == []
            # Nor one with another policy: that of a server with other rules.
            workers.stop(root)
            workers.start(root, "/another/policy.json")
            with pytest.raises(aiohttp.WSServerHandshakeError):
                async with connected(running, token, "robot"):
                    pass
            workers.stop(root)
            running.gateway.pool._start = start
            async with connected(running, token, "robot") as client:
                assert (await client.call("list.all"))["result"] == "done"

    asyncio.run(run())


def test_a_workspace_that_cannot_be_served_says_so_and_tells_no_client_why(serving, connected, make_workspace, caplog):
    async def run():
        root, inner = make_workspace("robot"), make_workspace("robot/inner")
        data = {
            "workspaces": {
                "list": [{"name": "gone", "directory": root + "-gone"}, {"name": "inner", "directory": inner}]
            },
            "roles": ROLES,
        }
        async with serving(data) as running:
            token = running.token("viewer")
            for name in ("gone", "inner"):
                with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
                    async with connected(running, token, name):
                        pass
                assert refused.value.status == 503 and root not in refused.value.message
            async with connected(running, token) as client:
                listed = (await client.call("server.workspace.list"))["result"]["workspaces"]
                assert {entry["name"]: entry["state"] for entry in listed} == {"gone": "failed", "inner": "failed"}

    asyncio.run(run())
    assert "inside another package" in caplog.text and "is not there" in caplog.text


def test_a_policy_says_what_the_configuration_does(state_dir, make_workspace):
    root = make_workspace("robot")
    said = []
    for data in ({}, {"clientConfig": {"allow": ["country"]}}, {}):
        path = WorkerPool(from_data(data, state_dir))._policy_file(root)
        with open(path, encoding="utf-8") as f:
            said.append((path, json.load(f)))
    assert said[0][1]["root"] == root and "country" in said[0][1]["allow"] and len(said[0][1]["allow"]) > 10
    assert said[1][1]["allow"] == ["country"]
    # Another policy is another file, so a worker started with the old one is another.
    assert said[0][0] == said[2][0] != said[1][0]


# ---- a credential's life


@pytest.mark.parametrize("how", ["taken back", "too old"])
def test_a_credential_gone_bad_refuses_the_next_request_and_lets_the_running_one_finish(
    serving, connected, make_workspace, how
):
    release, started = threading.Event(), threading.Event()

    def slow(session, params):
        started.set()
        release.wait(60)
        return "finished"

    async def run():
        limits = {"maxConnectionAge": 1.0} if how == "too old" else {}
        async with serving(_config(make_workspace("robot"), limits=limits), {"list.all": slow}) as running:
            async with connected(running, running.token("viewer"), "robot") as client:
                running_id = await client.ask("list.all")
                await asyncio.get_running_loop().run_in_executor(None, started.wait, 30)
                if how == "too old":
                    await asyncio.sleep(1.1)
                else:
                    running.gateway.tokens.remove("viewer")
                refused = await client.call("version")
                assert refused["error"]["code"] == FORBIDDEN
                release.set()
                assert (await client.answer(running_id))["result"] == "finished"
                assert await client.message() is None
                assert client.ws.close_code == CLOSE_CREDENTIAL_EXPIRED

    try:
        asyncio.run(run())
    finally:
        release.set()


# ---- the audit log


def test_every_call_is_one_line_and_no_line_holds_a_parameter_or_a_credential(
    serving, connected, make_workspace, state_dir
):
    """Specification 23, with a marker in both."""
    marker = "MARKER-7f3a"
    registry = {
        "list.all": lambda session, params: "done " + params["secret"],
        "info": lambda session, params: 1 / 0,
    }

    async def run():
        root = make_workspace("robot")
        async with serving(_config(root), registry) as running, _http() as http:
            token = running.token("viewer")
            async with connected(running, token, "robot") as client:
                assert marker in (await client.call("list.all", {"secret": marker}))["result"]
                assert (await client.call("info", {"secret": marker}))["error"]
                await client.call("comment.add", {"text": marker})
                await client.call("server.info", {"secret": marker})
                await client.send({"jsonrpc": "2.0", "method": "log.mode", "params": {"level": 10, "x": marker}})
                await client.call("rpc.discover")
            call = {"jsonrpc": "2.0", "id": marker[:3], "method": "list.all", "params": {"secret": marker}}
            await http.post(running.url + "/v1/rpc/robot", json=call, headers=_bearer(token))
            await http.post(
                running.url + "/v1/rpc/robot", json=call, headers=_bearer("pc_%s_%s" % ("0" * 12, "A" * 32))
            )
            return token, running.log.getvalue(), running.lines()

    token, text, lines = asyncio.run(run())
    assert marker not in text and token not in text and token.split("_", 2)[2] not in text
    assert "A" * 32 not in text
    assert [(line["event"], line.get("method"), line.get("outcome")) for line in lines] == [
        ("connect", None, None),
        ("call", "list.all", "ok"),
        ("call", "info", "error"),
        ("deny", "comment.add", None),
        ("call", "server.info", "ok"),
        ("call", "log.mode", "sent"),
        ("call", "rpc.discover", "ok"),
        ("disconnect", None, None),
        ("call", "list.all", "ok"),
        ("auth_failure", None, None),
    ]
    for line in lines:
        assert line["time"].endswith("Z") and line["source"] == "127.0.0.1"
        if line["event"] != "auth_failure":
            assert (line["principal"], line["name"], line["auth"]) == ("token:viewer", "viewer", "token")
            assert line["workspace"] == "robot"
    called, failed = lines[1:3]
    assert called["id"] == 1 and isinstance(called["ms"], int) and "code" not in called
    assert failed["code"] == relay.INTERNAL_ERROR


def test_what_a_client_left_unanswered_is_recorded_as_cancelled(serving, connected, make_workspace):
    started = threading.Event()

    def slow(session, params):
        from partcad_service_json_rpc.core import cancellation

        started.set()
        for _ in range(600):
            cancellation.check()
            time.sleep(0.05)

    async def run():
        async with serving(_config(make_workspace("robot")), {"list.all": slow}) as running:
            async with connected(running, running.token("viewer"), "robot") as client:
                request = await client.ask("list.all")
                await asyncio.get_running_loop().run_in_executor(None, started.wait, 30)
                # The worker's own cancellation, forwarded like anything else.
                await client.send({"jsonrpc": "2.0", "method": "$/cancelRequest", "params": {"id": request}})
                assert (await client.answer(request))["error"]["code"] == relay.REQUEST_CANCELLED
                started.clear()
                await client.ask("list.all")
                await asyncio.get_running_loop().run_in_executor(None, started.wait, 30)
            deadline = time.monotonic() + 30
            while len(running.lines("disconnect")) < 1 and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
            calls = [line for line in running.lines("call") if line["method"] == "list.all"]
            assert [line["outcome"] for line in calls] == ["cancelled", "cancelled"]

    asyncio.run(run())


def test_an_audit_log_takes_no_field_it_does_not_know(tmp_path):
    from partcad_server.audit import AuditLog

    log = AuditLog(str(tmp_path / "audit.log"))
    log.write("call", method="x" * 1000, id={"any": "thing"})
    with pytest.raises(TypeError, match="params"):
        log.write("call", params={"a": 1})
    os.replace(tmp_path / "audit.log", tmp_path / "audit.log.1")
    log.reopen()
    log.write("call", method="after")
    log.close()
    first = json.loads((tmp_path / "audit.log.1").read_text(encoding="utf-8"))
    assert len(first["method"]) < 200 and first["id"] == "dict"
    assert json.loads((tmp_path / "audit.log").read_text(encoding="utf-8"))["method"] == "after"
    if os.name != "nt":
        assert (tmp_path / "audit.log").stat().st_mode & 0o777 == 0o600


# ---- limits, diagnostics and stopping


def test_a_server_takes_as_many_connections_as_it_says(serving, connected, make_workspace):
    async def run():
        async with serving(_config(make_workspace("robot"), limits={"maxConnections": 1})) as running:
            token = running.token("viewer")
            async with connected(running, token):
                with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
                    async with connected(running, token):
                        pass
                assert refused.value.status == 503 and "Retry-After" in refused.value.headers
            async with connected(running, token):
                pass

    asyncio.run(run())


def test_metrics_count_and_name_nobody(serving, connected, make_workspace):
    async def run():
        data = _config(make_workspace("robot"), diagnostics={"listen": "127.0.0.1:0"})
        async with serving(data) as running, _http() as http:
            async with connected(running, running.token("viewer"), "robot") as client:
                await client.call("rpc.discover")
                text = await (await http.get(running.server.diagnostics + "/metrics")).text()
            assert "partcad_server_connections 1" in text and "partcad_server_workers 1" in text
            assert 'partcad_server_events_total{event="call",outcome="ok"} 1' in text
            assert "robot" not in text and "viewer" not in text
            # Not where a client is served, and not by another name.
            assert (await http.get(running.url + "/metrics")).status == 404
            response = await http.get(running.server.diagnostics + "/metrics", headers={"Host": "evil.example.com"})
            assert response.status == 403

    asyncio.run(run())


def test_stopping_finishes_what_is_served_and_takes_nothing_new(serving, connected, make_workspace):
    """Specification 10, in process: '/readyz', the request that runs, the one that does not, and the workers."""
    release, started = threading.Event(), threading.Event()

    def slow(session, params):
        started.set()
        release.wait(60)
        return "finished"

    async def run():
        root = make_workspace("robot")
        workers = Workers(os.path.dirname(os.path.dirname(root)), {"list.all": slow})
        async with serving(_config(root, shutdown={"grace": 60}), workers=workers) as running, _http() as http:
            token = running.token("viewer")
            async with connected(running, token, "robot") as busy, connected(running, token, "robot") as idle:
                request = await busy.ask("list.all")
                await asyncio.get_running_loop().run_in_executor(None, started.wait, 30)
                stopping = asyncio.ensure_future(running.server.stop())
                # Nothing is being done for this one, and it goes at once.
                assert await idle.message() is None
                assert idle.ws.close_code == relay.CLOSE_GOING_AWAY
                assert (await http.get(running.url + "/readyz")).status == 503
                assert (await http.get(running.url + "/healthz")).status == 200
                with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
                    async with connected(running, token, "robot"):
                        pass
                assert refused.value.status == 503
                assert (await busy.call("version"))["error"]
                assert not stopping.done() and workers.stopped == []
                release.set()
                assert (await busy.answer(request))["result"] == "finished"
                assert await busy.message() is None
            await asyncio.wait_for(stopping, 30)
            assert workers.stopped == [root]

    try:
        asyncio.run(run())
    finally:
        release.set()


def test_stopping_does_not_wait_past_its_grace(serving, connected, make_workspace):
    release, started = threading.Event(), threading.Event()

    def slow(session, params):
        started.set()
        release.wait(120)

    async def run():
        root = make_workspace("robot")
        workers = Workers(os.path.dirname(os.path.dirname(root)), {"list.all": slow})
        data = _config(root, shutdown={"grace": 0.5, "workers": "keep"})
        async with serving(data, workers=workers) as running:
            async with connected(running, running.token("viewer"), "robot") as client:
                await client.ask("list.all")
                await asyncio.get_running_loop().run_in_executor(None, started.wait, 30)
                await asyncio.wait_for(running.server.stop(), 60)
                assert await client.message() is None
            # Left for the server that replaces this one, which counts it as its own.
            assert workers.stopped == []
            pool = WorkerPool(running.gateway.config)
            await pool.adopt([running.gateway.workspaces.get("robot")])
            assert pool.status() == [{"workspace": "robot", "connections": 0}]

    try:
        asyncio.run(run())
    finally:
        release.set()


def test_the_methods_of_a_gateway_need_no_running_server(state_dir):
    """What is made at start-up does not touch a configuration it was only shown."""
    assert Gateway(from_data({}, state_dir)).info(from_data({}, state_dir).listen[0])["auth"] == [{"type": "peer"}]
