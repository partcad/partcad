#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for the threaded AF_UNIX JSON-RPC socket server."""

import contextlib
import os
import pathlib
import select
import shutil
import socket
import tempfile
import threading
import time

import pytest

from partcad_service_json_rpc.core import cancellation, events
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import REQUEST_CANCELLED
from partcad_service_json_rpc.transport.socket_server import SocketServer, peer_gone
from partcad_service_json_rpc.transport.writer import SocketWriter
from partcad_utils import timeouts
from partcad_utils.framing import as_bytes, read_message, write_message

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


def _serve(socket_dir, registry, session=None):
    path = str(socket_dir / "socket")
    server = SocketServer(session or Session(), registry)
    thread = threading.Thread(target=server.serve_unix, args=(path,), daemon=True)
    thread.start()
    # Wait until the server is *accepting*, not merely until the socket file
    # exists: serve_unix() binds -- which creates the file -- and only then
    # calls listen(), so a client that connects in between gets ECONNREFUSED.
    # A real connect is the only signal that means "ready"; `_server_sock`
    # being assigned after listen() is close, but it is an internal detail and
    # still leaves the accept loop unentered.
    _wait_until_listening(path)
    return server, path, thread


def _connect(path):
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.connect(path)
    return client.makefile("rwb"), client


def test_socket_request_response_round_trip(socket_dir):
    server, path, _ = _serve(socket_dir, {"ping": lambda s, p: "pong"})
    try:
        f, c = _connect(path)
        write_message(f, {"jsonrpc": "2.0", "id": 1, "method": "ping"})
        assert read_message(f) == {"jsonrpc": "2.0", "id": 1, "result": "pong"}
        c.close()
    finally:
        server.stop()


def test_notifications_route_to_the_calling_connection_before_the_response(socket_dir):
    def go(session, params):
        session.emitter.emit(events.ITEMS, {"name": "//"})
        return "ok"

    server, path, _ = _serve(socket_dir, {"go": go})
    try:
        f, c = _connect(path)
        write_message(f, {"jsonrpc": "2.0", "id": 7, "method": "go"})
        first = read_message(f)
        second = read_message(f)
        # It says which request it is of, for a client that has several.
        assert first == {"jsonrpc": "2.0", "method": events.ITEMS, "params": {"name": "//"}, "request": 7}
        assert second == {"jsonrpc": "2.0", "id": 7, "result": "ok"}
        c.close()
    finally:
        server.stop()


def test_daemon_stop_responds_then_shuts_down_and_unlinks(socket_dir):
    server, path, thread = _serve(socket_dir, {})
    f, c = _connect(path)
    write_message(f, {"jsonrpc": "2.0", "id": 1, "method": "daemon.stop"})
    resp = read_message(f)
    assert resp["result"]["stopped"] is True
    c.close()
    thread.join(timeout=3)
    assert not thread.is_alive()
    # The socket is unlinked by stop(), which the daemon.stop handler runs on
    # the *connection* thread -- not the accept-loop `thread` joined above. And
    # stop() sets the stop flag before it unlinks, so the accept loop can see
    # the flag and exit (ending `thread`) in the window before the unlink runs.
    # Joining `thread` therefore does not imply the file is gone; poll for it.
    # Mirror image of the startup race #496 fixed by waiting for listen()
    # rather than for the socket file to appear.
    for _ in range(300):
        if not os.path.exists(path):
            break
        time.sleep(0.01)
    assert not os.path.exists(path)


def test_requests_about_one_context_are_served_in_turn_whichever_connection_they_come_from(socket_dir):
    events_log = []

    def slow(session, params):
        events_log.append(("start", params["n"]))
        time.sleep(0.2)
        events_log.append(("end", params["n"]))
        return params["n"]

    server, path, _ = _serve(socket_dir, {"slow": slow})
    try:
        responses = {}

        def call(n):
            f, c = _connect(path)
            write_message(f, {"jsonrpc": "2.0", "id": n, "method": "slow", "params": {"n": n, "context": "one"}})
            # Past what it is told while it waits for the other one's turn to end.
            responses[n] = _until_answer(f, n)[1]
            c.close()

        t1 = threading.Thread(target=call, args=(1,))
        t2 = threading.Thread(target=call, args=(2,))
        t1.start()
        time.sleep(0.05)
        t2.start()
        t1.join(timeout=5)
        t2.join(timeout=5)

        # Both requests completed...
        assert responses[1]["result"] == 1
        assert responses[2]["result"] == 2
        # ...and dispatch never interleaved: each start is immediately followed
        # by its own end (the lock serializes the handler entirely).
        assert len(events_log) == 4
        for k in range(0, len(events_log), 2):
            assert events_log[k][0] == "start"
            assert events_log[k + 1] == ("end", events_log[k][1])
    finally:
        server.stop()


