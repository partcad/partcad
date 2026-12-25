#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""One real daemon and two real workspaces: one is busy, and the other is answered.

The daemon is the executable's, the sockets, the clients' connections, PartCAD and
the packages are real, and so is what one of them is busy with: a dependency being
downloaded, from a server that does not finish until it is told to. Specification
41 of ``docs/design/server.md``, and of 42 and 44 what a client can see.
"""

import http.server
import io
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
from pathlib import Path

import pytest

import partcad_service_json_rpc
from partcad_utils import workspace
from partcad_utils.framing import read_message, write_message

if not hasattr(socket, "AF_UNIX"):
    pytest.skip("AF_UNIX not available on this platform", allow_module_level=True)

TIMEOUT = 120
# How long the request that must not be answered yet is watched for.
QUIET = 1.0


class SlowArchive:
    """A package served as a tarball, to whoever asks, once it is let go."""

    def __init__(self):
        self.asked = threading.Event()
        self.finish = threading.Event()
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w:gz") as tar:
            content = b"desc: what took so long\n"
            entry = tarfile.TarInfo("partcad.yaml")
            entry.size = len(content)
            tar.addfile(entry, io.BytesIO(content))
        slow = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # pylint: disable=invalid-name
                slow.asked.set()
                slow.finish.wait(TIMEOUT)
                self.send_response(200)
                self.send_header("Content-Length", str(len(archive.getvalue())))
                self.end_headers()
                self.wfile.write(archive.getvalue())

            def log_message(self, *args):  # pylint: disable=arguments-differ
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = "http://127.0.0.1:%d/slow.tar.gz" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.finish.set()
        self.server.shutdown()
        self.server.server_close()


class Client:
    """A connection of a client's own, which keeps everything it is sent."""

    def __init__(self, path):
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.connect(path)
        self.stream = self.socket.makefile("rwb")
        self.answers = {}
        self.events = []
        self.changed = threading.Condition()
        self.asked = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            while True:
                message = read_message(self.stream)
                if message is None:
                    return
                with self.changed:
                    if "id" in message:
                        self.answers[message["id"]] = message
                    else:
                        self.events.append(message)
                    self.changed.notify_all()
        except (OSError, ValueError):
            pass

    def ask(self, method, **params):
        self.asked += 1
        write_message(self.stream, {"jsonrpc": "2.0", "id": self.asked, "method": method, "params": params})
        return self.asked

    def answered(self, request_id, timeout=TIMEOUT):
        with self.changed:
            return self.changed.wait_for(lambda: request_id in self.answers, timeout)

    def result(self, request_id):
        assert self.answered(request_id), "no answer to %d" % request_id
        assert "result" in self.answers[request_id], self.answers[request_id]
        return self.answers[request_id]["result"]

    def said(self):
        """Everything it was told that is words: its log, and what its commands are doing."""
        return [
            " ".join(str(event["params"].get(key)) for key in ("message", "op", "package", "item"))
            for event in self.events
            if event["method"] == "log"
        ]

    def close(self):
        # The reader's file holds the descriptor open, so it is told on the socket.
        try:
            self.socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.socket.close()


@pytest.fixture
def slow():
    archive = SlowArchive()
    yield archive
    archive.close()


@pytest.fixture
def daemon(slow):
    """The socket of a daemon, and the two workspaces it is asked about."""
    # Short, for the socket's path (see 'test_daemon_e2e').
    home = tempfile.mkdtemp(prefix="pch", dir="/tmp")
    busy, idle = (tempfile.mkdtemp(prefix="pcw", dir="/tmp") for _ in range(2))
    Path(busy, "partcad.yaml").write_text(
        "name: //busy\ndesc: the busy one\ndependencies:\n  slow:\n    type: tar\n    url: %s\n" % slow.url
    )
    Path(idle, "partcad.yaml").write_text("name: //idle\ndesc: the idle one\n")
    source = os.path.dirname(os.path.dirname(partcad_service_json_rpc.__file__))
    env = {key: value for key, value in os.environ.items() if not key.lower().endswith("_proxy")}
    env.update(HOME=home, PYTHONPATH=source, NO_PROXY="*", PC_TELEMETRY_TYPE="none")
    launched = subprocess.run(
        [sys.executable, "-m", "partcad_service_json_rpc", "--socket"],
        cwd=busy,
        env=env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
    )
    path = launched.stdout.strip()
    clients = []

    def connect():
        clients.append(Client(path))
        return clients[-1]

    try:
        assert launched.returncode == 0, launched.stderr
        assert workspace.is_alive(path, timeout=TIMEOUT)
        yield connect, busy, idle
    finally:
        slow.finish.set()
        if path and os.path.exists(path):
            stopper = connect()
            stopper.answered(stopper.ask("daemon.stop"))
        for client in clients:
            client.close()
        for directory in (home, busy, idle):
            shutil.rmtree(directory, ignore_errors=True)


def test_a_command_in_one_workspace_does_not_wait_for_one_in_another(daemon, slow):
    connect, busy, idle = daemon
    first, second, editor = connect(), connect(), connect()

    context = first.result(first.ask("context.create", url=Path(busy).as_uri()))["context"]
    downloading = first.ask("list.packages", context=context, recursive=True)
    assert slow.asked.wait(TIMEOUT)

    # Another client, another workspace: from loading it to its last answer, with
    # the first still where it was.
    other = second.result(second.ask("context.create", url=Path(idle).as_uri()))["context"]
    second.result(second.ask("list.packages", context=other, recursive=True))
    # The editor's way, naming no context - of the package it loaded, whatever
    # anybody loaded since.
    editor.answered(editor.ask("package.load", path=idle))
    second.result(second.ask("context.create", url=Path(idle).as_uri()))
    listed = editor.ask("list.all", name="//idle")
    assert editor.answered(listed)
    assert [event["params"]["root"] for event in editor.events if event["method"] == "packageLoaded"] == ["//idle"]
    assert "//idle" in [event["params"]["name"] for event in editor.events if event["method"] == "items"]
    assert downloading not in first.answers

    # One about the busy workspace waits for its turn, whoever asks.
    waiting = second.ask("list.packages", context=context, recursive=True)
    assert not second.answered(waiting, timeout=QUIET)
    assert downloading not in first.answers

    slow.finish.set()
    first.result(downloading)
    second.result(waiting)

    # Nobody was told of what was done for somebody else, and each was told whose
    # each thing was.
    assert any("//busy" in line for line in first.said())
    assert not any("//idle" in line for line in first.said())
    assert not any("//busy" in line for line in editor.said())
    before = [event for event in second.events if event.get("request") != waiting]
    assert before and not any("//busy" in str(event["params"]) for event in before)
    for client in (first, second, editor):
        assert all(event["request"] in client.answers for event in client.events)
