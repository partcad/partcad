#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for the DaemonClient (request/response + notification delivery)."""

import io
import logging
import os
import pathlib
import select
import shutil
import socket
import tempfile
import threading
import time
import types

import pytest

from partcad_client import client as client_module
from partcad_client.client import DaemonClient, DaemonError, DaemonStalled
from partcad_service_json_rpc.core import events
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError
from partcad_service_json_rpc.transport import dispatch as dispatching
from partcad_service_json_rpc.transport.socket_server import SocketServer
from partcad_utils import staging, timeouts
from partcad_utils.framing import read_message, write_message

if not hasattr(socket, "AF_UNIX"):
    pytest.skip("AF_UNIX not available on this platform", allow_module_level=True)


@pytest.fixture
def socket_dir():
    """A directory short enough to hold an AF_UNIX socket path.

    ``sun_path`` is a fixed-size field -- 104 bytes on macOS, 108 on Linux --
    and pytest's ``tmp_path`` spends most of that before the socket name is
    appended: on macOS it sits under
    ``/private/var/folders/<hash>/T/pytest-of-<user>/pytest-<n>/<test-name><n>/``,
    where a descriptive test name alone pushes a bind past the limit and fails
    with "AF_UNIX path too long". ``/tmp`` keeps the prefix to a few characters,
    which is also what a real daemon socket looks like (it lives under
    ``~/.partcad/workspaces/<hash>/``).

    Defined per-module rather than in a conftest: this package and ``partcad``
    both have a ``tests`` package, so two ``tests.conftest`` modules collide
    when a single pytest run collects both.
    """
    path = tempfile.mkdtemp(prefix="pcs", dir="/tmp")
    try:
        yield pathlib.Path(path)
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _wait_until_listening(path, timeout=5.0):
    """Block until the server at ``path`` accepts connections.

    ``serve_unix()`` creates the socket *file* at bind() and only accepts after
    listen(), so waiting for the file to exist returns too early and the next
    connect is refused - a race a loaded CI runner loses (ECONNREFUSED on both
    Linux and macOS). Probing with a real connect is the only signal that means
    "ready".
    """
    deadline = time.monotonic() + timeout
    while True:
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.connect(path)
            return
        except (ConnectionRefusedError, FileNotFoundError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)
        finally:
            probe.close()


def _serve(socket_dir, registry):
    path = str(socket_dir / "socket")
    server = SocketServer(Session(), registry)
    threading.Thread(target=server.serve_unix, args=(path,), daemon=True).start()
    # Wait until the server is *accepting*, not merely until the socket file
    # exists: serve_unix() binds -- which creates the file -- and only then
    # calls listen(), so a client that connects in between gets ECONNREFUSED.
    _wait_until_listening(path)
    return server, path


def _client(path):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(path)
    stream = sock.makefile("rwb")
    return DaemonClient(stream, stream, closer=lambda: (stream.close(), sock.close()))


def test_client_call_returns_result(socket_dir):
    server, path = _serve(socket_dir, {"ping": lambda s, p: {"echo": p}})
    try:
        client = _client(path)
        assert client.call("ping", {"x": 1}) == {"echo": {"x": 1}}
        client.close()
    finally:
        server.stop()


def test_client_delivers_notifications_before_result(socket_dir):
    def go(session, params):
        session.emitter.emit(events.INFO, "working")
        session.emitter.emit(events.ITEMS, {"name": "//"})
        return "done"

    server, path = _serve(socket_dir, {"go": go})
    try:
        seen = []
        client = _client(path)
        result = client.call("go", {}, on_event=lambda m, p: seen.append((m, p)))
        assert result == "done"
        assert seen == [(events.INFO, "working"), (events.ITEMS, {"name": "//"})]
        client.close()
    finally:
        server.stop()


def test_client_raises_daemon_error_on_error_response(socket_dir):
    server, path = _serve(socket_dir, {})  # rpc.discover exists; "nope" does not
    try:
        client = _client(path)
        with pytest.raises(DaemonError):
            client.call("nope")
        client.close()
    finally:
        server.stop()


