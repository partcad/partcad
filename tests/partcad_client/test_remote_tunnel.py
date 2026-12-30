#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The two tunnels a remote is reached by, and what a user is told where one cannot be (`partcad_client.remote.tunnel`).

The server here answers what the test says, which a PartCAD server never would; `test_remote_link.py` has a real one.
"""

import asyncio
import contextlib
import socket
import ssl
import sys

import pytest
from aiohttp import web

from partcad_client.client import RemoteError
from partcad_client.remote import cache, status, tunnel
from partcad_client.remote.config import parse
from partcad_client.remote.credentials import Credential
from partcad_utils.server_protocol import (
    CLOSE_CREDENTIAL_EXPIRED,
    CLOSE_RESTARTING,
    PROTOCOL,
    PROTOCOL_HEADER,
    WORKSPACE_ROOT_HEADER,
)

ANA = Credential("t" * 40)


def farm(port, **more):
    return parse("farm", {"url": "http://127.0.0.1:%d" % port, "workspace": "robot", **more})


@contextlib.asynccontextmanager
async def answering(**routes):
    """An HTTP server with a handler for each of `info` and `connect`; the port it is on."""
    app = web.Application()
    for name, path in (("info", "/v1/info"), ("connect", "/v1/connect/robot")):
        if name in routes:
            app.router.add_get(path, routes[name])
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        yield runner.addresses[0][1]
    finally:
        await runner.cleanup()


def says(status_=200, headers=None, **body):
    async def handler(request):
        return web.json_response(body, status=status_, headers=headers)

    return handler


# ---- a server that does not take the connection


@pytest.mark.parametrize(
    "answered, why, kind",
    [
        (says(401), "'pc remote login farm' takes another", tunnel.NotLoggedIn),
        (says(403), "'serverNames' in its configuration", RemoteError),
        (says(404), "There is no workspace 'robot' for you.*'pc remote status farm' lists", RemoteError),
        (says(429, {"Retry-After": "60"}), "too many wrong credentials from here.* for 60 s$", RemoteError),
        (says(429), "answers nobody of this address for a while$", RemoteError),
        (says(503, {"Retry-After": "5"}), r"cannot serve .*\(503\), try again in 5 s", tunnel.Unavailable),
        (says(502), r"\(502\); its log says why", tunnel.Unavailable),
        (says(302), "answered 302, which is not a PartCAD server's answer", RemoteError),
    ],
    ids=["401", "403", "404", "429-60", "429", "503", "502", "302"],
)
def test_an_answer_that_is_no_connection_says_what_to_do(answered, why, kind):
    async def run():
        async with answering(connect=answered) as port:
            with pytest.raises(kind, match=why) as refused:
                await tunnel.WebSocketTunnel.open(farm(port), "", "robot", ANA)
            assert type(refused.value) is kind and ANA.token not in str(refused.value)

    asyncio.run(run())


@pytest.mark.parametrize(
    "info, theirs",
    [
        (says(protocol={"minimum": 7, "maximum": 9}), "it speaks 7 to 9"),
        (says(protocol={"minimum": 7, "maximum": 7}), "it speaks 7,"),
        # One that does not say, or says it in the answer itself.
        (says(500), "it speaks another"),
    ],
    ids=["range", "one", "unsaid"],
)
def test_a_server_of_another_protocol_is_told_which_it_speaks(info, theirs):
    async def run():
        async with answering(connect=says(426), info=info) as port:
            with pytest.raises(RemoteError, match=theirs) as refused:
                await tunnel.WebSocketTunnel.open(farm(port), "", "robot", ANA)
            assert "and this PartCAD %s" % PROTOCOL in str(refused.value)

    asyncio.run(run())


def test_what_takes_the_connection_and_is_no_partcad_server_is_not_talked_to():
    async def connect(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for _ in ws:
            pytest.fail("it was sent something")
        return ws

    async def run():
        async with answering(connect=connect) as port:
            with pytest.raises(RemoteError, match="another service's"):
                await tunnel.WebSocketTunnel.open(farm(port), "", "robot", ANA)

    asyncio.run(run())


def test_nobody_there_is_said_with_what_was_not_done(monkeypatch):
    async def run():
        with socket.create_server(("127.0.0.1", 0)) as silent:
            port = silent.getsockname()[1]
            monkeypatch.setattr(tunnel, "CONNECT_SECONDS", 0.2)
            with pytest.raises(tunnel.Unavailable, match="did not answer in time.*Nothing was run"):
                await tunnel.WebSocketTunnel.open(farm(port), "", "robot", ANA)
            with pytest.raises(tunnel.Unavailable, match="cannot be reached"):
                # Bound, and not listened on: nobody else can have it meanwhile.
                with socket.socket() as held:
                    held.bind(("127.0.0.1", 0))
                    await tunnel.info(farm(held.getsockname()[1]))
        with pytest.raises(RemoteError, match="does not say which workspace"):
            await tunnel.open_tunnel(parse("farm", {"url": "http://127.0.0.1:1"}), "")

    asyncio.run(run())


def test_how_one_logs_in_is_asked_of_a_partcad_server_alone():
    async def run():
        async with answering(info=says(server="partcad", auth=[])) as port:
            assert (await tunnel.info(farm(port)))["auth"] == []
        async with answering(info=says(server="nginx")) as port:
            with pytest.raises(RemoteError, match="not a PartCAD server's answer"):
                await tunnel.info(farm(port))
        async with answering(info=says(503)) as port:
            with pytest.raises(tunnel.Unavailable):
                await tunnel.info(farm(port))

    asyncio.run(run())


def test_a_certificate_that_is_not_trusted_is_told_from_a_server_that_is_not_there(tmp_path):
    remote = parse("farm", {"url": "https://cad.example.com", "workspace": "robot"})
    said = tunnel.unreachable(remote, ssl.SSLCertVerificationError("self-signed certificate"))
    assert "is not trusted here" in str(said) and "'caFile'" in str(said)
    # Not something that passes, and so nothing to try again.
    assert not isinstance(said, tunnel.Unavailable)
    assert isinstance(tunnel.unreachable(remote, OSError("no route")), tunnel.Unavailable)
    # What it is shown, and what it is held to, are files of this user's.
    broken = tmp_path / "broken.pem"
    broken.write_text("not a certificate", encoding="utf-8")
    for names in (
        {"caFile": str(broken)},
        {"caFile": str(tmp_path / "none.pem")},
        {"auth": {"type": "mtls", "certFile": str(broken), "keyFile": str(broken)}},
    ):
        wrong = parse("farm", {"url": "https://cad.example.com", "workspace": "robot", **names})
        with pytest.raises(RemoteError, match="A certificate the remote 'farm' names cannot be used"):
            tunnel.ssl_context(wrong)
    assert tunnel.ssl_context(farm(1)) is None


# ---- one that took it


@pytest.mark.parametrize(
    "code, why",
    [
        (CLOSE_CREDENTIAL_EXPIRED, "'pc remote login farm'"),
        (CLOSE_RESTARTING, "the server is restarting"),
        (1001, "the server is stopping"),
        (1006, "the connection was lost"),
        (4999, "closed with code 4999"),
    ],
)
def test_a_connection_that_was_closed_says_why(code, why):
    async def connect(request):
        ws = web.WebSocketResponse()
        ws.headers.update({PROTOCOL_HEADER: str(PROTOCOL), WORKSPACE_ROOT_HEADER: "/srv/a%20b"})
        await ws.prepare(request)
        await ws.send_bytes(b"first")
        assert (await ws.receive()).data == b"asked"
        if code == 1006:
            request.transport.abort()
        else:
            await ws.close(code=code)
        return ws

    async def run():
        async with answering(connect=connect) as port:
            opened = await tunnel.WebSocketTunnel.open(farm(port), "", "robot", ANA)
            try:
                assert opened.root == "/srv/a b" and not opened.runs_out
                assert await opened.receive() == b"first"
                await opened.send(b"asked")
                assert await opened.receive() is None
                assert why in opened.why_closed and opened.restarting is (code == CLOSE_RESTARTING)
            finally:
                await opened.close()

    asyncio.run(run())


# ---- over ssh


@pytest.fixture
def host(monkeypatch):
    """An `ssh` that runs a script of the test's instead, whatever host it is told; what it was told."""
    told = []

    def runs(script):
        def argv(remote, batch=False):
            told.append((remote.name, batch))
            return [sys.executable, "-c", script]

        monkeypatch.setattr(tunnel, "ssh_argv", argv)
        return told

    return runs


