#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The forwarder: this machine's end of a remote, for a client that connects to an endpoint.

The editor extension and the FreeCAD addon do not call ``connect()``: they connect to
the endpoint ``pc daemon start`` prints (section 10.2 of ``docs/design/server.md``). In a
workspace served by a remote that endpoint is this small process's: a socket
beside the daemon's own, a named pipe on Windows. Each connection to it gets a tunnel
of its own, so that a connection's level, its lane and its cancellations are its own
at the far end as well.

It answers one thing itself, ``daemon.stop``, which stops *it*: ``pc daemon stop`` ends
what was started on this machine and sends the server nothing. So a tunnel is opened
with the first message that is for the server, and not with the connection.
"""

import asyncio
import contextlib
import json
import logging
import os
import subprocess
import sys
import time
from typing import Optional, Set

from partcad_client.client import RemoteError
from partcad_client.daemon import FORWARDER_PREFIX, STOP_METHOD, forwarder_endpoint
from partcad_utils.frame_stream import END, FrameError, parse_header
from partcad_utils.framing import encode_message
from partcad_utils.workspace import (
    LIVENESS_TIMEOUT,
    SUN_PATH_MAX,
    EndpointError,
    endpoint_problem,
    is_listening,
    prepare_user_dir,
    workspace_dir,
)

from .config import Remote, named, on_workspace
from .paths import MappedFrames, PathMap, answer_rewriter, request_rewriter
from .shows import Incoming, answered, asking
from .tunnel import open_tunnel

_logger = logging.getLogger("partcad")

# How long one waits with nobody connected before it goes: the next 'pc daemon start'
# starts another, as it does a daemon.
IDLE_SECONDS = 3600.0
# How long a new one has to say it listens. It asks the server first, which may have
# to start the workspace's daemon.
START_SECONDS = 150.0
# What it says on its standard output once it does.
READY = "ready"

INTERNAL_ERROR = -32603
LOG_MODE = "log.mode"


def _problem(path: str, state_dir: str) -> Optional[str]:
    problem = endpoint_problem(state_dir)
    if problem is None and os.name != "nt" and len(os.fsencode(path)) >= SUN_PATH_MAX:
        problem = (
            "the path of the forwarder's socket, %s, is longer than a socket's can be here (%d bytes): give the remote "
            "a shorter name, or choose a shorter internal state directory" % (path, SUN_PATH_MAX - 1)
        )
    return problem


def _answers(path: str) -> bool:
    if os.name == "nt":  # pragma: no cover - Windows only
        # A pipe is there while something serves it, and asking it anything would
        # reach the server.
        from partcad_utils.win_pipe import PIPE_PREFIX

        with contextlib.suppress(OSError):
            return os.path.basename(path) in os.listdir(PIPE_PREFIX)
        return False
    return is_listening(path, LIVENESS_TIMEOUT)


def start(remote: Remote, root: str, state_dir: str) -> str:
    """Ensure the forwarder of ``remote`` for the workspace at ``root``; its endpoint.

    Raises :class:`RemoteError` where the server cannot be used: what is printed is
    an endpoint that works.
    """
    path = forwarder_endpoint(remote.name, root, state_dir)
    problem = _problem(path, state_dir)
    if problem is not None:
        raise EndpointError(problem)
    if _answers(path):
        return path
    prepare_user_dir(state_dir)
    directory = workspace_dir(root, state_dir)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    argv = [*_pc(), "--no-ansi", "--internal-state-dir", state_dir]
    # What was told of it by name is, whatever this process finds in its environment.
    argv += ["--remote", remote.name] if remote.named else []
    argv += ["remote", "forward", remote.name, root]
    options: dict = {}
    if os.name == "nt":  # pragma: no cover - Windows only
        options["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    else:
        options["start_new_session"] = True
    log_path = os.path.join(directory, "%s%s.log" % (FORWARDER_PREFIX, remote.name))
    with open(os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as log:
        process = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=log,
            cwd=os.path.splitdrive(os.getcwd())[0] + os.sep,
            **options,
        )
    said = _first_line(process)
    if said == READY:
        return path
    if _answers(path):
        # Another was started at the same moment, and this one made way for it.
        return path
    with contextlib.suppress(OSError):
        process.kill()
    if said:
        raise RemoteError(said)
    with open(log_path, encoding="utf-8", errors="replace") as log:
        raise RemoteError(
            "The forwarder of the remote '%s' did not start:\n%s" % (remote.name, log.read()[-2000:].strip())
        )


def _pc() -> list:
    """How to run ``pc`` as this installation has it, as a new process."""
    if getattr(sys, "frozen", False):
        exe = "pc" + (".exe" if os.name == "nt" else "")
        return [os.path.join(os.path.dirname(os.path.realpath(sys.executable)), exe)]
    return [sys.executable, "-m", "partcad_cli.click.command"]


def _first_line(process: subprocess.Popen) -> str:
    """What the new process says: that it is ready, or why it is not; nothing where it says nothing in time."""
    import threading

    lines: list = []

    def read() -> None:
        assert process.stdout is not None
        with process.stdout as out:
            lines.append(out.readline().decode("utf-8", errors="replace").strip())

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(START_SECONDS)
    # The line is JSON, so that a reason of several lines is one.
    try:
        return json.loads(lines[0]) if lines and lines[0] else ""
    except ValueError:
        return lines[0]


# ---- the process itself


class Forwarder:
    """Serves one endpoint: every connection to it is carried to the server ``remote_name`` names.

    The remote is read from the configuration for each connection, so that one that was
    logged in to again, or moved, is the one the next connection reaches.
    """

    def __init__(
        self, remote_name: str, root: str, state_dir: str, idle_seconds: float = IDLE_SECONDS, was_named: bool = False
    ):
        self._name = remote_name
        self._was_named = was_named
        self._root = root
        self._state_dir = state_dir
        self._idle_seconds = idle_seconds
        self._connections = 0
        self._used = time.monotonic()
        self._stopping = asyncio.Event()

    def _remote(self) -> Remote:
        from partcad_utils.user_config import UserConfig

        # Read again for each connection: what it is to log in with, and which of the
        # server's workspaces this one is, may have been changed since.
        config = UserConfig()
        config.apply("internal_state_dir", self._state_dir)
        config.follow_workspace(self._root)
        # Named on this process's command line by whoever started it, which is not to say
        # that the command it was started for was told of it.
        return on_workspace(config, named(config, self._name))._replace(named=self._was_named)

    async def _open(self):
        remote = await asyncio.get_running_loop().run_in_executor(None, self._remote)
        # Nobody watches this process: 'ssh' is not to ask it anything.
        return await open_tunnel(remote, self._state_dir, batch=True)

    async def serve(self, ready) -> None:
        """Listen, say so with ``ready()``, and serve until stopped or idle for long enough."""
        # Once before anybody is told where to connect: the server is there and
        # takes the credential.
        await (await self._open()).close()
        path = forwarder_endpoint(self._name, self._root, self._state_dir)
        server = await self._listen(path)
        ready()
        try:
            while not self._stopping.is_set():
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self._stopping.wait(), min(self._idle_seconds, 30.0))
                if not self._connections and time.monotonic() - self._used >= self._idle_seconds:
                    break
        finally:
            if os.name != "nt":
                # Gone before the listener is, so that who looks for it next starts
                # another.
                with contextlib.suppress(OSError):
                    os.unlink(path)
            server.close()

    async def _listen(self, path: str):
        if os.name == "nt":  # pragma: no cover - Windows only
            loop = asyncio.get_running_loop()

            def protocol():
                reader = asyncio.StreamReader(limit=1 << 20)
                return asyncio.StreamReaderProtocol(reader, self._connected)

            [server] = await loop.start_serving_pipe(protocol, path)  # pyright: ignore[reportAttributeAccessIssue]
            return server
        import fcntl
        import socket

        # One forwarder of a remote per workspace: whoever has the lock looks for
        # another, and replaces what a dead one left.
        lock = os.open(path[: -len("socket")] + "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if is_listening(path, LIVENESS_TIMEOUT):
                raise RemoteError("another forwarder of the remote '%s' serves this workspace" % self._name)
            with contextlib.suppress(FileNotFoundError):
                os.unlink(path)
            listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            umask = os.umask(0o177)
            try:
                listening.bind(path)
            finally:
                os.umask(umask)
            return await asyncio.start_unix_server(self._connected, sock=listening, limit=1 << 20)
        finally:
            os.close(lock)

    async def _connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._connections += 1
        try:
            await self._carry(reader, writer)
        except (OSError, FrameError, asyncio.IncompleteReadError, ValueError) as e:
            _logger.debug("A connection to the forwarder ended: %s", e)
        finally:
            self._connections -= 1
            self._used = time.monotonic()
            writer.close()

    async def _carry(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        tunnel = answers = None
        outgoing = incoming = None
        # What is asked and not answered yet, and how the client said it wants to be
        # logged to: what a tunnel that takes this one's place has to know.
        pending: Set[str] = set()
        mode: Optional[bytes] = None

        async def leave() -> None:
            if incoming is not None:
                incoming.close()
            if answers is not None:
                answers.cancel()
                await asyncio.gather(answers, return_exceptions=True)
            if tunnel is not None:
                await tunnel.close()

        try:
            while True:
                frame = await _frame(reader)
                if frame is None:
                    break
                message = json.loads(frame[1])
                method = message.get("method") if isinstance(message, dict) else None
                if method == STOP_METHOD:
                    if "id" in message:
                        await _write(writer, {"jsonrpc": "2.0", "id": message["id"], "result": {"stopped": True}})
                    self._stopping.set()
                    return
                if method == LOG_MODE:
                    mode = _unanswered(message)
                if tunnel is not None and not pending and not (incoming and incoming.busy) and tunnel.runs_out:
                    # Between two requests, and unseen: a client that is connected all day
                    # is not to lose its connection with every hour's token.
                    await leave()
                    tunnel = answers = None
                if tunnel is None:
                    try:
                        tunnel = await self._open()
                    except RemoteError as e:
                        _logger.error("%s", e)
                        if isinstance(message, dict) and "id" in message:
                            error = {"code": INTERNAL_ERROR, "message": str(e)}
                            await _write(writer, {"jsonrpc": "2.0", "id": message["id"], "error": error})
                        return
                    paths = PathMap([self._root], tunnel.root)
                    outgoing = MappedFrames(request_rewriter(paths, asking))
                    mapped = _answered(answer_rewriter(paths), pending)
                    incoming = Incoming(mapped, writer.write)
                    answers = asyncio.ensure_future(_answers_of(tunnel, writer, incoming))
                    if mode is not None and method != LOG_MODE:
                        await tunnel.send(mode)
                assert outgoing is not None and answers is not None
                if isinstance(message, dict) and "id" in message:
                    pending.add(json.dumps(message["id"]))
                for piece in outgoing.feed(frame[0]):
                    await tunnel.send(piece)
                if answers.done():
                    break
        finally:
            # With its client: what it had asked for is cancelled there, as the
            # daemon cancels what a client that went away had asked of it.
            await leave()


def _unanswered(message: dict) -> bytes:
    """A request as a notification: said again to another tunnel, for no answer the client did not ask for."""
    return b"".join(encode_message({key: value for key, value in message.items() if key != "id"}))


def _answered(rewrite, pending: Set[str]):
    """``rewrite``, noticing which requests the bodies it is given are the answers of."""

    def rewriter(body: bytes) -> bytes:
        pending.discard(answered(body) or "")
        return rewrite(body)

    return rewriter


async def _frame(reader: asyncio.StreamReader):
    """One frame a local client sent, whole, and its body; None at the end of the stream."""
    try:
        head = await reader.readuntil(END)
    except asyncio.IncompleteReadError:
        return None
    except asyncio.LimitOverrunError as e:
        raise FrameError("a message's header does not end") from e
    header = parse_header(head[: -len(END)])
    rest = await reader.readexactly(header.total)
    return head + rest, rest[: header.body]


async def _write(writer: asyncio.StreamWriter, message: dict) -> None:
    writer.write(b"".join(encode_message(message)))
    await writer.drain()


async def _answers_of(tunnel, writer: asyncio.StreamWriter, incoming: Incoming) -> None:
    """Pass on what the server says until it closes the tunnel, and then close the client's end too.

    It sees its connection go, which is what a daemon that went away looks like, and
    does what it does then: ask where the service is, and connect again. Not when this
    is cancelled: another tunnel takes this one's place then, and the client stays.
    """
    try:
        while True:
            data = await tunnel.receive()
            if data is None:
                _logger.info("The server closed a connection: %s", tunnel.why_closed)
                break
            incoming.feed(data)
            await writer.drain()
        await incoming.finish()
        await writer.drain()
    except asyncio.CancelledError:
        raise
    except Exception:
        writer.close()
        raise
    writer.close()


def run(remote_name: str, root: str, state_dir: str) -> int:
    """Be the forwarder, in this process: what ``pc remote forward`` does. Says one line on standard output."""

    def say(text: str) -> None:
        sys.stdout.write(json.dumps(text) + "\n")
        sys.stdout.flush()
        # Whoever started this reads one line, and may be gone by the next.
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)

    async def serve() -> None:
        from partcad_utils.user_config import user_config

        was_named = user_config.is_remote_named() and user_config.remote == remote_name
        await Forwarder(remote_name, root, state_dir, was_named=was_named).serve(lambda: say(READY))

    try:
        asyncio.run(serve())
    except (RemoteError, OSError) as e:
        say(str(e))
        return 1
    except KeyboardInterrupt:
        pass
    return 0