def _stalling_client(path, timeout):
    """A client bounded like the real socket one: a timeout on the socket."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(path)
    sock.settimeout(timeout)
    stream = sock.makefile("rwb")
    return DaemonClient(
        stream,
        stream,
        closer=lambda: (stream.close(), sock.close()),
        timeout=timeout,
        endpoint=path,
    )


def test_client_gives_up_on_a_service_that_stops_answering(socket_dir):
    """A handler that never returns must not hold the client forever.

    Regression: 'pc qual test' deadlocked inside the daemon, and because the client
    waited on the response with no bound, the CLI sat in 'framing.read_message'
    until CI's own watchdog killed the job 40 minutes later.
    """
    release = threading.Event()

    def wedged(session, params):
        release.wait(30)  # bounded so a failure here cannot hang the suite
        return "eventually"

    server, path = _serve(socket_dir, {"wedged": wedged})
    try:
        client = _stalling_client(path, 0.5)
        started = time.monotonic()
        with pytest.raises(DaemonStalled) as caught:
            client.call("wedged")
        waited = time.monotonic() - started
        assert waited < 15, "gave up after %.1fs, which is not the bound it was given" % waited
        # Says what stopped and what it was doing, so the report is actionable
        # without the caller already knowing which command it was running.
        assert "stopped responding" in str(caught.value)
        assert "wedged" in str(caught.value)
        client.close()
    finally:
        release.set()
        server.stop()


def test_the_stall_report_names_where_to_look(socket_dir, caplog):
    """The loud half: the endpoint, the logs and the pid reach the log."""
    release = threading.Event()
    (socket_dir / "pid").write_text("4242", encoding="utf-8")

    server, path = _serve(socket_dir, {"wedged": lambda s, p: release.wait(30)})
    try:
        client = _stalling_client(path, 0.5)
        with caplog.at_level(logging.ERROR, logger="partcad_client.client"):
            with pytest.raises(DaemonStalled):
                client.call("wedged")
        report = "\n".join(r.getMessage() for r in caplog.records)
        assert path in report
        assert str(socket_dir) in report
        assert "4242" in report
        assert "PC_DAEMON_IDLE_TIMEOUT" in report
        client.close()
    finally:
        release.set()
        server.stop()


def test_a_long_but_talkative_call_is_not_cut_off(socket_dir):
    """The bound is on silence, not on how long the operation takes.

    A recursive render runs for minutes and streams an event per action while
    it does. Every one of those pushes the deadline out, or the bound would be
    a limit on how much work a command may do.
    """

    # An event every half second against a bound of two: seconds of room between
    # any two of them on a busy runner, and still a bound shorter than the call.
    def slow(session, params):
        for _ in range(6):
            time.sleep(0.5)
            session.emitter.emit(events.INFO, "still here")
        return "done"

    server, path = _serve(socket_dir, {"slow": slow})
    try:
        client = _stalling_client(path, 2.0)  # shorter than the whole call, 3s
        seen = []
        assert client.call("slow", {}, on_event=lambda m, p: seen.append(m)) == "done"
        assert len(seen) == 6
        client.close()
    finally:
        server.stop()


def test_no_bound_is_applied_when_the_timeout_is_disabled(socket_dir, monkeypatch):
    monkeypatch.setenv("PC_DAEMON_IDLE_TIMEOUT", "0")
    assert client_module.idle_timeout() == 0.0


@pytest.mark.parametrize("setting", ["0", "-1", "-0.5", "inf", "1e309"])
def test_turning_the_bound_off_leaves_the_socket_blocking(socket_dir, monkeypatch, setting):
    """ "No bound" has to mean waiting, not failing instantly or not connecting.

    'settimeout(0)' does not make a socket wait forever, it makes it
    non-blocking, and the first read then fails with BlockingIOError -- which is
    not the TimeoutError a stall is reported from, so it would have escaped
    'call' as an unhandled error on every request. The others never reach a
    socket at all: 'settimeout()' raises ValueError on a negative number and
    OverflowError on an infinite one, from inside the connect that 'connect()'
    wraps in a bare except, so the client would have silently stopped using the
    daemon and spawned a one-shot stdio service per command instead.
    """
    monkeypatch.setenv("PC_DAEMON_IDLE_TIMEOUT", setting)
    assert client_module.idle_timeout() == 0.0

    # The service holds its answer back until released, so that the call has to
    # *wait* for one. Answering straight away would not prove anything: the
    # answer can be sitting in the socket buffer by the time 'read_message'
    # first reads, and a read that never has to wait cannot tell a blocking
    # socket from a non-blocking one.
    arrived = threading.Event()
    release = threading.Event()

    def slow_ping(session, params):
        arrived.set()
        release.wait(30)
        return "pong"

    server, path = _serve(socket_dir, {"ping": slow_ping})
    try:
        # The real connector, given the endpoint: the socket it builds is what
        # this is about, and finding or starting a daemon is not.
        client = client_module._open_endpoint(path)

        answer = []

        def call_it():
            try:
                answer.append(client.call("ping"))
            except BaseException as e:  # noqa: BLE001 - reported by the assertion below
                answer.append(e)

        caller = threading.Thread(target=call_it, daemon=True)
        caller.start()
        assert arrived.wait(10), "the service never received the request"
        caller.join(timeout=0.5)
        assert caller.is_alive(), "the call did not wait for an answer: %r" % (answer,)

        release.set()
        caller.join(timeout=30)
        assert answer == ["pong"]
        client.close()
    finally:
        release.set()
        server.stop()


@pytest.mark.parametrize("setting", [None, "", "   "])
def test_the_default_bound_applies_when_nothing_is_set(socket_dir, monkeypatch, setting):
    """The branch every command that does not set the variable goes through.

    Blank is treated as unset rather than as a value, unlike the 'PC_*' flags
    'partcad_utils.booleans' reads, where an empty value deliberately turns one
    off. There is no "off" for a bound -- 0 says that -- so there is nothing for
    a blank to mean but "no answer given".
    """
    if setting is None:
        monkeypatch.delenv("PC_DAEMON_IDLE_TIMEOUT", raising=False)
    else:
        monkeypatch.setenv("PC_DAEMON_IDLE_TIMEOUT", setting)
    assert client_module.idle_timeout() == client_module.DEFAULT_IDLE_TIMEOUT


def test_the_default_bound_is_used_when_the_setting_is_not_a_number(socket_dir, monkeypatch):
    monkeypatch.setenv("PC_DAEMON_IDLE_TIMEOUT", "soon")
    assert client_module.idle_timeout() == client_module.DEFAULT_IDLE_TIMEOUT


def test_the_bound_can_be_set_from_the_environment(socket_dir, monkeypatch):
    monkeypatch.setenv("PC_DAEMON_IDLE_TIMEOUT", "12.5")
    assert client_module.idle_timeout() == 12.5


def test_a_stalled_stdio_service_is_interrupted_rather_than_waited_on():
    """The other half of the bound, for a channel that takes no timeout.

    The stdio service is reached over pipes, which cannot carry a timeout the
    way a socket can, so a watchdog ends the read instead. It is allowed to be
    this blunt only because that service is a child of this process and serves
    nobody else.
    """
    read_fd, write_fd = os.pipe()
    read_stream = os.fdopen(read_fd, "rb")
    killed = threading.Event()

    def interrupt():
        killed.set()
        os.close(write_fd)  # what 'proc.kill()' amounts to for the read

    client = DaemonClient(
        read_stream,
        io.BytesIO(),
        timeout=0.2,
        endpoint="stdio, pid 4242",
        interrupt=interrupt,
    )
    try:
        started = time.monotonic()
        with pytest.raises(DaemonStalled) as caught:
            client.call("wedged")
        assert time.monotonic() - started < 15
        assert killed.is_set(), "the watchdog never interrupted the read"
        # Not reported as the service closing the connection: it did not, this
        # client closed it, and saying otherwise sends the reader looking for a
        # crash that never happened.
        assert "stopped responding" in str(caught.value)
    finally:
        read_stream.close()


# ---- building an assembly in two phases -------------------------------------
#
# The client's half of 'partcad_utils.staging': a service that answers "not yet
# -- build these first" is answered in kind, and only an answer it cannot act on
# reaches the caller. Driven against the real socket server with a registry of
# stand-in handlers, so what is exercised is the exchange rather than a mock.


def _retry(items):
    """What an operation raises when sub-assemblies have to be built first."""
    return JsonRpcError(staging.RETRY_LATER, staging.error_message(items), staging.error_data(items))


def _staging_registry(needs: dict):
    """A registry where each assembly names what has to be built before it.

    'needs' maps an assembly's name to the names it places. Asking for one
    before those are built raises the retry error; 'assembly.instantiate' is
    what marks one built, and every request made is recorded in order.
    """
    built = set()
    calls = []

    def instantiate(session, params):
        calls.append((staging.INSTANTIATE_METHOD, params))
        pending = [{"package": "//", "name": name} for name in needs.get(params["name"], []) if name not in built]
        if pending:
            raise _retry(pending)
        built.add(params["name"])
        return {"assembly": params["name"], "instantiated": True}

    def inspect(session, params):
        calls.append(("inspect.assembly", params))
        pending = [{"package": "//", "name": name} for name in needs.get(params["name"], []) if name not in built]
        if pending:
            raise _retry(pending)
        return {"shown": params["name"]}

    return {staging.INSTANTIATE_METHOD: instantiate, "inspect.assembly": inspect}, calls


def test_client_builds_the_subassemblies_the_service_asks_for_first(socket_dir):
    registry, calls = _staging_registry({"top": ["unit"]})
    server, path = _serve(socket_dir, registry)
    try:
        client = _client(path)
        assert client.call("inspect.assembly", {"package": "//", "name": "top"}) == {"shown": "top"}
        client.close()
    finally:
        server.stop()

    assert [method for method, _ in calls] == [
        "inspect.assembly",  # refused: 'unit' is not built
        staging.INSTANTIATE_METHOD,  # 'unit', built and left there
        "inspect.assembly",  # asked again, and answered
    ]
    # The result of a staging request stays on the service: this end asked for
    # the cache entry, not for the geometry.
    assert calls[1][1] == {
        "package": "//",
        "name": "unit",
        staging.KIND: staging.KIND_ASSEMBLY,
        staging.CACHE_ONLY: True,
    }


def test_client_builds_a_nested_tree_one_assembly_at_a_time(socket_dir):
    """A staging request is an assembly request, so it can be refused in its turn."""
    registry, calls = _staging_registry({"top": ["mid"], "mid": ["leaf"]})
    server, path = _serve(socket_dir, registry)
    try:
        client = _client(path)
        assert client.call("inspect.assembly", {"package": "//", "name": "top"}) == {"shown": "top"}
        client.close()
    finally:
        server.stop()

    assert [(method, params["name"]) for method, params in calls] == [
        ("inspect.assembly", "top"),
        (staging.INSTANTIATE_METHOD, "mid"),  # refused in its turn
        (staging.INSTANTIATE_METHOD, "leaf"),
        (staging.INSTANTIATE_METHOD, "mid"),  # now that 'leaf' is there
        ("inspect.assembly", "top"),
    ]


def test_client_builds_a_shared_subassembly_once(socket_dir):
    """Two branches over one assembly are one build, not two."""
    registry, calls = _staging_registry({"top": ["left", "right"], "left": ["shared"], "right": ["shared"]})
    server, path = _serve(socket_dir, registry)
    try:
        client = _client(path)
        assert client.call("inspect.assembly", {"package": "//", "name": "top"}) == {"shown": "top"}
        client.close()
    finally:
        server.stop()

    staged = [params["name"] for method, params in calls if method == staging.INSTANTIATE_METHOD]
    assert staged.count("shared") == 1


def test_the_context_travels_with_a_staging_request(socket_dir):
    """A warm service serves several contexts; the wrong one is another workspace."""
    registry, calls = _staging_registry({"top": ["unit"]})
    server, path = _serve(socket_dir, registry)
    try:
        client = _client(path)
        client.call("inspect.assembly", {"package": "//", "name": "top", "context": "ctx-7"})
        client.close()
    finally:
        server.stop()

    assert calls[1][1]["context"] == "ctx-7"


def test_a_scene_is_asked_for_as_a_scene(socket_dir):
    """What the service named is what it is asked for, kind included."""
    staged = []

    def instantiate(session, params):
        staged.append(params)
        return {"instantiated": True}

    def inspect(session, params):
        if staged:
            return {"shown": params["name"]}
        raise _retry([{"package": "//", "name": "bench", staging.KIND: "scene"}])

    server, path = _serve(socket_dir, {"inspect.scene": inspect, staging.INSTANTIATE_METHOD: instantiate})
    try:
        client = _client(path)
        client.call("inspect.scene", {"package": "//", "name": "bench_alias"})
        client.close()
    finally:
        server.stop()

    assert staged[0][staging.KIND] == "scene"


def test_a_service_that_asks_for_the_same_thing_twice_is_reported(socket_dir):
    """The loop guard: an unbuildable sub-assembly ends the command, not the client."""

    def never_satisfied(session, params):
        raise _retry([{"package": "//", "name": "unit"}])

    server, path = _serve(
        socket_dir,
        {"inspect.assembly": never_satisfied, staging.INSTANTIATE_METHOD: lambda s, p: {"instantiated": True}},
    )
    try:
        client = _client(path)
        with pytest.raises(DaemonError) as caught:
            client.call("inspect.assembly", {"package": "//", "name": "top"})
        # Says what actually happened, rather than repeating the service's
        # "build these first" -- which is exactly what this end just did.
        assert "asked again" in str(caught.value)
        assert "//:unit" in str(caught.value)
        client.close()
    finally:
        server.stop()


def test_an_ordinary_error_is_not_mistaken_for_a_staging_request(socket_dir):
    server, path = _serve(socket_dir, {"boom": lambda s, p: (_ for _ in ()).throw(JsonRpcError(-32002, "no such"))})
    try:
        client = _client(path)
        with pytest.raises(DaemonError):
            client.call("boom")
        client.close()
    finally:
        server.stop()


# ---- an assembly's declared timeout -----------------------------------------
#
# The client's half of 'partcad_utils.timeouts': while the service works on an
# assembly that declares 'timeout:', it says so, and the client waits that long
# instead of its default. Driven against the real socket server, with the
# markers emitted the way the daemon's log hook emits them.


# How long these tests' client waits for a word from the service, and the windows
# around it. The service's first word is a thread switch and a socket write away,
# which a busy runner can delay by tenths of a second - and a wait of 0.3s is what
# a parallel run broke on, the window's opening arriving after the client had
# given up (see "bound a duration tightly" in 'CLAUDE.md'). So the wait has
# seconds in it, a quiet spell that must outlast it does so by a second, and a
# window that must outlast both does so by seconds again.
DEFAULT_WAIT = 2.0
QUIET = 3.0  # longer than DEFAULT_WAIT: only an open window lets the client sit it out
LONG_WINDOW = 10.0  # longer than QUIET, by more than a busy runner adds to it
STALL_WINDOW = 5.0  # longer than DEFAULT_WAIT, so that the window is what runs out


def _windowed_client(path, timeout):
    """'_stalling_client', with the bound applied to the socket as it moves."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(path)
    sock.settimeout(timeout)
    stream = sock.makefile("rwb")
    return DaemonClient(
        stream,
        stream,
        closer=lambda: (stream.close(), sock.close()),
        timeout=timeout,
        endpoint=path,
        settimeout=lambda seconds: sock.settimeout(seconds if seconds > 0 else None),
    )


