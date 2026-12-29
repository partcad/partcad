#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A signal ends the wait of a client whenever it comes: 'partcad_client.wakeup', and whatever waits there.

`signal_harness.py` says how a signal is made to interrupt nothing, every time. The remote link's are in
`test_restart.py`, which has a server for it.
"""

import contextlib
import os
import select
import signal
import socket
import tempfile
import threading
import time
import types

import pytest

if os.name == "nt":
    pytest.skip("POSIX signals", allow_module_level=True)

from signal_harness import child

from partcad_client import client as client_module
from partcad_client import wakeup
from partcad_utils.framing import read_message, write_message

# What each of them ends a process with that does nothing else about it.
ENDED = {name: -getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP")}


class Service:
    """Takes one connection, keeps what it is asked, and answers none of it."""

    def __init__(self, path):
        self.received = []
        self.path = path
        self._came = threading.Condition()
        self._listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._listener.bind(path)
        self._listener.listen(1)
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        try:
            connection, _ = self._listener.accept()
        except OSError:
            return
        # A client that ended by the signal is not there to be written to.
        with contextlib.suppress(OSError), connection, connection.makefile("rwb") as stream:
            while (message := read_message(stream)) is not None:
                with self._came:
                    self.received.append((message["method"], message["params"]))
                    self._came.notify_all()
                if message["params"] == {"id": 1}:
                    # What it closes, for a client that waits for it.
                    write_message(stream, {"jsonrpc": "2.0", "method": "log", "params": {"n": 1}})

    def wait_for(self, count):
        with self._came:
            assert self._came.wait_for(lambda: len(self.received) >= count, 30), self.received

    def close(self):
        self._listener.close()


@pytest.fixture
def service():
    # Under '/tmp' for the length of a socket's path: see 'socket_dir' in 'test_client.py'.
    with tempfile.TemporaryDirectory(prefix="pcs", dir="/tmp") as directory:
        made = Service(os.path.join(directory, "socket"))
        yield made
        made.close()


ASK = """
from partcad_client import client

client._open_endpoint(sys.argv[1]).call("slow", {})
"""


@pytest.mark.parametrize("name", list(ENDED))
def test_a_signal_nothing_was_interrupted_by_ends_the_wait_for_a_daemon(service, name):
    with child(ASK, service.path) as pc:
        service.wait_for(1)
        pc.signal(name)
        assert pc.ended()[0] == ENDED[name]
        service.wait_for(2)
    assert service.received == [("slow", {}), (client_module.CANCEL_METHOD, {"id": 1})]


CLOSING = """
from partcad_client import client

try:
    client._open_endpoint(sys.argv[1]).call("slow", {}, closing=lambda: "Closing the video of what ran.")
except KeyboardInterrupt:
    sys.exit(130)
"""


def test_so_does_the_second_ctrl_c_while_what_ran_is_closed(service):
    with child(CLOSING, service.path) as pc:
        service.wait_for(1)
        pc.signal("SIGINT")
        service.wait_for(2)
        assert pc.process.poll() is None
        pc.signal("SIGINT")
        assert pc.ended()[0] == 130
        service.wait_for(3)
    cancel = client_module.CANCEL_METHOD
    assert service.received[1:] == [(cancel, {"id": 1}), (cancel, {"id": 1, "now": True})]


# A service of the client's own, on its pipes, that writes down what it is asked.
PIPED = """
import sys
from partcad_utils.framing import read_message

with open(sys.argv[1], "a", encoding="utf-8") as f:
    while (message := read_message(sys.stdin.buffer)) is not None:
        print(message["method"], message["params"], file=f, flush=True)
    print("over", file=f)
"""

ASK_A_PIPE = """
from partcad_client import client

client.launcher_argv = lambda: [sys.executable, "-c", sys.argv[1], sys.argv[2]]
client._connect_stdio(None, []).call("slow", {})
"""


@pytest.mark.parametrize("name", list(ENDED))
def test_a_signal_nothing_was_interrupted_by_ends_the_wait_for_a_service_on_a_pipe(tmp_path, name):
    asked = tmp_path / "asked"

    def lines(count):
        deadline = time.monotonic() + 30
        while len(said := asked.read_text(encoding="utf-8").splitlines() if asked.exists() else []) < count:
            assert time.monotonic() < deadline, said
            time.sleep(0.02)
        return said

    with child(ASK_A_PIPE, PIPED, str(asked)) as pc:
        lines(1)
        pc.signal(name)
        assert pc.ended()[0] == ENDED[name]
    # And its pipe was closed with the client.
    assert lines(3) == ["slow {}", "$/cancelRequest {'id': 1}", "over"]


@pytest.fixture
def silent():
    """The port of what takes a connection and says nothing, and when it did."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        taken = threading.Event()
        kept = []

        def take():
            try:
                kept.append(listener.accept()[0])
            except OSError:
                return
            taken.set()

        threading.Thread(target=take, daemon=True).start()
        yield listener.getsockname()[1], taken
        for connection in kept:
            connection.close()


REMOTE = """
from partcad_client.remote.config import parse
from partcad_client.remote.credentials import Credential, save

remote = parse("farm", {"url": sys.argv[1], "workspace": "robot"})
save(sys.argv[2], remote, Credential("t" * 40))
"""
CONNECT = REMOTE + """
from partcad_client.remote import connect

connect(remote, sys.argv[2], sys.argv[2])
"""
STATUS = REMOTE + """
from partcad_client.remote.status import whoami

whoami(remote, Credential("t" * 40))
"""


