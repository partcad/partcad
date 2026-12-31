#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a connection shows goes to the editor window it said it is in (#1150).

One daemon serves every window of its workspace, and each window's Digital Thread
listens on a port of its own; a connection says which with `viewer.port`, and the
shows of its requests go there. Through `Connection` and `Dispatch`, which every
transport serves with, and `partcad.viewer.show`, which every show ends in.
"""

import asyncio
import threading
import time

import pytest
from ide_harness import FakeIde

from partcad import viewer
from partcad_ide_client import client as ide_client
from partcad_ide_client import protocol
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import Dispatcher
from partcad_service_json_rpc.transport.connection import VIEWER_PORT_METHOD, Connection
from partcad_service_json_rpc.transport.dispatch import Dispatch
from partcad_utils import shows

TIMEOUT = 10.0


def _show(session, params):
    tree = protocol.make_node(b"glTF of " + params["name"].encode())
    return asyncio.run(viewer.show(None, tree, name=params["name"], package="//pkg"))


class Window:
    """A client in an editor window: a connection to the daemon, and what it was answered."""

    def __init__(self, session, dispatch):
        self.answers = {}
        self._lock = threading.Lock()
        self.connection = Connection(session, dispatch, self._write)

    def _write(self, message):
        if "id" in message:
            with self._lock:
                self.answers[message["id"]] = message

    def ask(self, request_id, method, **params):
        self.connection.take({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        deadline = time.monotonic() + TIMEOUT
        while time.monotonic() < deadline:
            with self._lock:
                if request_id in self.answers:
                    return self.answers[request_id]
            time.sleep(0.01)
        raise AssertionError("no answer to %r" % request_id)


@pytest.fixture
def daemon(monkeypatch):
    """A dispatch thread serving a method that shows, and the editor the daemon's own environment names."""
    own = FakeIde()
    monkeypatch.setenv("PARTCAD_IDE_PORT", str(own.port))
    ide_client.disconnect()
    session = Session()
    dispatch = Dispatch(Dispatcher({"inspect.thing": _show}), session)
    try:
        yield session, dispatch, own
    finally:
        dispatch.stop()
        ide_client.disconnect()
        own.close()


def _shown(ide):
    return [message["name"] for message in ide.received if message["type"] == protocol.MSG_SHOW]


def test_each_window_s_shows_land_in_that_window(daemon):
    session, dispatch, own = daemon
    first, second = FakeIde(), FakeIde()
    try:
        one, two = Window(session, dispatch), Window(session, dispatch)
        assert one.ask(1, VIEWER_PORT_METHOD, port=first.port)["result"] == {"port": first.port}
        assert two.ask(1, VIEWER_PORT_METHOD, port=second.port)["result"] == {"port": second.port}

        # Taking turns, so that the client's one connection moves between them.
        assert one.ask(2, "inspect.thing", name="a")["result"] is True
        assert two.ask(2, "inspect.thing", name="b")["result"] is True
        assert one.ask(3, "inspect.thing", name="c")["result"] is True

        assert _shown(first) == ["a", "c"]
        assert _shown(second) == ["b"]
        assert _shown(own) == []
    finally:
        first.close()
        second.close()


def test_a_connection_that_says_nothing_shows_where_the_daemon_s_environment_says(daemon):
    session, dispatch, own = daemon
    window = FakeIde()
    try:
        told, silent = Window(session, dispatch), Window(session, dispatch)
        told.ask(1, VIEWER_PORT_METHOD, port=window.port)
        silent.ask(1, "inspect.thing", name="from a shell")
        told.ask(2, "inspect.thing", name="from the window")

        assert _shown(own) == ["from a shell"]
        assert _shown(window) == ["from the window"]
    finally:
        window.close()


@pytest.mark.parametrize("said", [0, 65536, -1, "9137", True, None, 1.5])
def test_a_port_that_is_not_one_forgets_the_one_said_before(daemon, said):
    session, dispatch, own = daemon
    window = FakeIde()
    try:
        client = Window(session, dispatch)
        client.ask(1, VIEWER_PORT_METHOD, port=window.port)
        assert client.ask(2, VIEWER_PORT_METHOD, port=said)["result"] == {"port": None}
        client.ask(3, "inspect.thing", name="x")
        assert _shown(own) == ["x"] and _shown(window) == []
    finally:
        window.close()


def test_params_that_are_not_an_object_are_no_port():
    session = Session()
    dispatch = Dispatch(Dispatcher({}), session)
    try:
        client = Window(session, dispatch)
        client.connection.viewer_port = 1234
        assert client.ask(1, VIEWER_PORT_METHOD)["result"] == {"port": None}
        client.connection.take({"jsonrpc": "2.0", "id": 2, "method": VIEWER_PORT_METHOD, "params": [1234]})
        assert client.answers[2]["result"] == {"port": None}
    finally:
        dispatch.stop()


def test_the_port_is_the_request_s_only_while_it_is_served():
    assert shows.port() is None
    with shows.to_port(4321):
        assert shows.port() == 4321
        with shows.to_port(None):
            assert shows.port() == 4321
    assert shows.port() is None


def test_what_a_window_showed_last_keeps_the_camera_in_that_window_only(daemon):
    session, dispatch, _ = daemon
    first, second = FakeIde(), FakeIde()
    try:
        one, two = Window(session, dispatch), Window(session, dispatch)
        one.ask(1, VIEWER_PORT_METHOD, port=first.port)
        two.ask(1, VIEWER_PORT_METHOD, port=second.port)
        one.ask(2, "inspect.thing", name="same")
        two.ask(2, "inspect.thing", name="same")
        one.ask(3, "inspect.thing", name="same")
        # The second window's show is not on the first one's screen.
        assert [m["keepCamera"] for m in first.received if m["type"] == protocol.MSG_SHOW] == [False, True]
        assert [m["keepCamera"] for m in second.received if m["type"] == protocol.MSG_SHOW] == [False]
    finally:
        first.close()
        second.close()