def _window(session, kind, seconds, item="slow"):
    session.emitter.emit("log", timeouts.event(kind, seconds, "//pkg", item))


def test_a_declared_timeout_outlasts_the_default(socket_dir):
    """Quiet for longer than the default, inside a window that allows it."""

    def slow(session, params):
        _window(session, timeouts.START, LONG_WINDOW)
        time.sleep(QUIET)
        _window(session, timeouts.END, LONG_WINDOW)
        return "built"

    server, path = _serve(socket_dir, {"slow": slow})
    try:
        client = _windowed_client(path, DEFAULT_WAIT)
        assert client.call("slow") == "built"
        client.close()
    finally:
        server.stop()


def test_a_closed_window_puts_the_default_back(socket_dir):
    # A window far longer than the default, so that "gave up on the default"
    # and "waited out the window" are ten seconds apart rather than a few: the
    # bound below sits between them with room for a busy runner.
    window = 15.0
    release = threading.Event()

    def slow_then_wedged(session, params):
        _window(session, timeouts.START, window)
        _window(session, timeouts.END, window)
        release.wait(30)
        return "eventually"

    server, path = _serve(socket_dir, {"slow": slow_then_wedged})
    try:
        client = _windowed_client(path, DEFAULT_WAIT)
        started = time.monotonic()
        with pytest.raises(DaemonStalled):
            client.call("slow")
        assert time.monotonic() - started < window - 5, "waited for a window that had closed"
        client.close()
    finally:
        release.set()
        server.stop()