OVER_SSH = parse("farm", {"url": "ssh://ana@farm/srv/robot"})

ECHO = "import sys\nwhile data := sys.stdin.buffer.read1(65536):\n sys.stdout.buffer.write(data)\n sys.stdout.flush()\n"


def test_a_service_over_ssh_is_talked_to_until_its_input_ends(host):
    told = host(ECHO)

    async def run():
        opened = await tunnel.open_tunnel(OVER_SSH, "", batch=True)
        assert (opened.root, opened.version, opened.runs_out) == ("/srv/robot", None, False)
        await opened.send(b"hello")
        assert await opened.receive() == b"hello"
        await opened.close()
        assert await opened.receive() is None and opened.why_closed == "the service on the host ended with status 0"

    asyncio.run(run())
    assert told == [("farm", True)]


@pytest.mark.parametrize(
    "status_, why",
    [
        (255, "ssh could not connect, and says why above"),
        (127, "'partcad-json-rpc' is not on the host's PATH: say where it is with 'service'"),
        (3, "the service on the host ended with status 3"),
    ],
)
def test_an_ssh_that_ended_says_what_its_status_means(host, status_, why):
    host("import sys; sys.exit(%d)" % status_)

    async def run():
        opened = await tunnel.open_tunnel(OVER_SSH, "")
        assert await opened.receive() is None
        await opened.close()
        assert opened.why_closed == why

    asyncio.run(run())


