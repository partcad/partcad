#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The server as a client meets it: endpoints, tunnels, roles, turns, the audit log, and how it stops.

Each test runs a server on a loopback port over methods of the test's own (see `conftest.py`).
The specifications named here are those of section 19 of `docs/design/server.md`.
"""

import asyncio
import base64
import json
import os
import threading
import time

import aiohttp
import pytest
from gateway_harness import until

from partcad_service_json_rpc.server import server as server_module
from partcad_service_json_rpc.server import tunnel
from partcad_service_json_rpc.server.app import FAILURES, Gateway
from partcad_service_json_rpc.server.config import from_data
from partcad_utils.framing import FileAttachment
from partcad_utils.server_protocol import (
    CLOSE_CREDENTIAL_EXPIRED,
    CLOSE_RESTARTING,
    FORBIDDEN,
    PROTOCOL,
    PROTOCOL_HEADER,
    RESTARTING,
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


@pytest.mark.parametrize(
    "hop, address",
    [
        ("10.0.0.9", "10.0.0.9"),
        # As Azure's gateway writes it.
        ("10.0.0.9:51742", "10.0.0.9"),
        ("[2001:db8::1]:51742", "2001:db8::1"),
        ("2001:db8::1", "2001:db8::1"),
        ("10.0.0.9:x", None),
        ("example.com:80", None),
        ("[10.0.0.9", None),
        ("", None),
    ],
)
def test_a_proxy_may_say_the_port_too(hop, address):
    from partcad_service_json_rpc.server.app import _hop_address

    if address is None:
        with pytest.raises(ValueError):
            _hop_address(hop)
    else:
        assert str(_hop_address(hop)) == address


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


def test_what_a_client_sends_and_is_sent_is_what_the_daemon_s_own_client_is(serving, connected, make_workspace):
    """Specification 6: the daemon's own frames, attachments, log levels and events, over a WebSocket."""
    big = os.urandom(3_000_000)

    def work(session, params):
        session.emitter.emit("log", {"kind": "log", "levelno": 10, "message": "debug"})
        session.emitter.emit("log", {"kind": "log", "levelno": 30, "message": "warning"})
        return {"was": params, "file": big}

    async def run():
        async with serving(_config(make_workspace("robot")), {"list.all": work}) as running:
            async with connected(running, running.token("viewer"), "robot") as client:
                body = (
                    '{ "params":{"b":{"$attachment":0},"a":"\\u00e9é"} ,"method" : "list.all","id":7,"jsonrpc":"2.0"}'
                )
                body = body.encode("utf-8")
                sent = b"Content-Length: %d\r\nAttachment-Lengths: 4,0\r\nAccept-Attachments: 1\r\n\r\n" % len(body)
                sent += body + b"\x00\r\n\xff"
                # In pieces that say nothing of where a frame ends.
                for at in range(0, len(sent), 11):
                    await client.ws.send_bytes(sent[at : at + 11])
                answer = await client.answer(7)
                assert answer["result"]["was"] == {"b": b"\x00\r\n\xff", "a": "éé"}
                assert bytes(answer["result"]["file"]) == big
                # Its events before its answer, at the daemon's own level, each saying whose it is.
                assert [(event["params"]["message"], event["request"]) for event in client.events] == [("warning", 7)]
                client.events.clear()
                await client.send({"jsonrpc": "2.0", "method": "log.mode", "params": {"level": 10}})
                await client.call("list.all")
                assert [event["params"]["message"] for event in client.events] == ["debug", "warning"]

    asyncio.run(run())


def test_an_answer_of_the_server_s_own_does_not_wait_for_the_daemon_s(serving, connected, make_workspace):
    release, started = threading.Event(), threading.Event()

    def slow(session, params):
        started.set()
        release.wait(60)
        return "x" * 5_000_000

    async def run():
        async with serving(_config(make_workspace("robot")), {"list.all": slow}) as running:
            async with connected(running, running.token("viewer"), "robot") as client:
                first = await client.ask("list.all")
                await asyncio.to_thread(started.wait, 30)
                assert (await client.call("server.info"))["result"]["role"] == "viewer"
                assert (await client.call("design.render"))["error"]["code"] == FORBIDDEN
                release.set()
                # And each comes whole, however many are on their way.
                asked = [await client.ask("server.info") for _ in range(20)]
                assert len((await client.answer(first))["result"]) == 5_000_000
                for request in asked:
                    if request not in {event.get("id") for event in client.events}:
                        assert (await client.answer(request))["result"]

    try:
        asyncio.run(run())
    finally:
        release.set()