def test_a_declared_timeout_never_shortens_the_wait(socket_dir):
    """The bound is one for the connection; the default still holds beside it."""

    def quick_declared(session, params):
        _window(session, timeouts.START, 0.05)
        time.sleep(0.5)
        _window(session, timeouts.END, 0.05)
        return "built"

    server, path = _serve(socket_dir, {"quick": quick_declared})
    try:
        client = _windowed_client(path, DEFAULT_WAIT)
        assert client.call("quick") == "built"
        client.close()
    finally:
        server.stop()


def test_the_stall_report_names_the_declaration(socket_dir):
    """A wait longer than the configured one says whose it was."""
    release = threading.Event()

    def wedged_inside(session, params):
        _window(session, timeouts.START, STALL_WINDOW, item="tower")
        release.wait(30)
        return "eventually"

    server, path = _serve(socket_dir, {"wedged": wedged_inside})
    try:
        client = _windowed_client(path, DEFAULT_WAIT)
        with pytest.raises(DaemonStalled) as caught:
            client.call("wedged")
        assert "'timeout: 5'" in str(caught.value)
        assert "//pkg:tower" in str(caught.value)
        client.close()
    finally:
        release.set()
        server.stop()


def test_a_sandbox_install_is_waited_for_and_pip_s_own_error_arrives(socket_dir):
    """Quiet for longer than the default while pip works, and what pip said is what the caller reads.

    The daemon side of this is 'runtime_python.INSTALL_WINDOW_SECONDS'. Before
    it, a slow first install ended in "the PartCAD service stopped responding"
    while the service was still installing, before pip had said anything.
    """
    reason = "installing build123d==0.11.1 in /sandbox"
    pip_said = "Error in [pip install build123d==0.11.1]: Failed to resolve 'files.pythonhosted.org'"

    def installs(session, params):
        session.emitter.emit("log", timeouts.event(timeouts.START, LONG_WINDOW, "3.11", "build123d", reason))
        time.sleep(QUIET)
        session.emitter.emit("log", {"kind": "log", "levelno": logging.ERROR, "message": pip_said})
        session.emitter.emit("log", timeouts.event(timeouts.END, LONG_WINDOW, "3.11", "build123d", reason))
        return "failed to convert"

    server, path = _serve(socket_dir, {"convert": installs})
    try:
        client = _windowed_client(path, DEFAULT_WAIT)
        seen = []
        assert client.call("convert", on_event=lambda method, params: seen.append(params)) == "failed to convert"
        assert pip_said in [event.get("message") for event in seen]
        client.close()
    finally:
        server.stop()


def test_the_stall_report_names_what_the_service_was_doing(socket_dir):
    """An install that outlasts even its own window is named, rather than called a declaration."""
    release = threading.Event()
    reason = "installing build123d==0.11.1 in /sandbox"

    def wedged_install(session, params):
        session.emitter.emit("log", timeouts.event(timeouts.START, STALL_WINDOW, "3.11", "build123d", reason))
        release.wait(30)
        return "eventually"

    server, path = _serve(socket_dir, {"wedged": wedged_install})
    try:
        client = _windowed_client(path, DEFAULT_WAIT)
        with pytest.raises(DaemonStalled) as caught:
            client.call("wedged")
        assert "That is how long the service allows for %s." % reason in str(caught.value)
        assert "'timeout:" not in str(caught.value)
        client.close()
    finally:
        release.set()
        server.stop()


def test_a_window_does_not_outlive_its_request(socket_dir):
    """One left open by a request that ended must not stretch the next."""
    release = threading.Event()

    def opens(session, params):
        _window(session, timeouts.START, 30.0)
        return "left open"

    def wedged(session, params):
        release.wait(30)
        return "eventually"

    server, path = _serve(socket_dir, {"opens": opens, "wedged": wedged})
    try:
        client = _windowed_client(path, DEFAULT_WAIT)
        assert client.call("opens") == "left open"
        started = time.monotonic()
        with pytest.raises(DaemonStalled):
            client.call("wedged")
        assert time.monotonic() - started < 10
        client.close()
    finally:
        release.set()
        server.stop()


# Longer than anything 'ahead' does here.
TIMEOUT_AHEAD = 30


