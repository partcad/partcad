#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""``partcad-service-remote-docker``: containers on this machine, for a client elsewhere.

The ``docker`` sandbox mounts the caller's files into a container, which needs
the caller and the container to be on one machine. This service is what removes
that requirement: a client using the ``remote`` sandbox sends its directories and
its command over JSON-RPC, and this picks the container for the image named in
the request, forwards the call to the service inside it, and sends the answer
back.

So it is a proxy and a caretaker, and nothing else. It runs no PartCAD logic, it
holds no context, and it does not know what an analysis is -- it knows images,
containers and requests. The choosing and the retiring live in
``partcad.remote_docker``, where they can be tested without a daemon; what is
here is the wiring to Docker and to the network.

**It gives whoever can reach it the ability to run commands in containers on
this machine.** A request names the image, the requirements and the command,
and the sandbox interpreter runs whatever Python it is handed -- so on a
reachable address this is a remote shell for anybody who can reach the port.

Two things stand between that and a mistake. It binds loopback by default, the
same posture the per-workspace daemon takes and resting on the same assumption:
it is reachable from where you chose to bind it and nowhere else. And it
**refuses to start** on any other address without ``--token`` (or
``PC_REMOTE_SANDBOX_TOKEN``), which every request must then carry as
``Authorization: Bearer <token>``; clients send it by setting
``remoteSandboxToken``. Refused at start-up rather than warned about, because
somebody who passed ``--host 0.0.0.0`` is not going to read the log of a
service that came up and appeared to work.
"""

import argparse
import base64
import hmac
import ipaddress
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast

from partcad import remote_docker, remote_sandbox
from partcad.remote_sandbox import execute
from partcad.remote_sandbox import forward as _forward
from partcad_utils import container_service
from partcad_utils import logging as pc_logging
from partcad_utils import stdio_encoding

# The stdlib rather than a web framework, like the service inside every
# container (`partcad_utils.container_service`): this one ships in the wheel,
# and a wheel dependency is also a thing the frozen bundles have to carry and
# PyInstaller has to be told about (see `dev-tools/pyinstaller/README.md`).
# What is needed here is three JSON-RPC methods over HTTP POST, which is smaller
# than the paperwork of adding a framework to a CAD tool.
#
# They come in either of the container service's dialects, and are forwarded
# in the one they came in: frames from a client of this release, JSON from one
# of an older release, which never asks `GET /` and never sends anything else.


class Handler(BaseHTTPRequestHandler):
    """`execute`, `missing`, `collect`, `deliver`, `tail` and `stop`, over POST, at any path; what it speaks on `GET /`.

    ``pool`` and ``environments`` are set on the server rather than reached
    through module globals, so that the handler is testable against a pool that
    starts nothing.
    """

    protocol_version = "HTTP/1.1"
    # The stdlib's server, carrying what 'main' sets on it: 'pool', 'environments' and 'token'.
    server: Any

    def _authenticated(self) -> bool:
        """Whether this request carries the secret the service was started with.

        No token configured means none is asked for, which is the loopback
        default: nothing off this machine can reach the port, and a secret
        between a machine and itself protects nothing. `main()` is what makes
        that safe -- it refuses to bind anything but loopback without one.

        `compare_digest` rather than `==` because the comparison is against a
        secret and a caller can retry: the natural comparison stops at the first
        differing byte, and the time it takes says how much of the token was
        right.
        """
        token = getattr(self.server, "token", None)
        if not token:
            return True
        offered = self.headers.get("Authorization") or ""
        scheme, _, value = offered.partition(" ")
        if scheme.lower() != "bearer":
            return False
        # Bytes, not text: `compare_digest` refuses two `str` operands unless
        # both are ASCII, and what arrives in a header is whatever the caller
        # sent. This runs before the handler's `try`, so a `TypeError` here is
        # not a 401 -- it is the connection closing with nothing said.
        return hmac.compare_digest(value.strip().encode("utf-8", "replace"), token.encode("utf-8"))

    def do_GET(self):  # noqa: N802 - the name BaseHTTPRequestHandler dispatches to
        """What this service speaks, unauthenticated and running nothing -- as a container's service answers.

        A client asks before its first request, because this service is
        installed on its own machine and need not be the client's release: one
        that says 5 or more takes frames, and one that predates the question
        answers 501, which is an answer too (see `RuntimeJsonRpcClient.protocol`).
        """
        self._reply({"ok": True, "protocol": container_service.PROTOCOL})

    def do_POST(self):  # noqa: N802 - the name BaseHTTPRequestHandler dispatches to
        length = int(self.headers.get("Content-Length") or 0)
        request_id = None
        frames = container_service.is_frame(self.headers.get("Content-Type"))
        if not self._authenticated():
            # Read and discard the body first: this connection is keep-alive
            # (HTTP/1.1), so a body left unread is the next request as far as
            # the parser is concerned.
            self.rfile.read(length)
            pc_logging.warning("Refused an unauthenticated request from %s" % self.address_string())
            self._reply(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32001, "message": "Authentication required"},
                },
                status=401,
            )
            return
        try:
            body = self.rfile.read(length)
            # In frames the payloads are views of this body, and stay that all
            # the way to the container and back: this reads the header, not
            # what the header points at.
            request = container_service.decode_frame(body) if frames else json.loads(body or b"{}")
            request_id = request.get("id")
            params = request.get("params") or {}
            if request.get("method") == "execute":
                result = execute(self.server.pool, self.server.environments, params, frames=frames)
            elif request.get("method") == "missing":
                if not params.get("image"):
                    raise ValueError("'image' is required: it is what decides which container is asked")
                # A request without them is answered with the TypeError it raises.
                digests = cast(list, params.get("digests"))
                result = {"missing": remote_sandbox.missing(self.server.pool, params["image"], digests)}
            elif request.get("method") == "collect":
                # Asked beside an `execute` still running here (the server is
                # threaded): what its command wrote into one of its output
                # directories so far -- a feed's frames (`partcad_utils.feed`).
                files = remote_sandbox.collect(str(params.get("directory") or ""), params.get("live"))
                if not frames:
                    files = dict((name, base64.b64encode(data).decode("ascii")) for name, data in files.items())
                result = {"files": files}
            elif request.get("method") == "deliver":
                # Beside an `execute` still running here: files written into a
                # directory its command was sent - the frames a video drawn as
                # they land reads (`partcad.run_render`).
                written = remote_sandbox.deliver(
                    str(params.get("directory") or ""), params.get("files") or {}, params.get("live")
                )
                if written is None:
                    # Not yet, or no more: what the caller asks again for, not
                    # a failure of this service - answered, and not logged.
                    self._not_running(request_id, "No command running here reads %s" % params.get("directory"), frames)
                    return
                result = {"written": written}
            elif request.get("method") == "stop":
                # Beside an `execute` still running here: the command its caller
                # no longer waits for, stopped rather than left to run to its end.
                if not remote_sandbox.stop(params.get("live")):
                    self._not_running(request_id, "No command running here was given that id", frames)
                    return
                result = {"stopped": True}
            elif request.get("method") == "tail":
                # Beside an `execute` still running here: what a file its command
                # writes holds so far - that video, as it grows.
                found = remote_sandbox.tail(
                    str(params.get("file") or ""), int(params.get("offset") or 0), params.get("live")
                )
                if found is None:
                    self._not_running(request_id, "No command running here writes %s" % params.get("file"), frames)
                    return
                data, size, ident = found
                result = {
                    "data": data if frames else base64.b64encode(data).decode("ascii"),
                    "size": size,
                    "file": ident,
                }
            else:
                raise ValueError(
                    "Unknown method: %r. This service serves 'execute', 'missing', 'collect', 'deliver', 'tail' "
                    "and 'stop'." % request.get("method")
                )
            self._reply({"jsonrpc": "2.0", "id": request_id, "result": result}, frames=frames)
        except remote_sandbox.ContainerError as e:
            # Its code is the container's, and the client acts on some of them
            # -- `MISSING` is "send this and ask again", not a failure.
            pc_logging.warning("Request failed: %s" % e)
            self._reply({"jsonrpc": "2.0", "id": request_id, "error": e.error()}, status=500, frames=frames)
        except Exception as e:
            pc_logging.warning("Request failed: %s" % e)
            self._reply(
                {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32603, "message": str(e)}},
                status=500,
                frames=frames,
            )

    def _not_running(self, request_id, message: str, frames: bool) -> None:
        """'deliver' or 'tail' of a command that is not running here: a refusal of the request, as the container says it."""
        self._reply({"jsonrpc": "2.0", "id": request_id, "error": {"code": -32602, "message": message}}, frames=frames)

    def _reply(self, payload: dict, status: int = 200, frames: bool = False) -> None:
        """``payload``, in the dialect the request came in."""
        if frames:
            parts = container_service.encode_frame(payload)
            content_type, length = container_service.FRAME_TYPE, container_service.frame_length(parts)
        else:
            parts = [json.dumps(payload).encode()]
            content_type, length = "application/json", len(parts[0])
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.end_headers()
        for part in parts:
            self.wfile.write(part)

    def log_message(self, fmt, *args):
        """Through PartCAD's logging rather than onto stderr directly."""
        pc_logging.debug("%s - %s" % (self.address_string(), fmt % args))


