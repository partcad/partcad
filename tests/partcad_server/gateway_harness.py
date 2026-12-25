#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A gateway in the test's own process, with workers that are not PartCAD.

A worker is reached through a unix socket and asked how it was started, so what
stands in for one here is a real socket: either the daemon's own `SocketServer`
over a registry the test writes (`Workers`), or a peer that says and records bytes
(`RawWorker`), for what is about the bytes. `test_server_e2e.py` has the real daemon.
"""

import asyncio
import io
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time

import aiohttp

import partcad_utils
from partcad_utils.framing import encode_message, read_message
from partcad_utils.workspace import prepare_user_dir, socket_path


def worker_socket(root, state_dir):
    """Where the worker of ``root`` listens, its directory made."""
    prepare_user_dir(state_dir)
    path = socket_path(root, state_dir)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    return path


class Workers:
    """Starts a `SocketServer` over ``registry`` for each workspace asked for, as a `WorkerPool`'s start and stop."""

    def __init__(self, state_dir, registry):
        self.state_dir = state_dir
        self.registry = registry
        self.started = []
        self.stopped = []
        self._servers = {}

    def start(self, root, policy, settings=None):
        from partcad_service_json_rpc.core.session import Session
        from partcad_service_json_rpc.transport.socket_server import SocketServer

        path = worker_socket(root, self.state_dir)
        server = SocketServer(
            Session(),
            {"rpc.discover": lambda session, params: {"methods": []}, **self.registry},
            launch_settings=["--server-policy", policy] if settings is None else settings,
        )
        listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        if os.path.exists(path):
            os.unlink(path)
        listening.bind(path)
        listening.listen(64)
        threading.Thread(target=server.serve_accepted, args=(listening, path), daemon=True).start()
        self.started.append(root)
        self._servers[root] = server
        return path

    def stop(self, root):
        self.stopped.append(root)
        server = self._servers.pop(root, None)
        if server is not None:
            server.stop()
        return server is not None

    def stop_all(self):
        for root in list(self._servers):
            self.stop(root)


class RawWorker:
    """A worker that records every byte it is sent and says the bytes it is told to."""

    def __init__(self, state_dir):
        self.state_dir = state_dir
        self.received = b""
        self.arrived = asyncio.Event()
        self.writer = None

    async def listen(self, root, policy):
        async def serve(reader, writer):
            # The one question every connection opens with.
            head = await reader.readuntil(b"\r\n\r\n")
            await reader.readexactly(int(head.split(b":")[1].split(b"\r\n")[0]))
            answer = {"jsonrpc": "2.0", "id": 0, "result": {"settings": ["--server-policy", policy]}}
            writer.write(b"".join(encode_message(answer)))
            await writer.drain()
            self.writer = writer
            while data := await reader.read(65536):
                self.received += data
                self.arrived.set()
            writer.close()

        self._server = await asyncio.start_unix_server(serve, worker_socket(root, self.state_dir))

    async def has(self, count):
        """Wait until ``count`` bytes have arrived."""

        async def wait():
            while len(self.received) < count:
                self.arrived.clear()
                await self.arrived.wait()

        await asyncio.wait_for(wait(), 20)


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


SRC = os.path.dirname(os.path.dirname(os.path.abspath(partcad_utils.__file__)))
EXAMPLES = os.path.join(os.path.dirname(SRC), "examples")


class Process:
    """`partcad-server`, run: where it listens and what it said."""

    def __init__(self, state_dir, data, *flags):
        self.config = os.path.join(state_dir, "server.yaml")
        with open(self.config, "w", encoding="utf-8") as f:
            json.dump(data, f)
        env = dict(os.environ, PYTHONPATH=SRC, PC_TELEMETRY_TYPE="none")
        self.audit = os.path.join(state_dir, "audit.jsonl")
        self.stderr = os.path.join(state_dir, "stderr")
        with open(self.audit, "wb") as out, open(self.stderr, "wb") as err:
            self.process = subprocess.Popen(
                [sys.executable, "-m", "partcad_server", "--config", self.config, "--internal-state-dir", state_dir]
                + list(flags),
                stdout=out,
                stderr=err,
                env=env,
            )

    def said(self):
        with open(self.stderr, encoding="utf-8") as f:
            return f.read()

    def url(self):
        return self.listening(r"http://\S+")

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


def data_for(root, **more):
    """The configuration of a server with one workspace, `robot`, that takes tokens."""
    return {
        "listen": [{"address": "127.0.0.1:0", "auth": ["token"]}],
        "workspaces": {"list": [{"name": "robot", "directory": root}]},
        "diagnostics": {"listen": None},
        **more,
    }