@pytest.mark.parametrize("script", [CONNECT, STATUS], ids=["connect", "status"])
def test_ctrl_c_ends_the_wait_for_a_server_that_says_nothing(silent, tmp_path, script):
    """The link, whose tunnel is another thread's; and the commands that ask a server on a loop of their own."""
    port, taken = silent
    with child(script, "http://127.0.0.1:%d" % port, str(tmp_path)) as pc:
        assert taken.wait(30)
        pc.signal("SIGINT")
        assert pc.ended()[0] == ENDED["SIGINT"]


PIPE = """
from partcad_client import wakeup


class Pipe:
    # A read of it ends with something to read or cancelled, and only one that has begun is cancelled.
    def __init__(self):
        self.reading, self.cancelled, self.said = False, 0, b""
        self.changed = threading.Condition()

    def readinto(self, buffer):
        with self.changed:
            self.reading, before = True, self.cancelled
            self.changed.wait_for(lambda: self.said or self.cancelled > before)
            self.reading = False
            if not self.said:
                raise OSError(22, "cancelled")
            buffer[: len(self.said)] = self.said
            return len(self.said)

    def cancel(self):
        with self.changed:
            if not self.reading:
                raise OSError(1168, "nothing to cancel")
            self.cancelled += 1
            self.changed.notify_all()

    def say(self, *_):
        with self.changed:
            self.said = b"answer"
            self.changed.notify_all()


pipe = Pipe()
if sys.argv[1] == "held":
    # As a signal is while a message is written: noted, and the read goes on.
    signal.signal(signal.SIGTERM, lambda *_: threading.Timer(0.5, pipe.say).start())
print("reading", flush=True)
buffer = bytearray(16)
print(bytes(buffer[: wakeup.PipeReader(pipe, pipe.cancel).readinto(buffer)]), pipe.cancelled)
"""


@pytest.mark.parametrize("name, how, said", [("SIGINT", "raised", ""), ("SIGTERM", "held", "b'answer' 1\n")])
def test_a_read_of_a_windows_pipe_is_cancelled_for_a_signal_to_be_seen(name, how, said):
    with child(PIPE, how) as pc:
        assert pc.process.stdout.readline() == b"reading\n"
        pc.signal(name)
        code, out, err = pc.ended()
    assert (code, out) == (ENDED[name] if how == "raised" else 0, said), err


def test_a_wait_ends_when_its_bound_does_and_leaves_the_wakeup_as_it_was():
    reading, writing = socket.socketpair()
    with reading, writing:
        assert wakeup.wait(reading.fileno(), 0.05) is False
        writing.send(b"x")
        assert wakeup.wait(reading.fileno(), 30) is True
        assert wakeup.wait(reading.fileno()) is True
    if threading.current_thread() is threading.main_thread():
        before = signal.set_wakeup_fd(-1)
        signal.set_wakeup_fd(before)
        assert before == -1


def test_a_bounded_read_of_a_silent_service_ends_when_its_bound_does():
    reading, writing = os.pipe()
    with os.fdopen(reading, "rb") as stream, os.fdopen(writing, "wb", buffering=0) as service:
        reader = wakeup.Reader(stream.raw, lambda: 0.5, keep=stream)
        began = time.monotonic()
        with pytest.raises(TimeoutError, match="timed out"):
            reader.readinto(bytearray(16))
        # As for how late: the machine is shared with other tests.
        assert 0.49 <= time.monotonic() - began < 20
        # Nothing was lost by it: what the service says next is read.
        service.write(b"at last")
        buffer = bytearray(16)
        assert bytes(buffer[: reader.readinto(buffer)]) == b"at last"


def test_a_wait_is_the_same_where_there_is_no_poll(monkeypatch):
    """Python has 'select.poll' where the system does: without it the wait is 'select()', for as long as was asked."""
    # This module's own name for it, and not the module, which other threads of this process may be waiting with.
    monkeypatch.setattr(wakeup, "select", types.SimpleNamespace(select=select.select))
    reading, writing = os.pipe()
    try:
        began = time.monotonic()
        assert wakeup.wait(reading, 0.3) is False
        assert 0.29 <= time.monotonic() - began < 20
        os.write(writing, b"x")
        assert wakeup.wait(reading, 60) is True
        # The end of it is something to read as well, or a service that has gone would be waited for.
        os.read(reading, 1)
        os.close(writing)
        writing = None
        assert wakeup.wait(reading, 60) is True
    finally:
        os.close(reading)
        if writing is not None:
            os.close(writing)


LOOP = """
import asyncio, socket
from partcad_client import wakeup


async def main():
    heard = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, heard.set)
    print("waiting", flush=True)
    # A client used where it blocks the loop: the signal is the loop's all the same.
    silent, _kept = socket.socketpair()
    assert wakeup.wait(silent.fileno(), 2) is False
    await asyncio.wait_for(heard.wait(), 10)


asyncio.run(main())
"""


def test_a_signal_an_event_loop_handles_is_not_lost_to_it():
    with child(LOOP) as program:
        assert program.process.stdout.readline() == b"waiting\n"
        program.signal("SIGTERM")
        code, _, err = program.ended()
    assert code == 0, err


def test_a_bell_is_heard_whenever_it_was_rung():
    bell = wakeup.Bell()
    bell.ring()
    bell.ring()
    assert bell.wait(30) is True
    assert bell.wait(0.05) is False
    threading.Timer(0.1, bell.ring).start()
    assert bell.wait(30) is True
    bell.close()
    # Whoever rings it late rings nothing.
    bell.ring()