@pytest.mark.parametrize("declares", [True, False])
def test_a_client_waits_for_the_command_ahead_of_it_as_long_as_that_ones_own_would(socket_dir, monkeypatch, declares):
    """Behind one that is silent in a window it opened, and behind one that opens none and goes on talking."""
    # A sign of life arrives well within the wait, whatever a busy runner adds to it.
    monkeypatch.setattr(dispatching, "PULSE_EVERY", 0.05)
    running, queued = threading.Event(), threading.Event()
    joined = dispatching.Queue.joined

    def tells(queue, job):
        joined(queue, job)
        if job.request["method"] == "quick":
            queued.set()

    monkeypatch.setattr(dispatching.Queue, "joined", tells)

    def slow(session, params):
        if declares:
            _window(session, timeouts.START, LONG_WINDOW)
        running.set()
        # It goes on for QUIET from when the other one is behind it, however late a busy runner gets that one there.
        assert queued.wait(TIMEOUT_AHEAD)
        for _ in range(12):
            time.sleep(QUIET / 12)
            if not declares:
                session.emitter.emit("log", {"kind": "log", "levelno": logging.INFO, "message": "still at it"})
        return "built"

    def quick(session, params):
        return "quick"

    server, path = _serve(socket_dir, {"slow": slow, "quick": quick})
    try:
        client = _windowed_client(path, DEFAULT_WAIT)
        first = threading.Thread(target=lambda: _client(path).call("slow"), daemon=True)
        first.start()
        assert running.wait(TIMEOUT_AHEAD)
        started = time.monotonic()
        assert client.call("quick") == "quick"
        # It did wait, and for longer than it would have on its own.
        assert time.monotonic() - started > DEFAULT_WAIT
        client.close()
        first.join(TIMEOUT_AHEAD)
    finally:
        server.stop()


def test_a_client_gives_up_on_a_service_that_is_stuck_with_another_command(socket_dir):
    """One that says nothing and declared nothing: its own client would have given up as well."""
    running, release = threading.Event(), threading.Event()

    def stuck(session, params):
        running.set()
        release.wait(TIMEOUT_AHEAD)

    server, path = _serve(socket_dir, {"stuck": stuck, "quick": lambda s, p: "quick"})
    try:
        client = _windowed_client(path, DEFAULT_WAIT)
        threading.Thread(target=lambda: _client(path).call("stuck"), daemon=True).start()
        assert running.wait(TIMEOUT_AHEAD)
        with pytest.raises(DaemonStalled) as caught:
            client.call("quick")
        # And it says what stopping the service would do, which is to somebody else.
        assert "It was running another command" in str(caught.value)
        assert "ends the command that is running as well" in client._where_to_look()
        client.close()
    finally:
        release.set()
        server.stop()


def test_waiting_behind_another_command_lengthens_no_wait_of_its_own():
    """However short a wait was asked for: only what the command ahead declares lengthens it."""
    client = DaemonClient(io.BytesIO(), io.BytesIO(), timeout=0.5)
    client._observe("log", timeouts.event(timeouts.START, dispatching.BEHIND, None, None, timeouts.AHEAD))
    assert client._timeout == 0.5 and client._behind()
    client._observe("log", timeouts.event(timeouts.START, 900.0, None, None, timeouts.AHEAD))
    assert client._timeout == 900.0


def test_overlapping_windows_wait_for_the_longest_open_one():
    client = DaemonClient(io.BytesIO(), io.BytesIO(), timeout=300.0)
    applied = []
    client._settimeout = applied.append

    for kind, seconds, item in [
        (timeouts.START, 900.0, "a"),
        (timeouts.START, 1800.0, "b"),
        (timeouts.END, 1800.0, "b"),
        (timeouts.END, 900.0, "a"),
    ]:
        client._observe("log", timeouts.event(kind, seconds, "//pkg", item))

    assert applied == [900.0, 1800.0, 900.0, 300.0]


def test_no_bound_stays_no_bound():
    """PC_DAEMON_IDLE_TIMEOUT=0 asked to wait forever; a declaration is not longer."""
    client = DaemonClient(io.BytesIO(), io.BytesIO(), timeout=0)
    client._observe("log", timeouts.event(timeouts.START, 900.0, "//pkg", "a"))
    assert client._timeout == 0


def test_only_timeout_markers_move_the_bound():
    client = DaemonClient(io.BytesIO(), io.BytesIO(), timeout=300.0)
    client._observe("log", {"kind": "action_start", "op": "Assembly", "package": "//pkg", "item": "a"})
    client._observe("log", {"kind": timeouts.START, "seconds": "soon", "package": "//pkg", "item": "a"})
    client._observe("info", timeouts.event(timeouts.START, 900.0, "//pkg", "a"))
    assert client._timeout == 300.0


# ---------------------------------------------------------------------------
# Who answered. The path was checked before connecting, but in a state
# directory others can write to an entry can be renamed between that check and
# the connection; the kernel's answer about the connection itself cannot be.
# ---------------------------------------------------------------------------


def _listening(socket_dir):
    """A socket something listens on, and nothing serves: enough to connect to."""
    path = str(socket_dir / "socket")
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    server.listen(4)
    return server, path


def test_a_daemon_of_this_user_s_is_connected_to(socket_dir):
    server, path = _listening(socket_dir)
    try:
        client_module._open_socket(path).close()
    finally:
        server.close()


def test_a_daemon_another_user_runs_is_refused_before_anything_is_sent(socket_dir, monkeypatch):
    from partcad_utils import workspace
    from partcad_utils.workspace import EndpointError

    monkeypatch.setattr(workspace, "peer_uid", lambda sock: os.geteuid() + 1)
    server, path = _listening(socket_dir)
    try:
        with pytest.raises(EndpointError, match="runs as user %d, not as this user" % (os.geteuid() + 1)):
            client_module._open_socket(path)
        # Nothing was sent: the connection was closed without a byte on it.
        peer, _ = server.accept()
        peer.settimeout(5)
        assert peer.recv(1) == b""
        peer.close()
    finally:
        server.close()


def test_a_daemon_whose_user_cannot_be_told_is_refused(socket_dir, monkeypatch):
    from partcad_utils import workspace
    from partcad_utils.workspace import EndpointError

    monkeypatch.setattr(workspace, "peer_uid", lambda sock: None)
    server, path = _listening(socket_dir)
    try:
        with pytest.raises(EndpointError, match="cannot tell which user runs the PartCAD daemon"):
            client_module._open_socket(path)
    finally:
        server.close()