def test_a_busy_daemon_still_answers_whether_it_is_alive_and_can_be_stopped(socket_dir):
    """Every other request waits its turn; the liveness probe does not.

    Queued behind a long render -- or behind one that never ended, which is
    what a sandbox that died used to leave -- the probe timed out, so the daemon
    was taken for gone, and `pc daemon stop`, which asks it first, answered
    "No PartCAD daemon was running for this workspace" to the very user the
    stalled client had just told to run it.
    """
    from partcad_client.daemon import _stop_socket_daemon
    from partcad_utils.workspace import is_alive

    entered = threading.Event()
    release = threading.Event()

    def busy(session, params):
        entered.set()
        release.wait(30)
        return "done"

    def discover(session, params):
        return {"methods": []}

    server, path, thread = _serve(socket_dir, {"busy": busy, "rpc.discover": discover})
    try:
        f, c = _connect(path)
        write_message(f, {"jsonrpc": "2.0", "id": 1, "method": "busy"})
        assert entered.wait(5)

        assert is_alive(path)
        assert _stop_socket_daemon(path)
        thread.join(timeout=5)
        assert not thread.is_alive()
        c.close()
    finally:
        release.set()
        server.stop()


def test_each_connection_is_sent_files_the_way_its_client_reads_them(socket_dir):
    # One daemon, two clients of different versions: the one that said it reads
    # attachments gets the bytes, the one that did not gets the base64 it always
    # got -- per connection, because a setting on the shared session would be one
    # client deciding for the other.
    server, path, _ = _serve(socket_dir, {"render": lambda s, p: {"content": b"\x89PNG" * 1000}})
    try:
        new, new_socket = _connect(path)
        old, old_socket = _connect(path)
        write_message(new, {"jsonrpc": "2.0", "id": 1, "method": "render"}, accept_attachments=True)
        write_message(old, {"jsonrpc": "2.0", "id": 1, "method": "render"})
        # Whichever of the two is served second is told that it waits, before its answer.
        attached = _until_answer(new, 1)[1]["result"]["content"]
        encoded = _until_answer(old, 1)[1]["result"]["content"]
        assert attached == b"\x89PNG" * 1000
        assert isinstance(encoded, str)
        assert as_bytes(encoded) == attached
        # And it stays so for the rest of the connection.
        write_message(new, {"jsonrpc": "2.0", "id": 2, "method": "render"})
        # Read past anything still said of the first request: only the answer is what is checked.
        assert isinstance(_until_answer(new, 2)[1]["result"]["content"], bytes)
        new_socket.close()
        old_socket.close()
    finally:
        server.stop()


