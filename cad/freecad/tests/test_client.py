#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The JSON-RPC client, driven over in-memory streams."""

import io
import json
import os
from typing import cast

import pytest
from partcad_freecad.client import JsonRpcClient, ServiceError
from partcad_freecad.framing import read_message, write_message


def _stream(*messages):
    stream = io.BytesIO()
    for message in messages:
        write_message(stream, message)
    stream.seek(0)
    return stream


def _requests(stream):
    stream.seek(0)
    out = []
    while True:
        message = read_message(stream)
        if message is None:
            return out
        out.append(message)


def test_call_returns_the_result():
    outgoing = io.BytesIO()
    client = JsonRpcClient(_stream({"jsonrpc": "2.0", "id": 1, "result": {"loaded": True}}), outgoing)

    assert client.call("ensure_loaded", {"path": "/w"}) == {"loaded": True}
    assert _requests(outgoing) == [{"jsonrpc": "2.0", "id": 1, "method": "ensure_loaded", "params": {"path": "/w"}}]


def test_missing_params_are_sent_as_an_empty_object():
    outgoing = io.BytesIO()
    client = JsonRpcClient(_stream({"jsonrpc": "2.0", "id": 1, "result": None}), outgoing)

    client.call("info")

    assert _requests(outgoing)[0]["params"] == {}


def test_notifications_are_forwarded_until_the_response():
    events = []
    client = JsonRpcClient(
        _stream(
            {"jsonrpc": "2.0", "method": "info", "params": "loading"},
            {"jsonrpc": "2.0", "method": "items", "params": {"name": "//"}},
            {"jsonrpc": "2.0", "id": 1, "result": None},
        ),
        io.BytesIO(),
    )

    client.call("list.all", {"name": "//"}, on_event=lambda method, params: events.append((method, params)))

    assert events == [("info", "loading"), ("items", {"name": "//"})]


def test_a_response_to_another_request_is_ignored():
    client = JsonRpcClient(
        _stream(
            {"jsonrpc": "2.0", "id": 99, "result": "stale"},
            {"jsonrpc": "2.0", "id": 1, "result": "mine"},
        ),
        io.BytesIO(),
    )

    assert client.call("info") == "mine"


def test_error_responses_raise_with_the_code():
    client = JsonRpcClient(
        _stream({"jsonrpc": "2.0", "id": 1, "error": {"code": -32002, "message": "Unknown context"}}),
        io.BytesIO(),
    )

    with pytest.raises(ServiceError) as caught:
        client.call("list.all")

    assert caught.value.code == -32002
    assert "Unknown context" in str(caught.value)


def test_a_closed_connection_is_reported():
    client = JsonRpcClient(io.BytesIO(), io.BytesIO())

    with pytest.raises(RuntimeError, match="closed the connection"):
        client.call("info")


def test_request_ids_increment():
    outgoing = io.BytesIO()
    client = JsonRpcClient(
        _stream({"jsonrpc": "2.0", "id": 1, "result": None}, {"jsonrpc": "2.0", "id": 2, "result": None}),
        outgoing,
    )

    client.call("info")
    client.call("info")

    assert [request["id"] for request in _requests(outgoing)] == [1, 2]


def test_close_is_idempotent():
    closed = []
    client = JsonRpcClient(io.BytesIO(), io.BytesIO(), closer=lambda: closed.append(True))

    client.close()
    client.close()

    assert closed == [True]


def test_a_failing_closer_does_not_propagate():
    def closer():
        raise OSError("already gone")

    JsonRpcClient(io.BytesIO(), io.BytesIO(), closer=closer).close()


def test_params_are_serialized_as_json():
    outgoing = io.BytesIO()
    client = JsonRpcClient(_stream({"jsonrpc": "2.0", "id": 1, "result": None}), outgoing)

    client.call("export.part", {"package": "//", "name": "cube", "params": {"width": 2.5}})

    body = _requests(outgoing)[0]
    assert json.loads(json.dumps(body))["params"]["params"] == {"width": 2.5}


# ---------------------------------------------------------------------------
# Who answered on the daemon's socket, asked of the kernel before anything is
# sent: the workbench's copy of `partcad_utils.workspace.peer_uid`.
# ---------------------------------------------------------------------------

_unix_only = pytest.mark.skipif(not hasattr(__import__("socket"), "AF_UNIX"), reason="AF_UNIX sockets")


@_unix_only
def test_the_peer_of_a_socket_this_process_made_is_this_user():
    import os
    import socket

    from partcad_freecad import client

    one, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        assert client._peer_uid(one) == os.geteuid()
    finally:
        one.close()
        other.close()


def test_a_peer_the_platform_cannot_name_is_none(monkeypatch):
    import socket

    from partcad_freecad import client

    class Unanswering:
        def getsockopt(self, *args):
            raise OSError("not supported")

    assert client._peer_uid(cast(socket.socket, Unanswering())) is None
    monkeypatch.delattr(socket, "SO_PEERCRED", raising=False)
    monkeypatch.setattr(client.sys, "platform", "sunos5")
    assert client._peer_uid(cast(socket.socket, Unanswering())) is None