def test_verify_endpoint_has_nothing_to_check_without_af_unix(monkeypatch):
    """Windows' Python has no AF_UNIX: what `pc daemon start` prints there is a pipe, and there is nothing to ask."""
    monkeypatch.delattr(socket, "AF_UNIX")
    client_module.verify_endpoint("/run/partcad/socket")


def test_connect_runs_a_one_shot_service_rather_than_talk_to_someone_else_s_daemon(monkeypatch, caplog):
    from partcad_utils.workspace import EndpointError

    def refused(cwd, extra_args, state_dir):
        raise EndpointError("the PartCAD daemon at /x runs as user 4242, not as this user")

    monkeypatch.setattr(client_module, "_connect_daemon", refused)
    monkeypatch.setattr(client_module, "_connect_stdio", lambda cwd, extra_args: "one-shot")
    with caplog.at_level(logging.WARNING, logger="partcad_client.client"):
        assert client_module.connect(extra_args=["--internal-state-dir", "/s"]) == "one-shot"
    assert "runs as user 4242" in caplog.text


def test_verify_endpoint_refuses_another_user_s_daemon(socket_dir, monkeypatch):
    from partcad_utils import workspace
    from partcad_utils.workspace import EndpointError

    server, path = _listening(socket_dir)
    try:
        client_module.verify_endpoint(path)  # this user's
        monkeypatch.setattr(workspace, "peer_uid", lambda sock: os.geteuid() + 1)
        with pytest.raises(EndpointError):
            client_module.verify_endpoint(path)
    finally:
        server.close()


def test_verify_endpoint_leaves_what_it_cannot_check_to_the_caller(socket_dir):
    # A named pipe has no peer to ask about; a socket nobody takes the
    # connection on is the caller's to find out about.
    client_module.verify_endpoint("\\\\.\\pipe\\partcad-0123456789abcdef")
    client_module.verify_endpoint(str(socket_dir / "nothing-here"))


def test_ctrl_c_tells_the_service_to_stop_what_it_was_doing(socket_dir):
    """Q7: Ctrl-C left the service projecting for minutes, writing the drawing after 'Aborted'.

    The service found out the client had gone only at its next write, which a
    silent sandbox does not make: the client now says so, with '$/cancelRequest'.
    """
    from partcad_utils import interruption

    stopped = threading.Event()

    def slow(session, params):
        interruption.current().register(stopped.set)
        session.emitter.emit(events.INFO, "projecting")
        stopped.wait(30)
        return "written for nobody"

    server, path = _serve(socket_dir, {"slow": slow})
    try:
        client = _client(path)

        def ctrl_c(method, params):
            raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            client.call("slow", {}, on_event=ctrl_c)
        assert stopped.wait(10), "the service was not told"
        client.close()
    finally:
        server.stop()


def test_the_client_cancels_with_the_notification_the_service_reads():
    from partcad_client import client
    from partcad_service_json_rpc.core import cancellation

    assert client.CANCEL_METHOD == cancellation.CANCEL_METHOD


def test_a_service_that_closes_the_connection_before_it_answers_is_said_in_a_sentence(socket_dir):
    """R2: the client of an answer the service dropped got a traceback, "the PartCAD service closed the connection"."""
    from partcad_client.client import DaemonGone

    path = str(socket_dir / "socket")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    listener.listen(1)

    def accept_and_close():
        conn, _ = listener.accept()
        conn.recv(65536)
        conn.close()

    threading.Thread(target=accept_and_close, daemon=True).start()
    client = _client(path)
    try:
        with pytest.raises(DaemonGone) as gone:
            client.call("cae.export", {})
    finally:
        client.close()
        listener.close()
    said = str(gone.value)
    assert said.startswith(
        "The PartCAD service closed the connection before it answered 'cae.export'; its log says why."
    )
    assert "PC_DAEMON_IDLE_TIMEOUT" not in said


def test_the_cli_says_a_closed_connection_in_one_line(monkeypatch):
    """A ClickException - one line, exit 1 - rather than the traceback a RuntimeError made."""
    import click

    from partcad_cli.click import service

    class Gone:
        def call(self, *args, **kwargs):
            raise client_module.DaemonGone("The PartCAD service closed the connection before it answered 'x'.")

        def close(self):
            pass

    monkeypatch.setattr(service._client, "connect", lambda *args, **kwargs: Gone())

    with pytest.raises(click.ClickException) as said:
        service.run(None, "x", {})

    assert said.value.message == "The PartCAD service closed the connection before it answered 'x'."


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP"])
def test_pc_ended_by_a_signal_tells_the_service_first_and_ends_by_it(socket_dir, name):
    """R4: only Ctrl-C cancelled; SIGTERM and SIGHUP ended 'pc' and left the service working for nobody."""
    import signal
    import subprocess
    import sys

    path = str(socket_dir / "socket")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    listener.listen(1)
    received = []
    asked = threading.Event()
    told = threading.Event()

    def serve():
        conn, _ = listener.accept()
        stream = conn.makefile("rwb")
        try:
            while True:
                message = read_message(stream)
                if message is None:
                    break
                received.append(message)
                if message.get("method") == "slow":
                    asked.set()
                if message.get("method") == client_module.CANCEL_METHOD:
                    told.set()
        finally:
            stream.close()
            conn.close()

    threading.Thread(target=serve, daemon=True).start()
    script = _CHILD_CHECK + (
        "import socket, sys\n"
        "from partcad_client.client import DaemonClient\n"
        "s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.connect(sys.argv[1])\n"
        "f = s.makefile('rwb')\n"
        "DaemonClient(f, f, timeout=0).call('slow', {})\n"
    )
    environment, source = _under_test()
    child = subprocess.Popen([sys.executable, "-c", script, path, source], env=environment)
    try:
        assert asked.wait(30)
        child.send_signal(getattr(signal, name))
        assert child.wait(30) == -getattr(signal, name)
        assert told.wait(30)
    finally:
        if child.poll() is None:
            child.kill()
        listener.close()
    (cancel,) = [m for m in received if m.get("method") == client_module.CANCEL_METHOD]
    (slow,) = [m for m in received if m.get("method") == "slow"]
    assert cancel["params"] == {"id": slow["id"]}