def test_each_connection_gets_the_log_display_in_the_encoding_it_asked_for(socket_dir):
    """`log.mode {"text": true}` is per connection, like the renderer it configures.

    An editor extension from before reads only the base64 `line`, and the daemon
    it shares may be newer; one that says it reads `text` gets the text itself.
    """
    import base64
    import logging

    def speak(session, params):
        session.emitter.emit(
            "log", {"kind": "log", "levelno": logging.INFO, "levelname": "INFO", "message": "héllo \x1b"}
        )
        return "said"

    def drawn(f, request_id):
        """Every `terminal` notification's params up to the answer to ``request_id``."""
        params = []
        while True:
            message = read_message(f)
            if message.get("id") == request_id:
                return params
            if message.get("method") == events.TERMINAL:
                params.append(message["params"])

    server, path, _ = _serve(socket_dir, {"speak": speak})
    try:
        new, new_socket = _connect(path)
        old, old_socket = _connect(path)

        write_message(new, {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": {"ansi": True, "text": True}})
        assert read_message(new) == {"jsonrpc": "2.0", "id": 1, "result": {"ansi": True, "text": True}}
        write_message(old, {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": {"ansi": True}})
        assert read_message(old) == {"jsonrpc": "2.0", "id": 1, "result": {"ansi": True}}

        write_message(new, {"jsonrpc": "2.0", "id": 2, "method": "speak"})
        as_text = drawn(new, 2)
        write_message(old, {"jsonrpc": "2.0", "id": 2, "method": "speak"})
        as_base64 = drawn(old, 2)

        assert as_text and all(set(p) == {events.TERMINAL_TEXT} for p in as_text)
        assert as_base64 and all(set(p) == {events.TERMINAL_LINE} for p in as_base64)
        text = "".join(p[events.TERMINAL_TEXT] for p in as_text)
        assert "héllo \x1b" in text
        assert "".join(base64.b64decode(p[events.TERMINAL_LINE]).decode("utf-8") for p in as_base64) == text

        new_socket.close()
        old_socket.close()
    finally:
        server.stop()


def test_only_a_connection_that_asked_gets_the_warnings_beside_the_drawing(socket_dir):
    """`log.mode {"events": true}` is per connection too: the editor shows warnings itself, the CLI does not."""
    import logging

    def warn(session, params):
        session.emitter.emit(
            "log", {"kind": "log", "levelno": logging.WARNING, "levelname": "WARNING", "message": "careful"}
        )
        return "warned"

    def beside(f, request_id):
        """Every structured `log` event up to the answer to ``request_id``."""
        found = []
        while True:
            message = read_message(f)
            if message.get("id") == request_id:
                return found
            if message.get("method") == "log":
                found.append(message["params"])

    server, path, _ = _serve(socket_dir, {"warn": warn})
    try:
        editor, editor_socket = _connect(path)
        cli, cli_socket = _connect(path)
        write_message(
            editor,
            {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": {"ansi": True, "text": True, "events": True}},
        )
        assert read_message(editor) == {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {"ansi": True, "text": True, events.EVENTS: True},
        }
        write_message(cli, {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": {"ansi": True, "text": True}})
        assert read_message(cli) == {"jsonrpc": "2.0", "id": 1, "result": {"ansi": True, "text": True}}

        write_message(editor, {"jsonrpc": "2.0", "id": 2, "method": "warn"})
        assert [event["message"] for event in beside(editor, 2)] == ["careful"]
        write_message(cli, {"jsonrpc": "2.0", "id": 2, "method": "warn"})
        assert beside(cli, 2) == []

        editor_socket.close()
        cli_socket.close()
    finally:
        server.stop()


def test_the_daemon_client_says_it_reads_attachments(socket_dir):
    from partcad_client.client import DaemonClient

    server, path, _ = _serve(socket_dir, {"render": lambda s, p: {"content": b"\x00\x01"}})
    try:
        stream, sock = _connect(path)
        client = DaemonClient(stream, stream, closer=sock.close)
        assert client.call("render") == {"content": b"\x00\x01"}
        client.close()
    finally:
        server.stop()


# ---- reading apart from serving, writing apart from both ---------------------
#
# Each connection is read by a thread of its own and written by another, and
# requests are served one at a time by a third (see 'transport.dispatch'): a
# client that stops reading delays nobody else, and a '$/cancelRequest' reaches
# the request it is about while that request is queued or running.

# Generous: every wait below ends as soon as what it waits for happens, and a
# worker of a parallel run shares the machine with the others.
TIMEOUT = 30


def _flood(session, params):
    payload = "x" * params.get("size", 10000)
    for _ in range(params["n"]):
        session.emitter.emit(events.INFO, payload)
        cancellation.check()
    return "flooded"


def _until_answer(f, request_id):
    """Every notification before the answer to ``request_id``, and the answer."""
    seen = []
    while True:
        message = read_message(f)
        assert message is not None, "the connection closed after %d notifications" % len(seen)
        if message.get("id") == request_id and "method" not in message:
            return seen, message
        seen.append(message)


def _new_threads(before):
    return [t for t in threading.enumerate() if t not in before]


def _close(stream, sock):
    # Both: a socket with a file still made of it is not closed until the file
    # is, and the daemon would go on seeing a client that is still there.
    stream.close()
    sock.close()


def test_a_client_that_stops_reading_delays_nobody_else(socket_dir):
    # Twenty megabytes of events for a client that reads none of them: far more
    # than a socket buffers. They used to be written by the thread serving the
    # request, which blocked on the full socket holding the dispatch lock, and
    # the second client's 'ping' waited for the first client to read.
    server, path, _ = _serve(socket_dir, {"flood": _flood, "ping": lambda s, p: "pong"})
    try:
        stuck, stuck_socket = _connect(path)
        write_message(stuck, {"jsonrpc": "2.0", "id": 1, "method": "flood", "params": {"n": 2000}})

        other, other_socket = _connect(path)
        other_socket.settimeout(TIMEOUT)
        write_message(other, {"jsonrpc": "2.0", "id": 1, "method": "ping"})
        # Whichever of the two is served second is told that it waits, before anything of its own.
        assert _until_answer(other, 1)[1] == {"jsonrpc": "2.0", "id": 1, "result": "pong"}

        # And the client that was not reading is owed everything, in order,
        # the moment it starts: its events, then its answer.
        stuck_socket.settimeout(TIMEOUT)
        seen, answer = _until_answer(stuck, 1)
        assert len([m for m in seen if m["method"] == events.INFO]) == 2000
        assert all(m["method"] == events.INFO or m["params"]["kind"] in timeouts.KINDS for m in seen)
        assert answer["result"] == "flooded"
        _close(stuck, stuck_socket)
        _close(other, other_socket)
    finally:
        server.stop()


def test_a_queued_request_that_is_cancelled_is_answered_at_once_and_never_runs(socket_dir):
    entered, release = threading.Event(), threading.Event()
    ran = []

    def busy(session, params):
        entered.set()
        assert release.wait(TIMEOUT)
        return "done"

    server, path, _ = _serve(socket_dir, {"busy": busy, "quick": lambda s, p: ran.append(p) or "ran"})
    try:
        f, c = _connect(path)
        c.settimeout(TIMEOUT)
        write_message(f, {"jsonrpc": "2.0", "id": 1, "method": "busy"})
        assert entered.wait(TIMEOUT)
        write_message(f, {"jsonrpc": "2.0", "id": 2, "method": "quick"})
        write_message(f, {"jsonrpc": "2.0", "method": "$/cancelRequest", "params": {"id": 2}})

        # While the request ahead of it is still running.
        assert read_message(f) == {
            "jsonrpc": "2.0",
            "id": 2,
            "error": {"code": REQUEST_CANCELLED, "message": "Request cancelled"},
        }
        release.set()
        assert read_message(f)["result"] == "done"
        assert ran == []
        _close(f, c)
    finally:
        release.set()
        server.stop()


def test_a_running_request_that_is_cancelled_stops_at_its_next_safe_point(socket_dir):
    started = threading.Event()
    steps = []

    def long(session, params):
        started.set()
        for step in range(3000):
            steps.append(step)
            cancellation.check()
            time.sleep(0.01)
        return "all of it"

    server, path, _ = _serve(socket_dir, {"long": long})
    try:
        f, c = _connect(path)
        c.settimeout(TIMEOUT)
        write_message(f, {"jsonrpc": "2.0", "id": 5, "method": "long"})
        assert started.wait(TIMEOUT)
        write_message(f, {"jsonrpc": "2.0", "method": "$/cancelRequest", "params": {"id": 5}})
        assert read_message(f)["error"]["code"] == REQUEST_CANCELLED
        assert len(steps) < 3000
        _close(f, c)
    finally:
        server.stop()


def test_a_cancellation_sent_as_a_request_is_answered_as_well(socket_dir):
    # The editor sends '$/cancelRequest' as a notification; a client that sends
    # it with an id is waiting for an answer, which nothing else would give.
    server, path, _ = _serve(socket_dir, {})
    try:
        f, c = _connect(path)
        c.settimeout(TIMEOUT)
        write_message(f, {"jsonrpc": "2.0", "id": 7, "method": "$/cancelRequest", "params": {"id": 99}})
        assert read_message(f) == {"jsonrpc": "2.0", "id": 7, "result": None}
        _close(f, c)
    finally:
        server.stop()


def test_a_client_that_goes_away_has_its_request_cancelled(socket_dir):
    # 'pc render -r' interrupted with Ctrl-C: nobody can read what it goes on
    # producing, and the next command would wait for all of it.
    stopped = threading.Event()

    def chatty(session, params):
        try:
            for _ in range(100000):
                session.emitter.info("working")
                cancellation.check()
                time.sleep(0.005)
        except cancellation.RequestCancelled:
            stopped.set()
            raise
        return "finished"

    server, path, _ = _serve(socket_dir, {"chatty": chatty})
    try:
        f, c = _connect(path)
        c.settimeout(TIMEOUT)
        write_message(f, {"jsonrpc": "2.0", "id": 1, "method": "chatty"})
        assert read_message(f)["method"] == events.INFO
        _close(f, c)
        assert stopped.wait(TIMEOUT)
    finally:
        server.stop()


def test_a_client_that_takes_nothing_for_too_long_is_dropped_and_its_request_cancelled(socket_dir):
    path = str(socket_dir / "socket")
    server = SocketServer(Session(), {"flood": _flood}, write_timeout=0.5)
    thread = threading.Thread(target=server.serve_unix, args=(path,), daemon=True)
    thread.start()
    _wait_until_listening(path)
    try:
        f, c = _connect(path)
        c.settimeout(TIMEOUT)
        write_message(f, {"jsonrpc": "2.0", "id": 1, "method": "flood", "params": {"n": 100000}})
        # Not reading, for longer than the bound: the connection is shut down,
        # and what the client finds when it does read is the end -- after what
        # had already reached its buffer, where the platform keeps that past
        # the shutdown: Linux does, and on macOS the client has found none.
        # No answer either way, since the request was cancelled rather than
        # run to the end for nobody.
        time.sleep(2)
        messages = []
        while True:
            message = read_message(f)
            if message is None:
                break
            messages.append(message)
        assert all(m.get("method") == events.INFO for m in messages)
        assert len(messages) < 100000
        _close(f, c)
    finally:
        server.stop()


def test_the_threads_of_a_connection_end_with_it(socket_dir):
    before = set(threading.enumerate())
    server, path, thread = _serve(socket_dir, {"ping": lambda s, p: "pong"})
    f, c = _connect(path)
    c.settimeout(TIMEOUT)
    write_message(f, {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert read_message(f)["result"] == "pong"
    assert _new_threads(before)
    _close(f, c)
    server.stop()
    thread.join(TIMEOUT)
    deadline = time.monotonic() + TIMEOUT
    while _new_threads(before) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert _new_threads(before) == []


# ---- the writer on its own -------------------------------------------------------


def _pair():
    ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    return ours, theirs


def test_frames_are_sent_whole_and_in_order():
    ours, theirs = _pair()
    writer = SocketWriter(ours)
    try:
        for n in range(500):
            write_message(writer, {"jsonrpc": "2.0", "method": "n", "params": n})
        write_message(writer, {"jsonrpc": "2.0", "id": 1, "result": b"\x00" * 300000}, attachments=True)
        f = theirs.makefile("rb")
        theirs.settimeout(TIMEOUT)
        assert [read_message(f)["params"] for _ in range(500)] == list(range(500))
        assert read_message(f)["result"] == b"\x00" * 300000
        assert writer.wait_sent(TIMEOUT)
        assert writer.dropped is None
    finally:
        writer.close(TIMEOUT)
        ours.close()
        theirs.close()


def test_a_client_that_takes_nothing_for_the_timeout_is_dropped():
    ours, theirs = _pair()
    told = []
    writer = SocketWriter(ours, on_drop=told.append, timeout=0.3)
    try:
        writer.put([b"x" * (32 * 1024 * 1024)])
        assert writer.wait_sent(TIMEOUT)
        assert writer.dropped is not None and "accepted nothing" in writer.dropped
        # Told on the writer's thread just after the waiters are woken.
        deadline = time.monotonic() + TIMEOUT
        while not told and time.monotonic() < deadline:
            time.sleep(0.01)
        assert told == [writer.dropped]
        # Dropped is shut down: what the client reads ends.
        theirs.settimeout(TIMEOUT)
        while theirs.recv(1 << 20):
            pass
        # And nothing more is queued for it, without an error to whoever writes.
        writer.put([b"more"])
    finally:
        writer.close(TIMEOUT)
        ours.close()
        theirs.close()


def test_a_client_that_lets_too_much_pile_up_is_dropped():
    ours, theirs = _pair()
    writer = SocketWriter(ours, timeout=TIMEOUT, max_backlog=1024 * 1024)
    try:
        # One frame bigger than the bound is fine on its own: it is the answer
        # the client asked for. What piles up behind it is what is bounded.
        writer.put([b"x" * (16 * 1024 * 1024)])
        writer.put([b"y" * (200 * 1024)])
        assert writer.dropped is None
        for _ in range(8):
            writer.put([b"y" * (200 * 1024)])
        assert writer.wait_sent(TIMEOUT)
        assert writer.dropped is not None and "stopped reading" in writer.dropped
    finally:
        writer.close(TIMEOUT)
        ours.close()
        theirs.close()


def test_an_answer_larger_than_the_backlog_queued_behind_a_frame_being_written_is_delivered():
    """R2: an export over 256 MB was neither refused nor delivered.

    The answer was queued while a log frame was being written, counted whole as
    backlog, and the connection dropped as one that "stopped reading" - after
    the daemon had read the file whole. Whatever the limit admits is delivered:
    a frame on its own is never too big, wherever it waits. Lowered constants
    stand in for the gigabytes.
    """
    ours, theirs = _pair()
    writer = SocketWriter(ours, timeout=TIMEOUT, max_backlog=1024 * 1024)
    try:
        # Being written, and stuck there: more than the socket's buffers hold,
        # and the client is not reading yet.
        writer.put([b"l" * (4 * 1024 * 1024)])
        time.sleep(0.2)
        # The answer, twice the bound, queued behind it - and a log line behind that.
        writer.put([b"a" * (2 * 1024 * 1024)])
        writer.put([b"n" * 128])
        assert writer.dropped is None
        received = 0
        theirs.settimeout(TIMEOUT)
        while received < 6 * 1024 * 1024 + 128:
            chunk = theirs.recv(1024 * 1024)
            assert chunk
            received += len(chunk)
        assert writer.wait_sent(TIMEOUT)
        assert writer.dropped is None and received == 6 * 1024 * 1024 + 128
    finally:
        writer.close(TIMEOUT)
        ours.close()
        theirs.close()


def test_a_client_that_reads_slowly_is_not_dropped():
    ours, theirs = _pair()
    writer = SocketWriter(ours, timeout=1.0, max_backlog=1024 * 1024)
    try:
        # More than the bound, behind a frame being written, but read the whole
        # time -- slowly, a piece every few hundredths of a second.
        writer.put([b"x" * (4 * 1024 * 1024)])
        writer.put([b"y" * (512 * 1024)])
        received = 0
        theirs.settimeout(TIMEOUT)
        while received < 4 * 1024 * 1024 + 512 * 1024:
            chunk = theirs.recv(256 * 1024)
            assert chunk
            received += len(chunk)
            time.sleep(0.02)
        assert writer.wait_sent(TIMEOUT)
        assert writer.dropped is None
    finally:
        writer.close(TIMEOUT)
        ours.close()
        theirs.close()


def test_frames_written_from_several_threads_at_once_never_interleave():
    # The dispatch thread answers with a file while the renderer's ticking
    # thread and the reader write frames of their own: each frame -- header,
    # body, attachments -- is queued whole, whoever else is writing.
    ours, theirs = _pair()
    writer = SocketWriter(ours)
    per_thread = 200

    def write_many(n):
        for i in range(per_thread):
            content = bytes([n]) * (1000 + 37 * i)
            write_message(writer, {"jsonrpc": "2.0", "method": "f", "params": {"n": n, "content": content}}, True)

    threads = [threading.Thread(target=write_many, args=(n,)) for n in range(4)]
    try:
        for thread in threads:
            thread.start()
        f = theirs.makefile("rb")
        theirs.settimeout(TIMEOUT)
        seen = {n: 0 for n in range(4)}
        for _ in range(4 * per_thread):
            message = read_message(f)
            n = message["params"]["n"]
            assert message["params"]["content"] == bytes([n]) * (1000 + 37 * seen[n])
            seen[n] += 1
        assert seen == {n: per_thread for n in range(4)}
    finally:
        for thread in threads:
            thread.join(TIMEOUT)
        writer.close(TIMEOUT)
        ours.close()
        theirs.close()


def test_an_answer_that_cannot_be_sent_is_said_so_and_the_connection_goes_on(socket_dir):
    server, path, _ = _serve(socket_dir, {"odd": lambda s, p: object(), "ping": lambda s, p: "pong"})
    try:
        f, c = _connect(path)
        c.settimeout(TIMEOUT)
        write_message(f, {"jsonrpc": "2.0", "id": 1, "method": "odd"})
        assert read_message(f)["error"]["code"] == -32603
        write_message(f, {"jsonrpc": "2.0", "id": 2, "method": "ping"})
        assert read_message(f) == {"jsonrpc": "2.0", "id": 2, "result": "pong"}
        _close(f, c)
    finally:
        server.stop()


def test_a_silent_request_whose_client_has_gone_is_cancelled(socket_dir):
    """R4: a client gone - SIGTERM, SIGHUP, kill -9 - left a sandbox working in silence for minutes.

    The writer found it out only at its next send, which a request saying
    nothing never makes; the projection then wrote its file for nobody. A
    client that has closed the connection altogether is cancelled as
    '$/cancelRequest' cancels it.
    """
    started = threading.Event()
    stopped = threading.Event()

    def silent(session, params):
        started.set()
        try:
            for _ in range(3000):
                cancellation.check()
                time.sleep(0.01)
        except cancellation.RequestCancelled:
            stopped.set()
            raise
        return "finished"

    server, path, _ = _serve(socket_dir, {"silent": silent})
    try:
        f, c = _connect(path)
        write_message(f, {"jsonrpc": "2.0", "id": 1, "method": "silent"})
        assert started.wait(TIMEOUT)
        _close(f, c)
        assert stopped.wait(10)
    finally:
        server.stop()


def test_a_client_that_stops_sending_and_goes_on_reading_is_still_answered(socket_dir):
    """Only its sending half closed: it may still read, and what it asked for is answered."""
    started = threading.Event()

    def slow(session, params):
        started.set()
        for _ in range(100):
            cancellation.check()
            time.sleep(0.01)
        return "answered"

    server, path, _ = _serve(socket_dir, {"slow": slow})
    try:
        f, c = _connect(path)
        c.settimeout(TIMEOUT)
        write_message(f, {"jsonrpc": "2.0", "id": 1, "method": "slow"})
        assert started.wait(TIMEOUT)
        c.shutdown(socket.SHUT_WR)
        answer = read_message(f)
        assert answer["id"] == 1 and answer["result"] == "answered"
        _close(f, c)
    finally:
        server.stop()


class _MacPoll:
    """'poll' as macOS answers it for a socket whose peer shut down its sending half, whatever system this is.

    XNU's 'poll_nocancel': any of these events, 'POLLHUP' among them, watches
    the reading side, whose end is said as 'POLLHUP'; the writing side is open.
    """

    def register(self, _conn, events):
        self.events = events

    def poll(self, _timeout):
        reading = select.POLLIN | select.POLLPRI | select.POLLHUP
        if self.events & reading:
            return [(0, select.POLLHUP)]
        return [(0, self.events & select.POLLOUT)]


def test_a_half_closed_client_is_not_gone_on_macos_either(monkeypatch):
    monkeypatch.setattr(select, "poll", _MacPoll, raising=False)
    assert not peer_gone(None)


def test_only_a_client_that_closed_altogether_is_gone():
    ours, theirs = _pair()
    try:
        assert not peer_gone(ours)
        theirs.shutdown(socket.SHUT_WR)
        assert not peer_gone(ours)
        # Nor one that is not reading what it is sent.
        ours.setblocking(False)
        with contextlib.suppress(BlockingIOError):
            while True:
                ours.send(b"x" * 65536)
        assert not peer_gone(ours)
        theirs.close()
        assert peer_gone(ours)
    finally:
        ours.close()
        theirs.close()


# ---- a file sent from its file (framing.FileAttachment) ------------------------


def _drain(sock, until_closed=True):
    sock.settimeout(TIMEOUT)
    got = bytearray()
    while True:
        chunk = sock.recv(1 << 20)
        if not chunk:
            return bytes(got)
        got += chunk


def test_a_file_is_queued_as_it_is_and_read_as_it_is_sent_between_small_frames(tmp_path):
    from partcad_utils import framing

    data = os.urandom(framing.FILE_CHUNK + 3)
    path = tmp_path / "render.webm"
    path.write_bytes(data)
    ours, theirs = _pair()
    writer = SocketWriter(ours, timeout=TIMEOUT)
    received = []
    reader = threading.Thread(target=lambda: received.append(_drain(theirs)), daemon=True)
    try:
        # Not read until the client reads: the file is written as it is then.
        attached = framing.FileAttachment.open(str(path))
        path.write_bytes(data[::-1])
        write_message(writer, {"method": "log", "params": "before"})
        write_message(writer, {"id": 1, "result": {"content": attached}}, attachments=True)
        write_message(writer, {"method": "log", "params": "after"})
        reader.start()
        assert writer.wait_sent(TIMEOUT) and writer.dropped is None
    finally:
        writer.close(TIMEOUT)
        ours.shutdown(socket.SHUT_RDWR)
        ours.close()
        reader.join(TIMEOUT)
    import io

    stream = io.BytesIO(received[0])
    theirs.close()
    assert read_message(stream)["params"] == "before"
    # Read as it was sent: the file as it was then.
    assert read_message(stream)["result"]["content"] == data[::-1]
    assert read_message(stream)["params"] == "after"


def test_a_file_found_short_as_it_is_sent_drops_the_connection_and_says_why(tmp_path):
    from partcad_utils import framing

    path = tmp_path / "kept.inp"
    path.write_bytes(b"x" * 100)
    attached = framing.FileAttachment.open(str(path))
    path.write_bytes(b"x" * 10)
    ours, theirs = _pair()
    told = []
    writer = SocketWriter(ours, on_drop=told.append, timeout=TIMEOUT)
    try:
        write_message(writer, {"id": 1, "result": {"content": attached}}, attachments=True)
        assert writer.wait_sent(TIMEOUT)
        assert writer.dropped is not None and "could not be read whole" in writer.dropped
        assert "90 bytes short of the 100 announced" in writer.dropped
        # The client sees its connection end, part way through a frame it cannot read.
        _drain(theirs)
    finally:
        writer.close(TIMEOUT)
        ours.close()
        theirs.close()


# What 'speak' logs, one line at each level, through PartCAD's own logger.
_SAID = {"debug": "said at debug", "info": "said at info", "warning": "said at warning", "error": "said at error"}


@pytest.fixture
def forwarded():
    """PartCAD's logger forwarded to a session's emitter, as the daemon's is ('Session.start_remote_log'); and put back."""
    import logging

    from partcad_utils import logging_remote_server

    logger = logging.getLogger("partcad")
    before = (logger.level, logger.propagate)
    session = Session(settings={"verbosity": "info"})
    logging_remote_server.init(hook=session._log_hook)
    logger.propagate = False
    # As a daemon's is before PartCAD has loaded: unset ('load' below sets it, as loading PartCAD does).
    logger.setLevel(logging.NOTSET)
    try:
        yield session
    finally:
        # Once every connection's thread is over: a connection that has gone is
        # told to the session by its own thread ('state_log_level'), which sets
        # PartCAD's logger again - after this put it back, it was left at INFO
        # for whatever the worker ran next, and a test there that read a debug
        # line read nothing (CI, Python 3.15: 'test_falling_back_is_not_a_warning').
        _until_connections_end()
        logging_remote_server.fini()
        logger.setLevel(before[0])
        logger.propagate = before[1]


def _until_connections_end(within=10.0) -> None:
    """Wait - 'within' seconds at most - for every socket server's connection threads of this process to end."""
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        serving = [
            thread
            for thread in threading.enumerate()
            if getattr(getattr(thread, "_target", None), "__func__", None) is SocketServer._handle_connection
        ]
        if not serving:
            return
        for thread in serving:
            thread.join(max(0.0, deadline - time.monotonic()))


def _told(stream, request_id):
    """What a connection is told up to the answer to 'request_id': the log lines' words, and the terminal's text."""
    lines, text = [], []
    while True:
        message = read_message(stream)
        if message.get("id") == request_id:
            assert "error" not in message, message
            return lines, "".join(text)
        if message.get("method") == "log" and message["params"].get("kind") == "log":
            lines.append(message["params"]["message"])
        elif message.get("method") == events.TERMINAL:
            text.append(message["params"].get(events.TERMINAL_TEXT, ""))


def _load(session, params):
    """What loading PartCAD does to its logger ('Session.load_partcad')."""
    session.apply_log_level()
    return "loaded"


def test_a_client_that_states_no_level_and_starts_the_daemon_is_told_the_daemon_s_own(socket_dir, forwarded):
    """Review H1: a no-level client as the daemon's first request, then after a verbose one has come and gone."""
    import logging

    def speak(session, params):
        for level in ("debug", "info", "warning"):
            getattr(logging.getLogger("partcad"), level)(_SAID[level])
        return "ok"

    server, path, _ = _serve(socket_dir, {"speak": speak, "load": _load}, session=forwarded)
    try:
        plain, p = _connect(path)
        write_message(plain, {"jsonrpc": "2.0", "id": 1, "method": "load"})
        assert _told(plain, 1) == ([], "")
        write_message(plain, {"jsonrpc": "2.0", "id": 2, "method": "speak"})
        assert _told(plain, 2)[0] == [_SAID["info"], _SAID["warning"]]
        verbose, v = _connect(path)
        write_message(verbose, {"jsonrpc": "2.0", "method": "log.mode", "params": {"level": logging.DEBUG}})
        write_message(verbose, {"jsonrpc": "2.0", "id": 1, "method": "speak"})
        assert _told(verbose, 1)[0] == [_SAID["debug"], _SAID["info"], _SAID["warning"]]
        verbose.close()
        v.close()
        write_message(plain, {"jsonrpc": "2.0", "id": 3, "method": "speak"})
        assert _told(plain, 3)[0] == [_SAID["info"], _SAID["warning"]]
        plain.close()
        p.close()
    finally:
        server.stop()


def test_each_connection_is_told_what_its_own_level_lets_through_whatever_the_others_asked(socket_dir, forwarded):
    """Review H1 of the G re-check: G4 set PartCAD's logger to a request's level and back afterwards, reading 'back'
    before PartCAD had set the daemon's own - so after the first request of a daemon a 'pc' started, every client
    that states no level (an older 'pc', the editor extension) was told only warnings. A connection that states no
    level is told what the daemon was started to log at, whatever any other connection asked, in whatever order;
    one that states one is told what that lets through; the shared logger is at the lowest any of them needs, and
    no request moves it.
    """
    import logging

    logger = logging.getLogger("partcad")
    session = forwarded
    moved = []

    def speak(session, params):
        moved.append(logger.level)
        logger.debug(_SAID["debug"])
        logger.info(_SAID["info"])
        logger.warning(_SAID["warning"])
        logger.error(_SAID["error"])
        return "ok"

    everything = set(_SAID.values())
    from_info = everything - {_SAID["debug"]}
    server, path, _ = _serve(socket_dir, {"speak": speak, "load": _load}, session=session)
    try:
        # What the reviewer ran: a 'pc' - which states INFO - starts the daemon, whose first request loads PartCAD.
        started, s_ = _connect(path)
        write_message(started, {"jsonrpc": "2.0", "method": "log.mode", "params": {"level": logging.INFO}})
        write_message(started, {"jsonrpc": "2.0", "id": 1, "method": "load"})
        assert _told(started, 1) == ([], "")
        s_.close()
        started.close()
        # Then a client that states no level: the daemon's own, INFO - not warnings alone.
        plain, p = _connect(path)
        write_message(plain, {"jsonrpc": "2.0", "id": 1, "method": "speak"})
        assert set(_told(plain, 1)[0]) == from_info
        verbose, v = _connect(path)
        write_message(verbose, {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": {"level": logging.DEBUG}})
        assert read_message(verbose)["id"] == 1
        quiet, q = _connect(path)
        write_message(quiet, {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": {"level": logging.ERROR}})
        assert read_message(quiet)["id"] == 1
        # The editor extension's own 'log.mode' (backend.ts: LOG_MODE_PARAMS), which states no level.
        editor, e = _connect(path)
        write_message(
            editor,
            {"jsonrpc": "2.0", "id": 1, "method": "log.mode", "params": {"ansi": True, "text": True, "events": True}},
        )
        assert read_message(editor)["id"] == 1
        # One after another, in every order - and then all at once, from four threads.
        for stream, wanted, n in ((quiet, {_SAID["error"]}, 2), (plain, from_info, 2), (verbose, everything, 2)):
            write_message(stream, {"jsonrpc": "2.0", "id": n, "method": "speak"})
            assert set(_told(stream, n)[0]) == wanted
        write_message(editor, {"jsonrpc": "2.0", "id": 2, "method": "speak"})
        drawn = _told(editor, 2)[1]
        assert _SAID["info"] in drawn and _SAID["error"] in drawn and _SAID["debug"] not in drawn, drawn
        told = {}

        def ask(name, stream, first):
            got = []
            for n in range(first, first + 5):
                write_message(stream, {"jsonrpc": "2.0", "id": n, "method": "speak"})
                got.append(_told(stream, n))
            told[name] = got

        threads = [
            threading.Thread(target=ask, args=(name, stream, 10))
            for name, stream in (("verbose", verbose), ("quiet", quiet), ("plain", plain), ("editor", editor))
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(TIMEOUT)
        assert len(told) == 4, told
        assert all(sorted(lines) == sorted(everything) for lines, _ in told["verbose"]), told["verbose"]
        assert all(lines == [_SAID["error"]] for lines, _ in told["quiet"]), told["quiet"]
        assert all(sorted(lines) == sorted(from_info) for lines, _ in told["plain"]), told["plain"]
        assert all(_SAID["info"] in text and _SAID["debug"] not in text for _, text in told["editor"])
        # No request moved the logger: it sat at the lowest level a connection needed, DEBUG, from the moment the
        # verbose one said so - and before that at the daemon's own.
        assert moved[0] == logging.INFO and set(moved[1:]) == {logging.DEBUG}, moved
        # A connection's level goes with it: the verbose one gone, the logger is back at the daemon's own. (Its file
        # too: a socket's descriptor stays open while a file made of it is.)
        verbose.close()
        v.close()
        deadline = time.monotonic() + TIMEOUT
        while logger.level != logging.INFO and time.monotonic() < deadline:
            time.sleep(0.05)
        assert logger.level == logging.INFO
        write_message(plain, {"jsonrpc": "2.0", "id": 20, "method": "speak"})
        assert set(_told(plain, 20)[0]) == from_info
        for c in (q, p, e):
            c.close()
    finally:
        server.stop()