def test_a_client_that_stops_reading_is_dropped_and_its_request_stopped(
    serving, connected, make_workspace, monkeypatch
):
    """By the policy the daemon has for its own clients: nothing is held for one without limit."""
    from partcad_service_json_rpc.core import cancellation
    from partcad_service_json_rpc.transport import async_writer

    monkeypatch.setattr(async_writer.AsyncWriter.__init__, "__defaults__", (None, 0.5, 4 << 20))
    stopped = threading.Event()

    def flood(session, params):
        try:
            for _ in range(600):
                session.emitter.emit("items", "x" * 1_000_000)
                time.sleep(0.01)
                cancellation.check()
        except cancellation.RequestCancelled:
            stopped.set()
            raise

    async def run():
        async with serving(_config(make_workspace("robot")), {"list.all": flood}) as running:
            async with connected(running, running.token("viewer"), "robot") as client:
                # The transport reads for as long as nobody stops it.
                client.ws._response.connection.transport.pause_reading()
                await client.ask("list.all")
                assert await asyncio.to_thread(stopped.wait, 60)

    asyncio.run(run())


def test_what_is_not_the_protocol_ends_the_tunnel(serving, connected, make_workspace):
    async def run():
        root = make_workspace("robot")
        data = _config(root, limits={"maxRequestSize": 2048})
        async with serving(data) as running:
            token = running.token("viewer")
            for sent, code in (
                (b"GET / HTTP/1.1\r\n\r\n", tunnel.CLOSE_PROTOCOL_ERROR),
                (b"Content-Length: 1\r\n\r\n{", tunnel.CLOSE_PROTOCOL_ERROR),
                (b"Content-Length: 4096\r\n\r\n", tunnel.CLOSE_TOO_LARGE),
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
                assert (await client.message())["error"]["code"] == tunnel.INVALID_REQUEST
                await client.send({"jsonrpc": "2.0", "id": 5, "result": 1})
                assert (await client.message())["error"]["code"] == tunnel.INVALID_REQUEST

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


def test_nothing_of_a_viewer_s_call_of_an_editor_s_method_is_served(serving, connected, make_workspace):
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


def test_the_cache_is_named_to_whoever_said_who_they_are(serving, connected, make_workspace, monkeypatch):
    """Specification 63."""
    from partcad_utils.user_config import user_config

    config = _config(make_workspace("robot"))

    async def ask(name):
        async with serving(config) as running, _http() as http:
            async with connected(running, running.token(name)) as client:
                info = (await client.call("server.info"))["result"]
            async with http.get(running.url + "/v1/info") as answer:
                anybody = await answer.text()
            assert "cache" not in anybody and "acme-cad" not in anybody
            return info.get("cache")

    for option in ("cache_s3", "cache_bucket", "cache_bucket_region", "cache_bucket_endpoint_url"):
        monkeypatch.setattr(user_config, option, "" if option != "cache_s3" else False)
    monkeypatch.setattr(user_config, "cache_bucket_credential_command", ["print-a-token"])
    assert asyncio.run(ask("a")) is None
    monkeypatch.setattr(user_config, "cache_bucket", "s3://acme-cad/partcad")
    monkeypatch.setattr(user_config, "cache_bucket_region", "eu-central-1")
    # Where it is, and nothing of how this server is somebody there.
    assert asyncio.run(ask("b")) == {"url": "s3://acme-cad/partcad/", "region": "eu-central-1"}
    monkeypatch.setattr(user_config, "cache_bucket", "s3://key:secret@acme-cad")
    assert asyncio.run(ask("c")) is None


def test_a_method_of_the_server_s_never_reaches_the_registry(serving, connected, make_workspace):
    """Specification 7."""
    seen = []
    registry = {name: lambda session, params: seen.append(1) for name in ("server.info", "server.anything")}

    async def run():
        async with serving(_config(make_workspace("robot")), registry) as running, _http() as http:
            token = running.token("admin")
            async with connected(running, token, "robot") as client:
                info = (await client.call("server.info"))["result"]
                assert info["principal"]["id"] == "token:admin" and info["role"] == "administrator"
                assert (await client.call("server.anything"))["error"]["code"] == tunnel.METHOD_NOT_FOUND
                status = (await client.call("server.status"))["result"]
                assert (status["connections"], status["contexts"]) == (1, 0)
                assert status["requests"] == {"running": 0, "waiting": 0}
            for method in ("server.info", "server.anything"):
                call = {"jsonrpc": "2.0", "id": 1, "method": method}
                await http.post(running.url + "/v1/rpc/robot", json=call, headers=_bearer(token))
            assert seen == []
            # And with no workspace there is nothing else to ask.
            async with connected(running, running.token("viewer")) as client:
                assert (await client.call("server.info"))["result"]["roles"] == {"robot": "viewer"}
                assert (await client.call("list.all"))["error"]["code"] == tunnel.METHOD_NOT_FOUND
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
            assert (await response.json())["error"]["code"] == tunnel.METHOD_NOT_FOUND
            for body in ([], {"jsonrpc": "2.0", "method": "list.all"}, {"id": 1}, 5):
                assert (await post(body)).status == 400
            outcomes = [(line["method"], line["outcome"]) for line in running.lines("call")]
            assert outcomes == [("render.inline", "ok")] * 2 + [("list.all", "error")]
            assert not running.gateway.connections

    asyncio.run(run())


def test_a_file_in_an_answer_over_http_is_streamed_whole_or_the_answer_is_cut(
    serving, make_workspace, tmp_path, caplog
):
    """A file is read as it is sent, so one that is gone by then cannot be an error in an answer that has begun."""
    path = tmp_path / "part.glb"
    content = bytes(range(256)) * 4000

    def render(session, params):
        path.write_bytes(content)
        made = FileAttachment(open(path, "rb"), len(content))
        if params.get("short"):
            os.truncate(path, 100)
        return {"content": made}

    async def run():
        async with serving(_config(make_workspace("robot")), {"render.inline": render}) as running, _http() as http:
            headers = _bearer(running.token("viewer"))

            async def ask(**params):
                call = {"jsonrpc": "2.0", "id": 1, "method": "render.inline", "params": params}
                async with http.post(running.url + "/v1/rpc/robot", json=call, headers=headers) as response:
                    return await response.json()

            assert base64.b64decode((await ask())["result"]["content"]) == content
            with pytest.raises(aiohttp.ClientError):
                await ask(short=True)
            await until(lambda: len(running.lines("call")) == 2)
            assert [line["outcome"] for line in running.lines("call")] == ["ok", "error"]
            assert not running.gateway.connections

    asyncio.run(run())
    assert "An answer was cut short" in caplog.text


def test_what_is_no_request_is_told_so_and_costs_nothing(serving, make_workspace):
    async def run():
        data = _config(make_workspace("robot"), limits={"maxConnections": 1})
        async with serving(data) as running, _http() as http:
            headers = _bearer(running.token("admin"))
            async with http.post(running.url + "/v1/rpc/robot", data=b"{", headers=headers) as answer:
                assert answer.status == 400 and (await answer.json())["error"]["code"] == tunnel.PARSE_ERROR
            # Asked with the credential and the protocol of a client, and by no WebSocket.
            async with http.get(
                running.url + "/v1/connect", headers={**headers, PROTOCOL_HEADER: str(PROTOCOL)}
            ) as answer:
                assert answer.status == 400 and "upgraded" in await answer.text()
            # A server nobody logs in to with OAuth says so to a client that knows it.
            async with http.get(running.url + "/.well-known/oauth-protected-resource") as answer:
                assert answer.status == 404 and "No authorization server" in await answer.text()
            running.gateway.connections = 1
            async with http.post(running.url + "/v1/rpc/robot", json={}, headers=headers) as answer:
                assert answer.status == 503 and "as many connections" in await answer.text()
            running.gateway.connections = 0

    asyncio.run(run())


def test_a_workspace_that_cannot_be_kept_is_not_served(serving, connected, make_workspace, monkeypatch, caplog):
    """The list is written before anybody is told: one that is served now and gone at the next start helps nobody."""

    async def run():
        async with serving(_config(make_workspace("robot"))) as running:
            more = make_workspace("arm")
            workspaces = running.gateway.workspaces

            def full(*args, **options):
                raise OSError(28, "No space left on /var/lib/partcad")

            async with connected(running, running.token("admin")) as client:
                assert "result" in await client.call("server.workspace.add", {"name": "kept", "directory": more})
                for name in ("add", "remove"):
                    monkeypatch.setattr(workspaces, name, full)
                for method, params in (
                    ("server.workspace.add", {"name": "arm", "directory": more}),
                    ("server.workspace.remove", {"name": "kept"}),
                ):
                    error = (await client.call(method, params))["error"]
                    # Where it is kept is the log's to say.
                    assert error["message"] == "The list of workspaces could not be written"
                error = (await client.call("server.workspace.sync", {"name": "robot"}))["error"]
                assert "is a directory of the server's, and not a clone" in error["message"]

    asyncio.run(run())
    assert caplog.text.count("No space left on /var/lib/partcad") == 2


def test_an_answer_of_the_server_s_own_that_fails_says_nothing_of_the_machine(
    serving, connected, make_workspace, monkeypatch, caplog
):
    async def run():
        async with serving(_config(make_workspace("robot"))) as running:

            async def broken(*args):
                raise KeyError("/etc/partcad/secret")

            monkeypatch.setattr(running.gateway, "_own_method", broken)
            async with connected(running, running.token("admin")) as client:
                error = (await client.call("server.info"))["error"]
                assert error["message"] == "The server failed to answer; its log says why"

    asyncio.run(run())
    assert "'server.info' failed" in caplog.text and "/etc/partcad/secret" in caplog.text


def test_a_state_directory_that_cannot_be_written_is_not_ready(serving, make_workspace):
    async def run():
        async with serving(_config(make_workspace("robot"))) as running:
            assert running.gateway.not_ready() is None
            os.rename(running.gateway.config.server_dir, running.gateway.config.server_dir + ".gone")
            try:
                assert "No such file" in running.gateway.not_ready()
            finally:
                os.rename(running.gateway.config.server_dir + ".gone", running.gateway.config.server_dir)

    asyncio.run(run())


# ---- one process for every workspace


class Doors:
    """A method each call of which waits for the test, by the name it is given."""

    def __init__(self):
        self.entered = []
        self.open = {}
        self.threads = set()

    def __call__(self, session, params):
        self.threads.add(threading.current_thread())
        self.entered.append(params["as"])
        assert self.open.setdefault(params["as"], threading.Event()).wait(60)
        return params["as"]

    async def inside(self, name, seconds=30.0):
        deadline = time.monotonic() + seconds
        while name not in self.entered:
            if time.monotonic() > deadline:
                return False
            await asyncio.sleep(0.01)
        return True

    def let_go(self, *names):
        for name in names:
            self.open.setdefault(name, threading.Event()).set()


@pytest.fixture
def doors():
    made = Doors()
    yield made
    made.let_go(*made.entered)


def test_two_workspaces_are_served_at_once_by_one_process_and_one_in_turn(serving, connected, make_workspace, doors):
    """Specification 48, and 41 through a server."""

    async def run():
        one, two = make_workspace("one"), make_workspace("two")
        registry = {"info": doors, "test": lambda session, params: (os.getpid(), id(session))}
        async with serving(_config(one, two), registry) as running:
            token = running.token("editor")
            async with connected(running, token, "one") as a, connected(running, token, "one") as b:
                async with connected(running, token, "two") as c:
                    first = await a.ask("info", {"as": "a"})
                    assert await doors.inside("a")
                    second = await b.ask("info", {"as": "b"})
                    third = await c.ask("info", {"as": "c"})
                    # Another workspace's is served beside it, and the same one's after it.
                    assert await doors.inside("c") and not await doors.inside("b", 0.3)
                    doors.let_go("a", "b", "c")
                    for client, request, name in ((a, first, "a"), (b, second, "b"), (c, third, "c")):
                        assert (await client.answer(request))["result"] == name
                    served = [(await client.call("test"))["result"] for client in (a, b, c)]
            assert served == [[os.getpid(), served[0][1]]] * 3

    asyncio.run(run())


def test_health_and_a_new_connection_are_answered_while_everything_is_busy(serving, connected, make_workspace, doors):
    """Specifications 51 and 52: no request is served on the thread that listens."""

    async def run():
        roots = [make_workspace(name) for name in ("a", "b", "c")]
        async with serving(_config(*roots, limits={"requests": 2}), {"info": doors}) as running, _http() as http:
            token = running.token("viewer")
            async with connected(running, token, "a") as a, connected(running, token, "b") as b:
                await a.ask("info", {"as": "a"})
                await b.ask("info", {"as": "b"})
                assert await doors.inside("a") and await doors.inside("b")
                for path in ("/healthz", "/readyz"):
                    assert (await http.get(running.url + path)).status == 200
                async with connected(running, token, "c") as c:
                    assert (await c.call("server.info"))["result"]
                    assert (await c.call("rpc.discover"))["result"] == {"methods": []}
                    waiting = await c.ask("info", {"as": "c"})
                    assert not await doors.inside("c", 0.3)
                    status = running.gateway.daemon.status()["requests"]
                    assert status == {"running": 2, "waiting": 1}
                    doors.let_go("a", "c")
                    assert (await c.answer(waiting))["result"] == "c"
            assert threading.current_thread() not in doors.threads

    asyncio.run(run())


def test_who_is_calling_and_what_confines_them_are_the_connection_s(serving, connected, make_workspace):
    """Specification 50: two workspaces and two roles, in one process, at the same time."""
    from partcad_service_json_rpc.rpc.methods import build_registry

    real = build_registry()
    names = ("context.create", "list.objects", "package.load", "list.all", "comment.add", "render.inline")

    async def run():
        one, two = make_workspace("one"), make_workspace("two")
        async with serving(_config(one, two), {name: real[name] for name in names}) as running:
            viewer, editor = running.token("viewer"), running.token("editor")
            async with connected(running, viewer, "one") as a, connected(running, editor, "two") as b:
                mine = (await a.call("context.create", {"url": "file://" + one}))["result"]["context"]
                theirs = (await b.call("context.create", {"url": "file://" + two}))["result"]["context"]
                assert "error" not in await a.call("list.objects", {"context": mine, "kind": "parts"})
                # The name of another's context can be worked out by anybody, and is of no use.
                for client, context in ((a, theirs), (b, mine)):
                    refused = (await client.call("list.objects", {"context": context, "kind": "parts"}))["error"]
                    assert refused["message"] == "Unknown context: " + context
                # Nor can either name a path of the other's, whatever it is asked by.
                for client, root in ((a, two), (b, one)):
                    for method, params in (
                        ("context.create", {"url": "file://" + root}),
                        ("package.load", {"path": root}),
                        ("context.create", {"url": "file://" + os.path.dirname(root)}),
                    ):
                        answer = await client.call(method, params)
                        assert root not in json.dumps(answer.get("result")) and "error" in answer, (method, params)
                # And what a viewer may not, an editor beside them may.
                refused = (await a.call("comment.add", {"context": mine, "object": "x", "text": "t"}))["error"]
                assert refused["code"] == FORBIDDEN
                answered = await b.call("comment.add", {"context": theirs, "object": "x", "text": "t"})
                assert answered.get("error", {}).get("code") != FORBIDDEN
                # One who names no context is in their own workspace.
                for client, root in ((a, "//one"), (b, "//two")):
                    await client.call("package.load", {})
                    loaded = [event["params"]["root"] for event in client.events if event["method"] == "packageLoaded"]
                    assert loaded == [root]

    asyncio.run(run())


def test_a_workspace_inside_another_s_is_not_reached_through_it(serving, connected, make_workspace):
    """Two workspaces, one directory in the other: each has its own context of it, in its own turn."""
    from partcad_service_json_rpc.rpc.methods import build_registry

    real = build_registry()

    async def run():
        outer = make_workspace("outer")
        inner = make_workspace("outer/inner")
        for root in (outer, inner):
            with open(os.path.join(root, ".pcignore"), "w", encoding="utf-8"):
                pass
        registry = {name: real[name] for name in ("context.create", "list.objects")}
        async with serving(_config(outer, inner), registry) as running:
            token = running.token("viewer")
            async with connected(running, token, "outer") as a, connected(running, token, "inner") as b:
                through = (await a.call("context.create", {"url": "file://" + inner}))["result"]["context"]
                itself = (await b.call("context.create", {"url": "file://" + inner}))["result"]["context"]
                assert through != itself
                assert "error" in await b.call("list.objects", {"context": through, "kind": "parts"})
                turns = running.gateway.daemon.session.context_turns
                assert turns[through] != turns[itself]

    asyncio.run(run())


def test_the_context_used_longest_ago_is_let_go_and_loaded_again_when_it_is_asked_for(
    serving, connected, make_workspace
):
    """Specification 9: one process has the memory of every workspace in it."""
    from partcad_service_json_rpc.rpc.methods import build_registry

    real = build_registry()

    async def run():
        roots = [make_workspace(name) for name in ("a", "b", "c")]
        registry = {name: real[name] for name in ("context.create", "list.objects")}
        async with serving(_config(*roots, limits={"contexts": 2}), registry) as running:
            token = running.token("viewer")
            session = running.gateway.daemon.session
            async with (
                connected(running, token, "a") as a,
                connected(running, token, "b") as b,
                connected(running, token, "c") as c,
            ):
                made = [
                    (await client.call("context.create", {"url": "file://" + root}))["result"]["context"]
                    for client, root in zip((a, b, c), roots)
                ]
                # Let go of once its request is answered, not before.
                await until(lambda: set(session.contexts) == set(made[1:]))
                # Whoever still names it is answered, and it is another's turn to go.
                assert "error" not in await a.call("list.objects", {"context": made[0], "kind": "parts"})
                await until(lambda: set(session.contexts) == {made[0], made[2]})
                listed = (await a.call("server.workspace.list"))["result"]["workspaces"]
                assert {entry["name"]: entry["warm"] for entry in listed} == {"a": True, "b": False, "c": True}

    asyncio.run(run())


def test_a_server_is_not_stopped_from_afar(serving, connected, make_workspace):
    async def run():
        async with serving(_config(make_workspace("robot"))) as running, _http() as http:
            token = running.token("admin")
            async with connected(running, token, "robot") as client:
                for method in ("daemon.stop", "daemon.settings"):
                    refused = (await client.call(method, {"settings": []}))["error"]
                    assert refused["code"] == tunnel.USAGE_ERROR and "where it runs" in refused["message"]
                call = {"jsonrpc": "2.0", "id": 1, "method": "daemon.stop"}
                response = await http.post(running.url + "/v1/rpc/robot", json=call, headers=_bearer(token))
                assert (await response.json())["error"]["code"] == tunnel.USAGE_ERROR
                assert (await client.call("rpc.discover"))["result"]
            assert (await http.get(running.url + "/readyz")).status == 200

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


def test_what_a_client_may_set_is_what_the_configuration_says_now(serving, connected, make_workspace, state_dir):
    """A configuration read again holds for whoever is connected, and for what was loaded under the one before."""
    seen = []

    def look(session, params):
        seen.append(session.policy)

    async def run():
        root = make_workspace("robot")
        async with serving(_config(root), {"list.all": look}) as running:
            async with connected(running, running.token("viewer"), "robot") as client:
                await client.call("list.all")
                running.gateway.daemon.session.context_turns["old"] = "robot's"
                data = _config(root, clientConfig={"allow": ["country"]}, diagnostics={"listen": None})
                data["listen"] = [{"address": "127.0.0.1:0", "auth": ["token"]}]
                await running.gateway.reconfigure(from_data(data, state_dir))
                await client.call("list.all")
                deadline = time.monotonic() + 30
                while running.gateway.daemon.session.context_turns and time.monotonic() < deadline:
                    await asyncio.sleep(0.01)
                assert running.gateway.daemon.session.context_turns == {}

    asyncio.run(run())
    first, second = seen
    assert first.root == second.root and "country" in first.allow and len(first.allow) > 10
    assert second.allow == {"country"}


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
                await asyncio.to_thread(started.wait, 30)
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
            await until(lambda: "disconnect" in running.log.getvalue())
            call = {"jsonrpc": "2.0", "id": marker[:3], "method": "list.all", "params": {"secret": marker}}
            await http.post(running.url + "/v1/rpc/robot", json=call, headers=_bearer(token))
            await http.post(
                running.url + "/v1/rpc/robot", json=call, headers=_bearer("pc_%s_%s" % ("0" * 12, "A" * 32))
            )
            await until(lambda: "auth_failure" in running.log.getvalue())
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
    assert failed["code"] == tunnel.INTERNAL_ERROR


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
                await asyncio.to_thread(started.wait, 30)
                # The daemon's own cancellation.
                await client.send({"jsonrpc": "2.0", "method": "$/cancelRequest", "params": {"id": request}})
                assert (await client.answer(request))["error"]["code"] == tunnel.REQUEST_CANCELLED
                started.clear()
                await client.ask("list.all")
                await asyncio.to_thread(started.wait, 30)
            deadline = time.monotonic() + 30
            while len(running.lines("disconnect")) < 1 and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
            calls = [line for line in running.lines("call") if line["method"] == "list.all"]
            assert [line["outcome"] for line in calls] == ["cancelled", "cancelled"]

    asyncio.run(run())


def test_an_audit_log_takes_no_field_it_does_not_know(tmp_path):
    from partcad_service_json_rpc.server.audit import AuditLog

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
            # The server lets go of a connection once its own end of it is over, which is
            # after the client's close has returned: a client that comes back at once is
            # told to try later, as the one above was.
            await until(lambda: not running.gateway.connections)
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
            assert "partcad_server_connections 1" in text and "partcad_server_contexts 0" in text
            assert 'partcad_server_events_total{event="call",outcome="ok"} 1' in text
            assert "robot" not in text and "viewer" not in text
            # Not where a client is served, and not by another name.
            assert (await http.get(running.url + "/metrics")).status == 404
            response = await http.get(running.server.diagnostics + "/metrics", headers={"Host": "evil.example.com"})
            assert response.status == 403

    asyncio.run(run())


def test_stopping_finishes_what_is_served_and_takes_nothing_new(serving, connected, make_workspace):
    """Specification 10, in process: '/readyz', the request that runs, and the one that does not."""
    release, started = threading.Event(), threading.Event()

    def slow(session, params):
        started.set()
        release.wait(60)
        return "finished"

    async def run():
        root = make_workspace("robot")
        async with serving(_config(root, shutdown={"grace": 60}), {"list.all": slow}) as running, _http() as http:
            token = running.token("viewer")
            async with connected(running, token, "robot") as busy, connected(running, token, "robot") as idle:
                request = await busy.ask("list.all")
                await asyncio.to_thread(started.wait, 30)
                stopping = asyncio.ensure_future(running.server.stop())
                # Nothing is being done for this one, and it goes at once; told where that leaves it.
                assert (await idle.message())["method"] == "server.restarting"
                assert await idle.message() is None
                assert idle.ws.close_code == CLOSE_RESTARTING
                assert (await http.get(running.url + "/readyz")).status == 503
                assert (await http.get(running.url + "/healthz")).status == 200
                with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
                    async with connected(running, token, "robot"):
                        pass
                assert refused.value.status == 503
                assert (await busy.call("version"))["error"]["code"] == RESTARTING
                assert not stopping.done()
                release.set()
                assert (await busy.answer(request))["result"] == "finished"
                assert await busy.message() is None
            await asyncio.wait_for(stopping, 30)
            assert running.server.idle

    try:
        asyncio.run(run())
    finally:
        release.set()


def test_stopping_does_not_wait_past_its_grace(serving, connected, make_workspace, monkeypatch):
    release, started = threading.Event(), threading.Event()
    monkeypatch.setattr(server_module, "STOP_SECONDS", 0.5)

    def slow(session, params):
        started.set()
        release.wait(120)

    async def run():
        data = _config(make_workspace("robot"), shutdown={"grace": 0.5})
        async with serving(data, {"list.all": slow}) as running:
            async with connected(running, running.token("viewer"), "robot") as client:
                await client.ask("list.all")
                await asyncio.to_thread(started.wait, 30)
                await asyncio.wait_for(running.server.stop(), 60)
                # Told that it was not finished, by a code that says to ask somebody else (specification 89).
                assert (await client.message())["method"] == "server.restarting"
                assert (await client.message())["error"]["code"] == RESTARTING
                assert await client.message() is None
            # Which the process is told, so that it does not wait for it either.
            assert not running.server.idle

    try:
        asyncio.run(run())
    finally:
        release.set()


def test_the_methods_of_a_gateway_need_no_running_server(state_dir):
    """What is made at start-up does not touch a configuration it was only shown."""
    assert Gateway(from_data({}, state_dir)).info(from_data({}, state_dir).listen[0])["auth"] == [{"type": "token"}]