def _under_test():
    """'(environment, directory)' for a child that has to run the 'partcad_client' this test imported, and no other.

    A child started with '-c' finds 'partcad_client' wherever the interpreter's
    path does - an installation of another checkout, as often as not - and a
    test of that proves nothing about this one. So it is handed the directory
    this one was imported from, first on its path, and checks it got it.
    """
    source = os.path.dirname(os.path.dirname(os.path.abspath(client_module.__file__)))
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join([source] + [p for p in [environment.get("PYTHONPATH")] if p])
    return environment, source


# The first lines of every child: the 'partcad_client' under test, or exit 3.
_CHILD_CHECK = (
    "import os, sys\n"
    "import partcad_client\n"
    "if os.path.dirname(os.path.dirname(os.path.abspath(partcad_client.__file__))) != sys.argv[-1]:\n"
    "    sys.exit(3)\n"
)

_SIGNALLED_IN_A_WRITE = _CHILD_CHECK + r"""
import io, os, signal, socket, sys
from partcad_client.client import DaemonClient

s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(sys.argv[1])
which = getattr(signal, sys.argv[2])


class Raw(io.RawIOBase):
    signalled = False

    def writable(self):
        return True

    def write(self, data):
        sent = s.send(bytes(data))
        if not Raw.signalled:
            # The bytes have left; the handler runs before this returns, with
            # the buffered writer still holding them as unsent.
            Raw.signalled = True
            os.kill(os.getpid(), which)
        return sent


DaemonClient(s.makefile("rb"), io.BufferedWriter(Raw()), timeout=0).call("slow", {})
"""


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP", "SIGINT"])
def test_a_signal_in_the_middle_of_writing_a_request_has_it_sent_once_and_then_cancelled(socket_dir, name):
    """S2: the handler ran just after the send, the writer kept the request, and the cancel flushed it again.

    The service read ('slow', 'slow', '$/cancelRequest') under one id. Every
    signal is held while a message is written, and taken once it is whole.
    """
    import signal
    import subprocess
    import sys

    path = str(socket_dir / "socket")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    listener.listen(1)
    received = []
    done = threading.Event()

    def serve():
        conn, _ = listener.accept()
        stream = conn.makefile("rwb")
        try:
            while True:
                message = read_message(stream)
                if message is None:
                    break
                received.append(message)
        finally:
            stream.close()
            conn.close()
            done.set()

    threading.Thread(target=serve, daemon=True).start()
    environment, source = _under_test()
    child = subprocess.Popen(
        [sys.executable, "-c", _SIGNALLED_IN_A_WRITE, path, name, source], stderr=subprocess.PIPE, env=environment
    )
    try:
        _, err = child.communicate(timeout=60)
        assert done.wait(30)
    finally:
        if child.poll() is None:
            child.kill()
        listener.close()

    assert [m.get("method") for m in received] == ["slow", client_module.CANCEL_METHOD], err
    assert received[1]["params"] == {"id": received[0]["id"]}
    if name == "SIGINT":
        assert b"KeyboardInterrupt" in err
    else:
        assert child.returncode == -getattr(signal, name)


_SIGNALLED_ELSEWHERE = _CHILD_CHECK + r"""
import signal, socket, sys, threading
from partcad_client.client import DaemonClient

# Taken by this thread, and never by the one that waits: its flag is set, and
# no system call of the other's is interrupted. That is how a signal leaves it
# that arrives after Python last looked at the flag and before the read has
# gone to sleep, which cannot be had on purpose.
threading.Thread(target=threading.Event().wait, daemon=True).start()
signal.pthread_sigmask(signal.SIG_BLOCK, [getattr(signal, sys.argv[2])])
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(sys.argv[1])
DaemonClient(s.makefile("rb"), s.makefile("wb"), timeout=float(sys.argv[3])).call("slow", {})
"""


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM", "SIGHUP"])
@pytest.mark.parametrize("bound", ["0", "600"])
def test_a_signal_that_interrupts_no_read_is_taken_all_the_same(socket_dir, name, bound):
    """A Ctrl-C sent just as the client went to wait was slept through until the service said something, or a second one.

    With a bound on the wait and without: either is one call into the kernel, which nothing but what it waits for ends.
    """
    import signal
    import subprocess
    import sys

    path = str(socket_dir / "socket")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    listener.listen(1)
    received = []
    asked, done = threading.Event(), threading.Event()

    def serve():
        conn, _ = listener.accept()
        stream = conn.makefile("rb")
        try:
            while True:
                message = read_message(stream)
                if message is None:
                    break
                received.append(message)
                asked.set()
        finally:
            stream.close()
            conn.close()
            done.set()

    threading.Thread(target=serve, daemon=True).start()
    environment, source = _under_test()
    child = subprocess.Popen(
        [sys.executable, "-c", _SIGNALLED_ELSEWHERE, path, name, bound, source],
        stderr=subprocess.PIPE,
        env=environment,
    )
    try:
        assert asked.wait(30)
        # Asleep in the read by now, which is where it would stay.
        time.sleep(0.2)
        child.send_signal(getattr(signal, name))
        _, err = child.communicate(timeout=30)
        assert done.wait(30)
    finally:
        if child.poll() is None:
            child.kill()
        listener.close()

    assert [m.get("method") for m in received] == ["slow", client_module.CANCEL_METHOD], err
    assert received[1]["params"] == {"id": received[0]["id"]}
    if name == "SIGINT":
        assert b"KeyboardInterrupt" in err
    else:
        assert child.returncode == -getattr(signal, name)


def test_a_bounded_wait_for_a_silent_service_ends_when_its_bound_does():
    """It is waited for a slice at a time, and all of the slices together are no longer than the bound, nor shorter."""
    bound = client_module._WAIT_SLICE_SECONDS * 1.5
    reading, writing = os.pipe()
    with os.fdopen(reading, "rb") as stream, os.fdopen(writing, "wb", buffering=0) as service:
        wakeful = client_module._Wakeful(stream, stream.raw, lambda: bound)
        began = time.monotonic()
        with pytest.raises(TimeoutError, match="timed out"):
            wakeful.readinto(bytearray(16))
        # Not at the end of the first slice. As for how late: the machine is shared with other tests.
        assert bound <= time.monotonic() - began < bound + 20
        # Nothing was lost by it: what the service says next is read.
        service.write(b"at last")
        buffer = bytearray(16)
        assert bytes(buffer[: wakeful.readinto(buffer)]) == b"at last"


