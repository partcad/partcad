#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The forwarder as the process it is, whoever starts it, and a client whose server says nothing or has gone.

`test_remote_link.py` has what is carried; here is how one is started, what it says of itself, and how it ends.
"""

import asyncio
import contextlib
import json
import os
import signal
import socket
import sys
import threading

import pytest
from gateway_harness import served_beside

from partcad_client import client as pc_client
from partcad_client import daemon
from partcad_client.client import RemoteError
from partcad_client.remote import connect, credentials, forwarder, line
from partcad_client.remote.config import parse
from partcad_utils.framing import read_message, write_message
from partcad_utils.workspace import EndpointError, prepare_user_dir, workspace_dir


@pytest.fixture
def here(state_dir, monkeypatch):
    """This machine's end: a home with the remote `farm` in it, and a workspace; `here.farm(url)` says where that is."""

    class Here:
        home = os.path.join(state_dir, "u")
        state = os.path.join(state_dir, "c")
        root = os.path.join(state_dir, "u", "robot")

        def farm(self, url, token=None):
            path = os.path.join(self.home, ".partcad", "config.yaml")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"remotes": {"farm": {"url": url, "workspace": "robot"}}}, f)
            remote = parse("farm", {"url": url, "workspace": "robot"})
            if token is not None:
                credentials.save(self.state, remote, credentials.Credential(token))
            return remote

    os.makedirs(Here.root)
    os.makedirs(Here.state)
    with open(os.path.join(Here.root, "partcad.yaml"), "w", encoding="utf-8") as f:
        f.write("name: //robot\n")
    for name in [name for name in os.environ if name.startswith("PC_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", Here.home)
    return Here()


@pytest.fixture
def farm(state_dir, make_workspace):
    """A server beside, whose `list.all` answers once it is let."""
    let = threading.Event()

    def waits(session, params):
        assert let.wait(60)
        return "listed"

    data = {
        "workspaces": {"list": [{"name": "robot", "directory": make_workspace("robot")}]},
        "roles": {"administrator": ["*"]},
        "shutdown": {"grace": 0.2},
    }
    registry = {"list.all": waits, "info": lambda session, params: "served"}
    with served_beside(os.path.join(state_dir, "srv"), data, registry) as running:
        running.let = let
        yield running
        let.set()


# ---- the process: `pc remote forward`


@pytest.fixture
def run(tmp_path, here):
    """Be the forwarder of `farm`: its status. `run.said()` is what it has said by then.

    Its standard output is a file for as long as it runs, and no longer: it leads the descriptor elsewhere behind the
    one line it says, and between two phases of a test that descriptor is pytest's own.
    """
    path = tmp_path / "said"
    # As whoever starts one leaves it.
    prepare_user_dir(here.state)
    os.makedirs(workspace_dir(here.root, here.state), mode=0o700)

    def be():
        with open(path, "w", encoding="utf-8") as f, contextlib.redirect_stdout(f):
            return forwarder.run("farm", here.root, here.state)

    be.said = lambda: path.read_text(encoding="utf-8") if path.exists() else ""
    return be


def _once(condition):
    """Wait on a thread for what somebody else does."""
    waited = threading.Event()
    for _ in range(3000):
        if condition():
            return
        waited.wait(0.02)
    raise AssertionError("it did not happen")


def test_a_forwarder_says_one_line_and_serves_until_it_is_told_to_stop(farm, here, run):
    here.farm(farm.url, farm.token("ana"))
    endpoint = daemon.forwarder_endpoint("farm", here.root, here.state)
    answers, failed = [], []

    def use():
        try:
            _once(run.said)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as wrong:
                # Something else that found the socket: its connection ends, and no other's does.
                wrong.settimeout(60)
                wrong.connect(endpoint)
                wrong.sendall(b"GET / HTTP/1.1\r\n\r\n")
                assert wrong.recv(1) == b""
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as endless:
                endless.settimeout(60)
                endless.connect(endpoint)
                with pytest.raises(OSError):
                    while True:
                        endless.sendall(b"x" * 65536)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(60)
                connection.connect(endpoint)
                stream = connection.makefile("rwb")
                write_message(stream, {"jsonrpc": "2.0", "id": 1, "method": "info", "params": {}})
                answers.append(read_message(stream)["result"])
                stream.close()
            # Its connection to the server goes with it.
            _once(lambda: not farm.gateway.tunnels)
        except BaseException as e:  # pylint: disable=broad-except
            failed.append(e)
        finally:
            _once(lambda: daemon.stop_forwarder(endpoint) or not os.path.exists(endpoint))

    using = threading.Thread(target=use, daemon=True)
    using.start()
    assert run() == 0, run.said()
    using.join(60)
    assert failed == [] and answers == ["served"]
    assert run.said() == json.dumps(forwarder.READY) + "\n" and not os.path.exists(endpoint)


def test_a_forwarder_that_cannot_reach_its_server_says_why_and_serves_nobody(farm, here, run):
    here.farm(farm.url)
    assert run() == 1
    said = json.loads(run.said())
    assert "pc remote login farm" in said and daemon.live_forwarders(here.state) == []


def test_a_forwarder_ends_with_ctrl_c_and_leaves_no_socket(farm, here, run):
    here.farm(farm.url, farm.token("ana"))
    endpoint = daemon.forwarder_endpoint("farm", here.root, here.state)

    def interrupt():
        _once(run.said)
        if "ready" in run.said():
            # It is still at it, then, and takes this.
            os.kill(os.getpid(), signal.SIGINT)

    threading.Thread(target=interrupt, daemon=True).start()
    assert run() == 0, run.said()
    assert not os.path.exists(endpoint)


# ---- whoever starts it


@pytest.mark.parametrize(
    "script, why",
    [
        ("print('\"Not logged in\\\\nto it\"')", "^Not logged in\nto it$"),
        # Not even JSON: what a `pc` that did not get as far as being one says.
        ("print('Illegal instruction')", "^Illegal instruction$"),
        ("import sys; sys.exit('no module named partcad_cli')", "did not start:\nno module named partcad_cli$"),
    ],
    ids=["reason", "not-json", "log"],
)
def test_one_that_does_not_start_is_an_error_that_says_what_it_said(here, monkeypatch, script, why):
    monkeypatch.setattr(forwarder, "_pc", lambda: [sys.executable, "-c", script])
    with pytest.raises(RemoteError, match=why):
        forwarder.start(here.farm("http://127.0.0.1:1"), here.root, here.state)


def test_one_that_another_was_quicker_than_is_no_error(here, monkeypatch):
    """Two commands at once start two, and one of them finds the other's socket: both have an endpoint that works."""
    remote = here.farm("http://127.0.0.1:1")
    endpoint = daemon.forwarder_endpoint("farm", here.root, here.state)
    listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

    def quicker():
        listening.bind(endpoint)
        listening.listen(4)
        return [sys.executable, "-c", "print('\"another forwarder serves this workspace\"')"]

    monkeypatch.setattr(forwarder, "_pc", quicker)
    with listening:
        # Its directory is there before it is run.
        assert forwarder.start(remote, here.root, here.state) == endpoint
        monkeypatch.setattr(forwarder, "_pc", lambda: pytest.fail("there is one already"))
        assert forwarder.start(remote, here.root, here.state) == endpoint


def test_a_name_too_long_for_a_socket_is_said_before_anything_is_started(here, monkeypatch):
    monkeypatch.setattr(forwarder, "_pc", lambda: pytest.fail("it cannot listen"))
    remote = here.farm("http://127.0.0.1:1")._replace(name="f" * 100)
    with pytest.raises(EndpointError, match="give the remote a shorter name"):
        forwarder.start(remote, here.root, here.state)


def test_a_bundle_runs_its_own_pc(monkeypatch):
    assert forwarder._pc() == [sys.executable, "-m", "partcad_cli.click.command"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    [program] = forwarder._pc()
    assert os.path.dirname(program) == os.path.dirname(os.path.realpath(sys.executable))
    assert os.path.basename(program) == "pc"


def test_one_that_said_it_stopped_is_not_found_again_and_takes_nothing_from_the_next(farm, here):
    """`pc daemon stop` and `pc daemon start` at once: the second is not handed the endpoint of the first."""
    remote = here.farm(farm.url, farm.token("ana"))
    endpoint = forwarder.start(remote, here.root, here.state)
    for _ in range(3):
        assert daemon.stop_forwarder(endpoint)
        assert not os.path.exists(endpoint)
        assert forwarder.start(remote, here.root, here.state) == endpoint
    # The ones before have ended by now, or do while this is looked at.
    _once(lambda: len(farm.gateway.tunnels) == 0)
    assert daemon.live_forwarders(here.state) == [endpoint] and daemon.stop_forwarder(endpoint)


# ---- a client whose server says nothing, or has gone


def test_a_server_that_says_nothing_is_given_up_on_and_named(farm, here, caplog):
    client = connect(here.farm(farm.url, farm.token("ana")), here.root, here.state)
    try:
        client._settimeout(0.2)
        with pytest.raises(pc_client.DaemonStalled, match="stopped responding"):
            client.call("list.all", {})
        # Where to look is on that machine, and there is no daemon here to stop.
        said = caplog.text
        assert "farm (%s)" % farm.url in said and "PC_DAEMON_IDLE_TIMEOUT" in said and "pc daemon stop" not in said
    finally:
        client.close()
        # Asked twice, the second has nothing to do.
        client.close()


def test_a_server_that_went_between_two_requests_is_said_to_have_gone(farm, here, monkeypatch):
    # Another is looked for, as long as the server said and this much longer: there is none.
    monkeypatch.setattr(line, "BEYOND_SECONDS", 0.1)
    monkeypatch.setattr(line, "AGAIN_SECONDS", 0.05)
    client = connect(here.farm(farm.url, farm.token("ana")), here.root, here.state)
    try:
        assert client.call("info", {}) == "served"
        asyncio.run_coroutine_threadsafe(farm.server.stop(), farm.loop).result(60)
        with pytest.raises((pc_client.DaemonGone, pc_client.DaemonError)) as gone:
            client.call("info", {})
        assert "farm" in str(gone.value)
        # That request was answered, and the connection is over a moment later.
        _once(lambda: client._stream.why_closed)
        with pytest.raises(pc_client.DaemonGone) as gone:
            client.call("info", {})
        assert "before 'info' was asked of it" in str(gone.value) and "reason:" in str(gone.value)
    finally:
        client.close()
