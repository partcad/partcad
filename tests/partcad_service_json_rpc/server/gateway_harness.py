#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A server in the test's own process, over a registry of the test's own.

What the server is asked is served by the daemon's own session, turns and
transport, as in the real one; what each method does is what the test says.
`test_server_e2e.py` has the real executable and the real methods.
"""

import asyncio
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import aiohttp

import partcad_utils
from partcad_utils.framing import encode_message, read_message


def end_what_runs_in(directory):
    """End every process whose command line names something in ``directory``, a test's own: daemons, and forwarders.

    By the process table rather than by the sockets in there: one that is starting, or is too busy to answer, is one
    that would be left.
    """
    import psutil

    found = []
    for process in psutil.process_iter(["cmdline"]):
        if process.pid != os.getpid() and any(directory + os.sep in word for word in process.info["cmdline"] or []):
            found.append(process)
    for end in (psutil.Process.terminate, psutil.Process.kill):
        for process in found:
            with contextlib.suppress(psutil.Error):
                end(process)
        _, found = psutil.wait_procs(found, timeout=30)


def a_daemon(config, registry=None):
    """The daemon of a server, serving ``registry``; what every client asks first is there."""
    from partcad_service_json_rpc.server.daemon import Daemon

    return Daemon(config, registry={"rpc.discover": lambda session, params: {"methods": []}, **(registry or {})})


class Caller:
    """A client's end of a tunnel: messages, over a WebSocket."""

    def __init__(self, ws):
        self.ws = ws
        self.received = b""
        self.events = []
        self._id = 0

    async def send(self, message, **options):
        await self.ws.send_bytes(b"".join(encode_message(message, **options)))

    async def message(self):
        """The next message, or None once the tunnel is closed."""
        while True:
            stream = io.BytesIO(self.received)
            message = read_message(stream)
            if message is not None:
                self.received = self.received[stream.tell() :]
                return message
            data = await self.ws.receive(timeout=30)
            if data.type != aiohttp.WSMsgType.BINARY:
                return None
            self.received += data.data

    async def ask(self, method, params=None, **more):
        self._id += 1
        await self.send({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}, **more})
        return self._id

    async def answer(self, request_id):
        while True:
            message = await self.message()
            assert message is not None, "the tunnel closed (%s)" % self.ws.close_code
            if message.get("id") == request_id and "method" not in message:
                return message
            self.events.append(message)

    async def call(self, method, params=None):
        return await self.answer(await self.ask(method, params))


class Running:
    """A server that is up, and what a client of it needs."""

    def __init__(self, server, log):
        self.server = server
        self.gateway = server.gateway
        self.log = log
        self.url = next((a for a in server.addresses if a.startswith("http")), None)

    def token(self, name):
        return self.gateway.tokens.add(name)

    def lines(self, event=None):
        """The audit log so far, as data."""
        lines = [json.loads(line) for line in self.log.getvalue().splitlines()]
        return [line for line in lines if event is None or line["event"] == event]


@contextlib.asynccontextmanager
async def serving_in(state_dir, data, registry=None):
    """A server on a loopback port over ``data``, for as long as this is entered: a :class:`Running`."""
    from partcad_service_json_rpc.server.app import Gateway
    from partcad_service_json_rpc.server.audit import AuditLog
    from partcad_service_json_rpc.server.config import from_data
    from partcad_service_json_rpc.server.server import Server

    data = {
        "listen": [{"address": "127.0.0.1:0", "auth": ["token"]}],
        "diagnostics": {"listen": None},
        "shutdown": {"grace": 5},
        **data,
    }
    config = from_data(data, state_dir)
    os.makedirs(config.server_dir, mode=0o700, exist_ok=True)
    log = io.StringIO()
    gateway = Gateway(config, a_daemon(config, registry), log=AuditLog(stream=log))
    server = Server(gateway)
    await server.start()
    try:
        yield Running(server, log)
    finally:
        await server.stop()


@contextlib.contextmanager
def served_beside(state_dir, data, registry=None):
    """The same on a loop of a thread's own, for a test whose own thread is the client: a command, run in process."""
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, name="partcad-test-server", daemon=True)
    thread.start()
    serving = serving_in(state_dir, data, registry)
    try:
        running = asyncio.run_coroutine_threadsafe(serving.__aenter__(), loop).result(120)
        running.loop = loop
        try:
            yield running
        finally:
            asyncio.run_coroutine_threadsafe(serving.__aexit__(None, None, None), loop).result(120)
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(60)
        loop.close()