def test_a_wait_is_the_same_where_there_is_no_poll(monkeypatch):
    """Python has 'select.poll' where the system does: without it the wait is 'select()', for as long as was asked."""
    # This module's own name for it, and not the module, which other threads of this process may be waiting with.
    monkeypatch.setattr(client_module, "select", types.SimpleNamespace(select=select.select))
    reading, writing = os.pipe()
    try:
        began = time.monotonic()
        assert client_module._readable_within(reading, 0.3) is False
        assert 0.29 <= time.monotonic() - began < 20
        os.write(writing, b"x")
        began = time.monotonic()
        assert client_module._readable_within(reading, 60) is True
        assert time.monotonic() - began < 30
        # The end of it is something to read as well, or a service that has gone would be waited for.
        os.read(reading, 1)
        os.close(writing)
        writing = None
        assert client_module._readable_within(reading, 60) is True
    finally:
        os.close(reading)
        if writing is not None:
            os.close(writing)


class _OverNoDescriptor(io.BytesIO):
    """A stream with something under it, as a buffered one has, which is no file of the system's."""

    def __init__(self, content, raw):
        super().__init__(content)
        self.raw = raw


@pytest.mark.parametrize(
    "raw",
    # One that has no 'fileno()' at all, one whose 'fileno()' says so (io.UnsupportedOperation), and one that is closed.
    [object(), io.BytesIO(), io.FileIO(os.devnull)],
    ids=["none", "unsupported", "closed"],
)
def test_a_stream_over_no_descriptor_is_read_as_it_is(raw):
    if isinstance(raw, io.FileIO):
        raw.close()
    answer = io.BytesIO()
    write_message(answer, {"jsonrpc": "2.0", "id": 1, "result": {"read": True}})
    stream = _OverNoDescriptor(answer.getvalue(), raw)
    client = DaemonClient(stream, io.BytesIO())
    assert client._read is stream
    assert client.call("anything", {}) == {"read": True}


_CLOSING_ON_CTRL_C = _CHILD_CHECK + r"""
import socket, sys
from partcad_client.client import DaemonClient

s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(sys.argv[1])
said = None if sys.argv[2] == "-" else sys.argv[2]


def on_event(method, params):
    sys.stdout.write("event %s\n" % params.get("n"))
    sys.stdout.flush()


try:
    DaemonClient(s.makefile("rb"), s.makefile("wb"), timeout=0).call(
        "slow", {}, on_event=on_event, closing=lambda: said
    )
except KeyboardInterrupt:
    sys.stdout.write("left\n")
    sys.stdout.flush()
    sys.exit(130)
"""


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
def test_a_first_ctrl_c_waits_for_what_is_closed_and_a_second_leaves_telling_the_service_now(socket_dir):
    """Review G2 of the D re-check: on the first Ctrl-C the client says what is being closed and waits for it.

    What arrives meanwhile is told as before - the pieces of the video being
    closed - and the second Ctrl-C leaves at once, with a '$/cancelRequest' that
    says 'now': nobody is left to keep what is being closed.
    """
    import signal
    import subprocess
    import sys

    path = str(socket_dir / "socket")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    listener.listen(1)
    received = []
    asked, told = threading.Event(), threading.Event()

    def serve():
        conn, _ = listener.accept()
        stream = conn.makefile("rwb")
        try:
            while True:
                message = read_message(stream)
                if message is None:
                    break
                received.append(message)
                if message.get("method") == "slow":
                    asked.set()
                elif message.get("method") == client_module.CANCEL_METHOD and not told.is_set():
                    # What closing sends while it closes.
                    for n in (1, 2):
                        write_message(stream, {"jsonrpc": "2.0", "method": "log", "params": {"n": n}})
                    stream.flush()
                    told.set()
        finally:
            stream.close()
            conn.close()

    threading.Thread(target=serve, daemon=True).start()
    environment, source = _under_test()
    child = subprocess.Popen(
        [sys.executable, "-c", _CLOSING_ON_CTRL_C, path, "Closing the video of what ran.", source],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=environment,
    )
    lines = []

    def read():
        for line in child.stdout:
            lines.append(line)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        assert asked.wait(30)
        child.send_signal(signal.SIGINT)
        assert told.wait(30)
        deadline = time.monotonic() + 30
        while b"event 2\n" not in lines and time.monotonic() < deadline:
            time.sleep(0.05)
        # Waiting: told what came, and still there.
        assert lines == [b"event 1\n", b"event 2\n"] and child.poll() is None
        child.send_signal(signal.SIGINT)
        assert child.wait(30) == 130
        err = child.stderr.read()
    finally:
        if child.poll() is None:
            child.kill()
        listener.close()
    reader.join(5)
    assert lines[-1] == b"left\n"
    assert b"Closing the video of what ran." in err
    cancels = [m["params"] for m in received if m.get("method") == client_module.CANCEL_METHOD]
    (slow,) = [m for m in received if m.get("method") == "slow"]
    assert cancels == [{"id": slow["id"]}, {"id": slow["id"], "now": True}]


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
def test_a_ctrl_c_with_nothing_being_closed_leaves_at_once_as_before(socket_dir):
    """Asked, 'closing' says there is nothing to wait for - no video grows - and the client leaves on the first Ctrl-C."""
    import signal
    import subprocess
    import sys

    path = str(socket_dir / "socket")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    listener.listen(1)
    received = []
    asked = threading.Event()

    def serve():
        conn, _ = listener.accept()
        stream = conn.makefile("rwb")
        try:
            while True:
                message = read_message(stream)
                if message is None:
                    break
                received.append(message)
                if message.get("method") == "slow":
                    asked.set()
        finally:
            stream.close()
            conn.close()

    threading.Thread(target=serve, daemon=True).start()
    environment, source = _under_test()
    child = subprocess.Popen(
        [sys.executable, "-c", _CLOSING_ON_CTRL_C, path, "-", source],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=environment,
    )
    try:
        assert asked.wait(30)
        child.send_signal(signal.SIGINT)
        out, _err = child.communicate(timeout=30)
    finally:
        if child.poll() is None:
            child.kill()
        listener.close()
    assert child.returncode == 130 and out == b"left\n"
    cancels = [m["params"] for m in received if m.get("method") == client_module.CANCEL_METHOD]
    assert cancels == [{"id": received[0]["id"]}]