def test_an_ssh_that_does_not_end_is_ended(host, monkeypatch):
    host("import time; print('up', flush=True); time.sleep(600)")
    real = asyncio.wait_for
    monkeypatch.setattr(tunnel.asyncio, "wait_for", lambda what, seconds: real(what, 0.1))

    async def run():
        opened = await tunnel.open_tunnel(OVER_SSH, "")
        assert (await opened.receive()).startswith(b"up")
        await opened.close()
        assert opened._process.returncode not in (None, 0)

    asyncio.run(run())


def test_a_machine_with_no_ssh_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(tunnel, "ssh_argv", lambda remote, batch=False: [str(tmp_path / "ssh")])
    with pytest.raises(RemoteError, match="over SSH, and 'ssh' could not be run"):
        asyncio.run(tunnel.open_tunnel(OVER_SSH, ""))


# ---- what `pc remote status` says of either

SERVICE = """
import sys
from partcad_utils.framing import read_message, write_message

out = sys.stdout.buffer
while (message := read_message(sys.stdin.buffer)) is not None:
    # What it says beside is passed over.
    write_message(out, {"jsonrpc": "2.0", "method": "log", "params": {}})
    write_message(out, {"jsonrpc": "2.0", "id": message["id"], %s})
"""


def test_a_service_over_ssh_is_reported_with_no_server_to_ask(host, monkeypatch):
    # Whoever runs a script here finds this checkout.
    monkeypatch.setenv("PYTHONPATH", next(path for path in sys.path if path.endswith("src")))
    host(SERVICE % '"result": {"partcad": "0.1.0"}')
    lines, warnings = status.report(OVER_SSH, "")
    assert "workspace:  /srv/robot" in lines and "serves:     by 'ssh', with no server there" in lines
    assert any(line.startswith("version:    0.1.0 there") for line in lines)
    assert ["older than this one" in warning for warning in warnings] == [True]
    # It keeps its cache where it keeps it: there is nobody to say so.
    assert cache.of(OVER_SSH, "") is None

    host(SERVICE % '"error": {"code": 1, "message": "no such thing"}')
    with pytest.raises(RemoteError, match="The remote 'farm' answered: no such thing"):
        status.report(OVER_SSH, "")
    host("import sys; sys.stdin.buffer.read(1); sys.exit(255)")
    with pytest.raises(RemoteError, match="went away before it answered: .*"):
        status.report(OVER_SSH, "")


def test_a_release_is_older_than_another_and_what_is_none_is_not():
    assert status.older("0.10.9", "0.10.10") and not status.older("0.10.10", "0.10.9")
    assert not status.older(None, "0.10.9") and not status.older("devel", "0.10.9")


def test_what_reading_a_cache_takes_is_said_by_its_cloud(monkeypatch):
    from partcad_utils import cache_place

    amazon = cache_place.told_by_a_server({"url": "s3://acme/cache"})
    monkeypatch.setattr(cache.importlib.util, "find_spec", lambda name: None)
    said = " ".join(cache.advice(amazon))
    assert "AWS_PROFILE" in said and "pip install 'partcad[aws]'" in said
    said = " ".join(cache.advice(cache_place.told_by_a_server({"url": "gs://acme/cache"})))
    assert "gcloud" in said and "AWS" not in said and "pip" not in said
