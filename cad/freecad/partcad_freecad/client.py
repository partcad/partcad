#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A framed JSON-RPC client for the standalone ``partcad-json-rpc`` service.

Mirrors ``partcad_client.client`` (a thin client that does not import
``partcad``), with two differences that matter inside FreeCAD:

* the launcher is an explicit path to the frozen executable, not this
  interpreter -- FreeCAD's Python has no PartCAD in it;
* :meth:`JsonRpcClient.call` is serialized with a lock, because the addon issues
  calls from a worker thread while the Qt main thread stays responsive.
"""

import io
import json
import os
import re
import socket
import struct
import subprocess
import sys
import threading
from typing import Callable, Optional

from .framing import read_message, write_message

# Do not pop up a console window for the launcher/service on Windows.
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# Seconds to wait for the local daemon socket to accept a connection.
CONNECT_TIMEOUT = 10.0


class ServiceError(RuntimeError):
    """A JSON-RPC error returned by the service."""

    def __init__(self, error: dict):
        super().__init__(error.get("message", "service error"))
        self.code = error.get("code")
        self.data = error.get("data")


class JsonRpcClient:
    """A framed JSON-RPC client over a single service connection."""

    def __init__(self, read_stream, write_stream, closer: Optional[Callable[[], None]] = None):
        self._read = read_stream
        self._write = write_stream
        self._closer = closer
        # The name of the PartCAD server that answers, where one does ('pc remote').
        # It has none of this machine's files, and so is asked for a file's bytes
        # and never told a path.
        self.remote: Optional[str] = None
        # The configuration of this workspace as `pc` resolved it, to be sent as the
        # session begins: a daemon reads none of a workspace's own files. None from a
        # `pc` that does not say, or where there is none.
        self.user_config: Optional[dict] = None
        # What `pc` has to tell the user, once.
        self.notice: Optional[str] = None
        self._next_id = 0
        self._lock = threading.Lock()

    def call(self, method: str, params=None, on_event: Optional[Callable[[str, object], None]] = None):
        """Send a request; forward notifications to ``on_event`` until the response."""
        with self._lock:
            self._next_id += 1
            request_id = self._next_id
            # Only default when params is absent: an explicit [] or {} is a valid
            # (empty positional / empty named) parameter list and must be preserved.
            request = {"jsonrpc": "2.0", "id": request_id, "method": method}
            request["params"] = {} if params is None else params
            write_message(self._write, request)
            while True:
                message = read_message(self._read)
                if message is None:
                    raise RuntimeError("the PartCAD service closed the connection")
                if message.get("id") == request_id and ("result" in message or "error" in message):
                    if "error" in message:
                        raise ServiceError(message["error"])
                    return message.get("result")
                if "method" in message and "id" not in message and on_event is not None:
                    on_event(message["method"], message.get("params"))

    def close(self) -> None:
        if self._closer is not None:
            try:
                self._closer()
            except Exception:  # pylint: disable=broad-except
                pass
            self._closer = None


def start_daemon(executable: str, cwd: Optional[str] = None, extra_args=()) -> str:
    """Ensure a daemon serves the workspace at ``cwd``; return its socket path."""
    result = subprocess.run(
        [executable, "--socket", *extra_args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
        creationflags=_NO_WINDOW,
    )
    path = next((line.strip() for line in result.stdout.splitlines() if line.strip()), "")
    if not path:
        raise RuntimeError("partcad-json-rpc did not print a socket path: %s" % (result.stderr or "").strip())
    return path


def _peer_uid(sock: socket.socket) -> Optional[int]:
    """The effective uid of the process at the other end of a connected AF_UNIX socket, where the platform says.

    A copy of `partcad_utils.workspace.peer_uid`, which FreeCAD's Python cannot
    import: in a state directory other users can write to, a socket of theirs
    can be put where this user's daemon was looked for, and the kernel's answer
    about the connection is the one that cannot be raced.
    """
    try:
        if hasattr(socket, "SO_PEERCRED"):  # Linux: struct ucred {pid_t pid; uid_t uid; gid_t gid;}
            creds = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            return struct.unpack("3i", creds)[1]
        if sys.platform == "darwin" or "bsd" in sys.platform:  # pragma: no cover - macOS and the BSDs
            # SOL_LOCAL, LOCAL_PEERCRED: struct xucred {u_int cr_version; uid_t cr_uid; ...}
            creds = sock.getsockopt(0, 0x001, 128)
            version, uid = struct.unpack_from("=II", creds)
            return uid if version == 0 else None
    except (OSError, struct.error):
        return None
    return None


def ask_pc(executable: str, cwd: Optional[str] = None, extra_args=()) -> dict:
    """What `pc` says of the workspace at ``cwd``: empty where there is no `pc`, or one that does not know.

    `pc remote use`, or the repository itself, gives a workspace to a PartCAD server, and
    `pc`, beside the service in every installation, is what knows: ``endpoint`` is the
    endpoint of this machine that leads there, None for a workspace this machine serves.
    ``userConfig`` is the configuration a session of this workspace begins with, and
    ``notice`` what the user is to be told. Raises RuntimeError where the server cannot be
    used -- to be shown, and not worked around with a service of this machine, which has
    other files.
    """
    pc = os.path.join(os.path.dirname(executable), "pc" + (".exe" if os.name == "nt" else ""))
    if not os.path.isfile(pc):
        return {}
    result = subprocess.run(
        [pc, "--no-ansi", *extra_args, "daemon", "start", "--only-remote", "--json"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        creationflags=_NO_WINDOW,
    )
    if result.returncode == 2:
        # A usage error: a 'pc' from before there were remotes.
        return {}
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "the PartCAD server of this workspace cannot be used")
    try:
        said = json.loads(result.stdout)
    except ValueError as e:
        # Not quoted: what it says can have a credential in it.
        raise RuntimeError("'pc daemon start' did not say how this workspace is served") from e
    return said if isinstance(said, dict) else {}


def remote_name(endpoint: str) -> str:
    """The name of the remote an endpoint leads to: it ends in ``remote-<name>``, as `partcad_client.daemon` makes it."""
    base = os.path.basename(endpoint.replace("\\", "/"))
    return re.sub(r"\.socket$", "", base.partition("remote-")[2])


def _connect_endpoint(path: str) -> JsonRpcClient:
    if path.startswith("\\\\.\\pipe\\"):  # Windows named pipe  # pragma: no cover - Windows only
        # Only a server's: 'connect' takes the stdio service for a workspace of
        # this machine on Windows. Buffered: a read from a pipe returns what
        # has arrived so far, and 'read_message' takes a body shorter than its
        # length for the end of the stream. A buffered reader reads on until it
        # has the whole length.
        raw = open(path, "r+b", buffering=0)
        stream = io.BufferedRWPair(raw, raw)
        return JsonRpcClient(stream, stream, closer=stream.close)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    # Bound the connect: the daemon is local and answers immediately or not at
    # all, so a hang here means a stale socket, not slow work. The deadline is
    # then cleared for the session -- PartCAD operations legitimately run for
    # minutes (cloning a repository, building a sandbox, running a CAD script),
    # and a read deadline would abort them mid-flight.
    sock.settimeout(CONNECT_TIMEOUT)
    try:
        sock.connect(path)
        # Who answered, before anything is sent: see `_peer_uid`.
        uid = _peer_uid(sock)
        if uid is None:
            # The path's checks alone cannot rule out a socket put there by
            # someone else, so a daemon whose user cannot be told is refused.
            raise RuntimeError("cannot tell which user runs the PartCAD daemon at %s, so nothing is sent to it" % path)
        if uid != os.geteuid():
            raise RuntimeError(
                "the PartCAD daemon at %s runs as user %d, not as this user (%d), so nothing is sent to it"
                % (path, uid, os.geteuid())
            )
    except BaseException:
        sock.close()
        raise
    sock.settimeout(None)
    stream = sock.makefile("rwb")

    def closer():
        try:
            stream.close()
        finally:
            sock.close()

    return JsonRpcClient(stream, stream, closer=closer)


def _connect_stdio(executable: str, cwd: Optional[str], extra_args) -> JsonRpcClient:
    proc = subprocess.Popen(
        [executable, "--stdio", *extra_args],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        cwd=cwd,
        creationflags=_NO_WINDOW,
    )
    stdin, stdout = proc.stdin, proc.stdout
    assert stdin is not None and stdout is not None  # both are pipes

    def closer():
        # Closing stdin is what asks the service to exit; the rest is making
        # sure it is actually gone and its pipes are released. A killed child
        # still has to be waited on to be reaped, and the read pipe is the one
        # the client held, so nothing else will close it.
        try:
            stdin.close()
        except Exception:  # pylint: disable=broad-except
            pass
        try:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        except Exception:  # pylint: disable=broad-except
            pass
        finally:
            try:
                stdout.close()
            except Exception:  # pylint: disable=broad-except
                pass

    return JsonRpcClient(stdout, stdin, closer=closer)


def connect(executable: str, cwd: Optional[str] = None, extra_args=()) -> JsonRpcClient:
    """Connect to the PartCAD service for the package directory ``cwd``.

    A workspace given to a PartCAD server (`pc remote use`) is served by it, and by
    nothing else: a server that cannot be reached is an error. Otherwise prefers the
    shared per-workspace daemon (a warm context, shared with the CLI and the VS Code
    extension), falling back to a private one-shot service over stdin/stdout when the
    daemon cannot be started.
    """
    said = ask_pc(executable, cwd, extra_args)
    remote = said.get("endpoint")
    if remote is not None:
        connection = _connect_endpoint(remote)
        connection.remote = remote_name(remote)
    else:
        connection = _connect_here(executable, cwd, extra_args)
    connection.user_config = said.get("userConfig")
    connection.notice = said.get("notice")
    return connection


def _connect_here(executable: str, cwd: Optional[str], extra_args) -> JsonRpcClient:
    if os.name != "nt":
        try:
            return _connect_endpoint(start_daemon(executable, cwd, extra_args))
        except Exception:  # pylint: disable=broad-except
            pass  # fall back to a one-shot stdio service
    return _connect_stdio(executable, cwd, extra_args)