def _sweep(pool, environments, every: float) -> None:
    """Retire what nothing is using, forever, in the background."""
    while True:
        time.sleep(every)
        try:
            for lease in pool.retire():
                # The volume stays; what is forgotten is only what this process
                # believed was installed in it, so the next request re-checks.
                environments.forget(lease.image)
                pc_logging.info("Retired the idle container for %s" % lease.image)
        except Exception as e:
            pc_logging.warning("Could not retire containers: %s" % e)


def _loopback(host: str) -> bool:
    """Whether an address reaches this machine and nothing else.

    Every loopback address, not just "127.0.0.1": the whole of 127.0.0.0/8 is
    loopback, "::1" is its IPv6 spelling, and "localhost" is what a person
    actually types. An empty host, or "0.0.0.0", or "::" means *every*
    interface, which is the case this exists to catch, so anything that does
    not parse as a loopback address is treated as reachable.
    """
    if not host:
        return False
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host.lower() in ("localhost", "localhost.localdomain")


def main(argv=None) -> int:
    # Its log is on its standard error, and a service is usually started with
    # that redirected to a file, which on Windows would be in the ANSI code page
    # (see 'partcad_utils.stdio_encoding'). The user's own PYTHONIOENCODING
    # was swept as this module imported 'partcad', so here it is never kept.
    stdio_encoding.configure()
    parser = argparse.ArgumentParser(
        prog="partcad-service-remote-docker",
        description="Run PartCAD sandbox containers on this machine for clients elsewhere.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Address to serve on. The default is loopback, deliberately: this service runs commands. "
        "Any other address requires --token.",
    )
    parser.add_argument("--port", type=int, default=5050, help="Port to serve on.")
    parser.add_argument(
        "--token",
        default=os.environ.get("PC_REMOTE_SANDBOX_TOKEN") or None,
        help="A shared secret every request must carry as 'Authorization: Bearer <token>'. "
        "Required to serve on anything but loopback. Defaults to PC_REMOTE_SANDBOX_TOKEN, so it "
        "need not appear in the process arguments, where anybody on the machine can read it.",
    )
    parser.add_argument(
        "--idle-timeout",
        type=float,
        default=remote_docker.DEFAULT_IDLE_SECONDS,
        help="Seconds a container may go unused before it is retired.",
    )
    args = parser.parse_args(argv)

    pool = remote_docker.ContainerPool(remote_docker.start, idle_seconds=args.idle_timeout)
    # Provisioning reaches a container the same way a forwarded request does,
    # so there is one path to a container and not two.
    environments = remote_sandbox.Environments(
        lambda image, command, lock: _forward(pool, image, command, {"lock": lock}),
        which=lambda image, names: remote_sandbox.which(pool, image, names),
    )

    # A service that starts containers and runs commands in them, reachable
    # from the network and asking nothing of its callers, is a remote shell for
    # whoever can reach the port: a request names the image, the requirements
    # and the command, and the sandbox interpreter runs whatever Python it is
    # given. Loopback is the default for that reason, and anything wider has to
    # come with a way of telling callers apart.
    #
    # Refused at start-up rather than warned about, because the person who
    # passed '--host 0.0.0.0' is not going to be reading the log of a service
    # that came up and appeared to work.
    if not _loopback(args.host) and not args.token:
        pc_logging.error(
            "Refusing to serve on %s without --token (or PC_REMOTE_SANDBOX_TOKEN): this service runs "
            "commands in containers, so a reachable address with no authentication is a shell for "
            "anybody who can reach the port. Serve on 127.0.0.1, or set a token and give it to the "
            "clients as 'remoteSandboxToken'." % args.host
        )
        return 1

    # What 'Handler' reads off its server, set on the stdlib's own.
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.pool = pool  # pyright: ignore[reportAttributeAccessIssue]
    server.environments = environments  # pyright: ignore[reportAttributeAccessIssue]
    server.token = args.token  # pyright: ignore[reportAttributeAccessIssue]

    # A floor as well as a ceiling: '--idle-timeout 0' made the sweep a
    # 'time.sleep(0)' loop that took the pool lock as fast as it could, which is
    # one core for as long as the service runs.
    sweeper = threading.Thread(
        target=_sweep, args=(pool, environments, max(1.0, min(60.0, args.idle_timeout))), daemon=True
    )
    sweeper.start()

    pc_logging.info("Serving containers on %s:%d" % (args.host, args.port))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        # The containers are this process's to clean up: nothing else knows
        # they were started on somebody's behalf.
        for lease in pool.shutdown():
            pc_logging.info("Stopped the container for %s" % lease.image)
    return 0


if __name__ == "__main__":
    sys.exit(main())