@_unix_only
def test_a_daemon_another_user_runs_is_refused(monkeypatch):
    import os
    import shutil
    import socket
    import tempfile

    from partcad_freecad import client

    directory = tempfile.mkdtemp(prefix="pcf", dir="/tmp")
    path = os.path.join(directory, "socket")
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    server.listen(4)
    try:
        client._connect_endpoint(path).close()  # this user's
        monkeypatch.setattr(client, "_peer_uid", lambda sock: os.geteuid() + 1)
        with pytest.raises(RuntimeError, match="runs as user %d" % (os.geteuid() + 1)):
            client._connect_endpoint(path)
        # Nor one whose user cannot be told.
        monkeypatch.setattr(client, "_peer_uid", lambda sock: None)
        with pytest.raises(RuntimeError, match="cannot tell which user"):
            client._connect_endpoint(path)
    finally:
        server.close()
        shutil.rmtree(directory, ignore_errors=True)


# ---- a workspace a PartCAD server serves


@pytest.fixture
def installed(tmp_path):
    """An installation whose `pc` is a script: `partcad-json-rpc` beside it, and what it was run with."""
    if os.name == "nt":
        pytest.skip("the stand-in for 'pc' is a shell script")

    def install(script):
        pc = tmp_path / "pc"
        pc.write_text('#!/bin/sh\necho "$@" > %s\n%s\n' % (tmp_path / "asked", script), encoding="utf-8")
        pc.chmod(0o755)
        return str(tmp_path / "partcad-json-rpc")

    return install


def test_pc_says_whether_a_server_serves_the_workspace(installed, tmp_path):
    from partcad_freecad import client

    executable = installed("""echo '{"endpoint": "/state/remote-farm.socket", "userConfig": {"offline": true}}'""")
    extra = ["--internal-state-dir", "/data/pc"]
    said = client.ask_pc(executable, str(tmp_path), extra)
    assert said == {"endpoint": "/state/remote-farm.socket", "userConfig": {"offline": True}}
    said = (tmp_path / "asked").read_text(encoding="utf-8")
    assert said.split() == ["--no-ansi", *extra, "daemon", "start", "--only-remote", "--json"]
    assert client.remote_name("/state/remote-farm.socket") == "farm"
    assert client.remote_name("\\\\.\\pipe\\partcad-0-1-remote-my-remote-farm") == "my-remote-farm"
    # What it printed can have a credential in it, and is not repeated.
    with pytest.raises(RuntimeError, match="did not say") as refused:
        client.ask_pc(installed("echo hunter2"))
    assert "hunter2" not in str(refused.value)
    # A 'pc' from before there were remotes does not know the option.
    assert client.ask_pc(installed("echo 'No such option' >&2; exit 2")) == {}
    # An installation with no 'pc' has no remotes either.
    assert client.ask_pc(str(tmp_path / "elsewhere" / "partcad-json-rpc")) == {}


def test_a_server_that_cannot_be_used_is_not_replaced_by_this_machine(installed, monkeypatch):
    """A service of this machine's would answer from this machine's files, and nothing would say so."""
    from partcad_freecad import client

    def never(*args):
        raise AssertionError("a service of this machine was started")

    monkeypatch.setattr(client, "start_daemon", never)
    monkeypatch.setattr(client, "_connect_stdio", never)
    executable = installed("echo \"Error: the remote 'farm' cannot be reached\" >&2; exit 1")
    with pytest.raises(RuntimeError, match="'farm' cannot be reached"):
        client.connect(executable)
    # Nor where it said how to reach it and that went away.
    with pytest.raises(OSError):
        client.connect(installed("""echo '{"endpoint": "/nowhere/remote-farm.socket"}'"""))


def test_a_session_begins_with_what_pc_resolved_for_the_workspace(installed, tmp_path, monkeypatch):
    """A daemon reads none of a workspace's own files (specification 88 of docs/design/server.md)."""
    from partcad_freecad import client
    from partcad_freecad.service import PartCadService

    sent = []

    class Connection:
        remote = None

        def call(self, method, params, on_event=None):
            sent.append((method, params))

    monkeypatch.setattr(client, "_connect_here", lambda *args: Connection())
    heard = []
    answer = """echo '{"endpoint": null, "userConfig": {"offline": true}, "notice": "a server serves this"}'"""
    service = PartCadService(installed(answer), str(tmp_path), log=lambda level, message: heard.append(message))
    service.ensure_loaded()
    service.call("list.all", {"name": "//"})
    assert sent == [
        ("ensure_loaded", {"path": str(tmp_path), "userConfig": {"offline": True}}),
        ("list.all", {"name": "//"}),
    ]
    assert heard == ["a server serves this"]