SRC = os.path.dirname(os.path.dirname(os.path.abspath(partcad_utils.__file__)))
EXAMPLES = os.path.join(os.path.dirname(SRC), "examples")


class Process:
    """`partcad-json-rpc --http`, run: where it listens and what it said."""

    def __init__(self, state_dir, data, *flags, address=None, cwd=None):
        """``data`` is its configuration, None for a server nobody configured: it is given an address, then."""
        asked = ["--http", *([address] if address else [])]
        self.config = os.path.join(state_dir, "server.yaml")
        if data is not None:
            with open(self.config, "w", encoding="utf-8") as f:
                json.dump(data, f)
            asked += ["--config", self.config]
        env = dict(os.environ, PYTHONPATH=SRC, PC_TELEMETRY_TYPE="none", NO_PROXY="*")
        self.audit = os.path.join(state_dir, "audit.jsonl")
        self.stderr = os.path.join(state_dir, "stderr")
        with open(self.audit, "wb") as out, open(self.stderr, "wb") as err:
            self.process = subprocess.Popen(
                [sys.executable, "-m", "partcad_service_json_rpc", *asked, "--internal-state-dir", state_dir, *flags],
                stdout=out,
                stderr=err,
                env=env,
                cwd=cwd,
            )

    def said(self):
        with open(self.stderr, encoding="utf-8") as f:
            return f.read()

    def url(self):
        return self.listening(r"https?://\S+")

    def listening(self, where=r"\S+"):
        """Where it listens, once it does."""
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            found = re.search(r"listening on (%s)" % where, self.said())
            if found:
                return found.group(1)
            assert self.process.poll() is None, self.said()
            time.sleep(0.05)
        raise AssertionError("the server did not start:\n" + self.said())

    def lines(self):
        with open(self.audit, encoding="utf-8") as f:
            return [json.loads(line) for line in f]


async def until(condition):
    """Wait for what follows an answer, and is not promised before it."""
    deadline = asyncio.get_running_loop().time() + 60
    while not condition():
        assert asyncio.get_running_loop().time() < deadline
        await asyncio.sleep(0.02)


def data_for(root, **more):
    """The configuration of a server with one workspace, `robot`, that takes tokens."""
    return {
        "listen": [{"address": "127.0.0.1:0", "auth": ["token"]}],
        "workspaces": {"list": [{"name": "robot", "directory": root}]},
        "diagnostics": {"listen": None},
        **more,
    }


class User:
    """Somebody at another machine: `pc` with a home, a state directory and a workspace of its own."""

    def __init__(self, directory):
        self.home = os.path.join(directory, "u")
        self.state_dir = os.path.join(directory, "s")
        self.root = os.path.join(self.home, "robot")
        shutil.copytree(os.path.join(EXAMPLES, "produce_part_basic"), self.root)
        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("PC_") or key in ("PC_SANDBOX_COVERAGE",)
        }
        self.env.update(
            HOME=self.home,
            PYTHONPATH=SRC,
            PC_TELEMETRY_TYPE="none",
            PC_INTERNAL_STATE_DIR=self.state_dir,
            COLUMNS="1000",
        )

    def pc(self, *args, fails=False, stdin="", cwd=None):
        result = subprocess.run(
            [sys.executable, "-m", "partcad_cli.click.command", "--no-ansi", *args],
            cwd=cwd or self.root,
            env=self.env,
            input=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
            timeout=240,
        )
        assert (result.returncode != 0) == fails, "pc %s\n%s" % (" ".join(args), result.stdout)
        assert "Traceback" not in result.stdout, result.stdout
        return result.stdout

    def daemons(self):
        """The directories of this user's daemons, one that is still starting included.

        'pc daemon start' names a socket as soon as it is bound, and the daemon answers on it once it has built its
        session: past the second a probe waits by default, on a busy machine. One that is gone refuses at once.
        """
        from partcad_client import daemon

        return daemon.live_daemon_dirs(liveness_timeout=60, state_dir=self.state_dir)
