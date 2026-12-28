#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""One client's connection to the server: what is decided of each message, and what is owed for it.

Section 5.4 of ``docs/design/server.md``. Each frame a client sends is held whole,
read once, and its method looked up: a call the caller's role does not include is
answered here and nothing of it is served, a ``server.`` method is the server's
own, and anything else is served by the daemon this server is, held to the
connection's policy (``daemon.Daemon``). What the daemon answers is seen on its way
out for the request it is of and whether it failed, which is what the audit log says.

A credential is looked at again between requests (section 8.3): once it is no
longer good the next request is refused, what is already running is finished, and
the tunnel is closed with ``4401``.
"""

import asyncio
import json
import logging
import re
import time
from contextlib import suppress
from typing import Any, Awaitable, Callable, Dict, Optional, Protocol

from partcad_utils import server_policy
from partcad_utils.frame_stream import FrameError, FrameTooLarge
from partcad_utils.framing import encode_message, observe
from partcad_utils.server_protocol import (
    CLOSE_CREDENTIAL_EXPIRED,
    CLOSE_RESTARTING,
    FORBIDDEN,
    RESTARTING,
    RESTARTING_EVENT,
)

from ..transport.async_writer import AsyncWriter
from ..transport.connection import Connection
from . import audit
from .auth import Principal
from .daemon import Leaving
from .frames import RequestFrame, RequestFrames

_logger = logging.getLogger("partcad_service_json_rpc.server")

# A workspace's name, as the configuration's schema has it.
_WORKSPACE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}")

# JSON-RPC's own.
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
# What a cancelled request is answered with ('partcad_service_json_rpc.core.cancellation').
REQUEST_CANCELLED = -32800
# What the daemon answers a request with that cannot be done as asked, and it says why.
USAGE_ERROR = -32002
CANCEL_METHOD = "$/cancelRequest"

# WebSocket close codes.
CLOSE_OK = 1000
CLOSE_GOING_AWAY = 1001
CLOSE_PROTOCOL_ERROR = 1002
CLOSE_TOO_LARGE = 1009

# How long a connection being closed waits for what it still has to be sent.
FLUSH_SECONDS = 10.0

# What the daemon's reader answers a client of this machine, and nobody else: this
# process is stopped by whoever keeps it running, where it runs.
_NOT_FROM_AFAR = ("daemon.stop", "daemon.settings")


def not_from_afar(method: str) -> bool:
    """Whether ``method`` is of a daemon's process and nobody's to ask of a server, whatever their role."""
    return method in _NOT_FROM_AFAR


class Channel(Protocol):
    """A client's end: the WebSocket, or what stands in for one in a test."""

    async def send_bytes(self, data: bytes) -> Any: ...

    async def close(self, *, code: int = CLOSE_OK, message: bytes = b"") -> Any: ...

    def abort(self) -> None:
        """End it now, whatever is on its way."""


class _ChannelWriter:
    """A channel as :class:`AsyncWriter` writes: what was written is sent as it is drained."""

    def __init__(self, channel: Channel):
        self._channel = channel
        self._written = bytearray()

    def write(self, data: Any) -> None:
        self._written += data

    async def drain(self) -> None:
        if self._written:
            data, self._written = bytes(self._written), bytearray()
            await self._channel.send_bytes(data)

    @property
    def transport(self) -> "_ChannelWriter":
        return self

    def abort(self) -> None:
        self._channel.abort()


class ServerError(Exception):
    """A method of the server's refuses: a JSON-RPC error with this code."""

    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.data = data


class Then:
    """A result that something follows from: ``then`` is called once its caller has been sent it."""

    def __init__(self, result: Any, then: Callable[[], None]):
        self.result = result
        self.then = then


# Answers a method of the server's own: its result, a :class:`Then` of it, or :class:`ServerError`.
Methods = Callable[[str, Any], Awaitable[Any]]


def refusal(method: Any, params: Any, role: Optional[str], read_only: bool = False) -> Optional[str]:
    """Why ``role`` may not make this call of the daemon, or None if it may.

    On a workspace that is ``read_only`` everybody is a viewer to the daemon, whatever
    they are to the server.
    """
    required = server_policy.required_role(method, params)
    if read_only and role is not None and not server_policy.includes(server_policy.VIEWER, required):
        return (
            "'%s'%s would write into this workspace, or into what the server keeps of it, and it is read-only here"
            % (
                str(method)[:128],
                " asked this way" if method in server_policy.METHOD_ACCESS and _depends(method) else "",
            )
        )
    if server_policy.includes(role, required):
        return None
    return "'%s'%s needs the role '%s' on this workspace, and you hold '%s'" % (
        str(method)[:128],
        " asked this way" if method in server_policy.METHOD_ACCESS and _depends(method) else "",
        required,
        role or "none",
    )


def _depends(method: str) -> bool:
    return server_policy.required_role(method, {}) != server_policy.METHOD_ACCESS[method] or (
        server_policy.required_role(method, {"inline": True}) != server_policy.METHOD_ACCESS[method]
    )


def subject(method: str, params: Any) -> Dict[str, str]:
    """The workspace a 'server.workspace.' method is about, for the audit log: it is not the connection's."""
    name = params.get("name") if isinstance(params, dict) and method.startswith("server.workspace.") else None
    return {"workspace": name} if isinstance(name, str) and _WORKSPACE_NAME.fullmatch(name) else {}


def decode(body: bytes) -> Any:
    """A message's body as data, or :class:`FrameError`."""
    try:
        return json.loads(body)
    except (ValueError, RecursionError) as e:
        raise FrameError("the body of a message is not JSON") from e


class Tunnel:
    """One client connection: its principal, its role on the workspace, and its requests.

    ``connect`` opens its end in the daemon (``Daemon.connect``), with what writes to
    this client; None for a connection to no
    workspace, which has the server's own methods alone.
    """

    def __init__(
        self,
        channel: Channel,
        principal: Principal,
        role: Callable[[], Optional[str]],
        methods: Methods,
        record: Callable[..., None],
        max_request_size: int,
        max_age: float,
        connect: Optional[Callable[..., Connection]] = None,
        workspace: Optional[str] = None,
        read_only: Callable[[], bool] = lambda: False,
    ):
        self.workspace = workspace
        self.auth = principal.auth
        # The listener it came by ('app.Listening').
        self.listening: Any = None
        self._channel = channel
        self._principal = principal
        self._role = role
        self._read_only = read_only
        self._methods = methods
        self._record = record
        self._frames = RequestFrames(max_request_size)
        self._until = time.monotonic() + max_age
        self._loop = asyncio.get_running_loop()
        # Set once the client can be sent nothing more, however that was found out.
        self._gone = asyncio.Event()
        # Everything this client is sent, the daemon's messages and the answers made
        # here, one whole message at a time.
        self._out = AsyncWriter(_ChannelWriter(channel), on_drop=self._dropped)
        self.connection = connect(self._write_served) if connect is not None else None
        # What was handed to the daemon and is not answered yet, by its id as JSON:
        # the method and when it came.
        self._pending: Dict[str, tuple] = {}
        self._own = 0
        # The answers being made here, and the ids of the ones that are owed: one can take
        # as long as a clone does, and the tunnel goes on meanwhile.
        self._answering: Dict["asyncio.Task[None]", list] = {}
        # The time of what is still running is up: what comes of it is nobody's.
        self._answers_no_more = False
        self._idle = asyncio.Event()
        self._idle.set()
        self._leaving: Optional[int] = None
        self._left = asyncio.Event()

    # ---- to the client

    def _write(self, message: dict) -> None:
        """Send the client a message; from any thread, and encoded on that one."""
        connection = self.connection
        attachments = connection is not None and connection.peer.attachments
        self._out.put_threadsafe(encode_message(message, attachments))

    def _write_served(self, message: dict) -> None:
        """The same, of the daemon's: an answer settles its request as it is queued, in one step of the loop.

        Settled before, the tunnel could be closed ahead of it; after, the client could
        ask the next thing first, and the audit log have the two the other way round.
        """
        if "method" in message:
            self._write(message)
            return
        connection = self.connection
        frame = encode_message(message, connection is not None and connection.peer.attachments)
        error = message.get("error")
        code = error.get("code", INTERNAL_ERROR) if isinstance(error, dict) else None

        def answer() -> None:
            if self._answers_no_more:
                return
            self._out.put(frame)
            self._answered(message.get("id"), code)

        with suppress(RuntimeError):
            # The loop has closed: there is nobody to tell.
            self._loop.call_soon_threadsafe(answer)

    def _dropped(self, why: str) -> None:
        _logger.info("Dropped the connection of '%s': %s", self._principal.id, why)
        self._gone.set()

    async def gone(self) -> None:
        await self._gone.wait()

    # ---- what this tunnel owes

    @property
    def busy(self) -> bool:
        return bool(self._pending) or self._own > 0

    def _settle(self) -> None:
        if self.busy:
            self._idle.clear()
            return
        self._idle.set()
        if self._leaving is not None:
            self._left.set()

    def leave(self, code: int) -> None:
        """Close once nothing is being served: refuse what is asked from now on, and finish what was."""
        if self._leaving is None:
            self._leaving = code
        self._settle()

    def restarting(self, node: str, seconds: float) -> None:
        """The server is about to go, to come back or not: tell the client, who can ask another, and :meth:`leave`."""
        told = {"node": node, "seconds": round(seconds, 1), "retry": True}
        self._write({"jsonrpc": "2.0", "method": RESTARTING_EVENT, "params": told})
        self._leaving = CLOSE_RESTARTING
        self._settle()

    def give_back(self, why: str) -> None:
        """Answer what there was no time for, so that whoever asked can ask it elsewhere; it is stopped after this."""
        # How what is stopped ends is nobody's to be told.
        self._answers_no_more = True
        for method, request_id, began in self._pending.values():
            self._record(audit.CALL, method=method, id=request_id, outcome=audit.ERROR, code=RESTARTING, ms=_ms(began))
            self._write(_error(request_id, RESTARTING, why))
        self._pending.clear()
        for answering, owed in self._answering.items():
            for request_id in owed:
                self._write(_error(request_id, RESTARTING, why))
            answering.cancel()
        self._settle()

    async def left(self) -> int:
        """Wait until a tunnel told to :meth:`leave` owes nothing; the code it is to be closed with."""
        await self._left.wait()
        return self._leaving if self._leaving is not None else CLOSE_OK

    # ---- from the client

    async def receive(self, data: bytes) -> None:
        """Take what the client sent. Raises :class:`FrameError` where it is not the protocol."""
        for frame in self._frames.feed(data):
            await self._request(frame)

    async def _request(self, frame: RequestFrame) -> None:
        request = frame.message()
        if not isinstance(request, dict) or not isinstance(request.get("method"), str):
            # A batch, an answer, or nothing: the daemon serves none of them.
            request_id = request.get("id") if isinstance(request, dict) else None
            await self._refuse(request_id, INVALID_REQUEST, "Invalid Request")
            return
        method, params, owed, request_id = request["method"], request.get("params"), "id" in request, request.get("id")
        said = {"method": method, "id": request_id}

        if method != CANCEL_METHOD:
            # A cancellation is of a request this tunnel already carries, and is
            # taken whatever became of the credential since.
            if self._leaving is None and not self._still_good():
                self.leave(CLOSE_CREDENTIAL_EXPIRED)
            if self._leaving is not None:
                self._record(audit.DENY, **said)
                if owed:
                    await self._refuse(request_id, *_NO_MORE.get(self._leaving, _STOPPING))
                return

        if server_policy.answered_by_the_server(method):
            # Counted before the next request is read, as any other is.
            self._own += 1
            self._settle()
            answering = asyncio.ensure_future(self._answer_here(method, params, owed, request_id))
            self._answering[answering] = [request_id] if owed else []
            answering.add_done_callback(lambda done: self._answering.pop(done, None))
            return
        if self.connection is None:
            if owed:
                message = "No workspace is on this connection, which answers the server's own methods: '%s'" % method
                await self._refuse(request_id, METHOD_NOT_FOUND, message[:300])
            return
        refused = refusal(method, params, self._role(), self._read_only())
        if refused is not None:
            self._record(audit.DENY, **said)
            if owed:
                await self._refuse(request_id, FORBIDDEN, refused)
            return

        if not_from_afar(method):
            self._record(audit.CALL, outcome=audit.ERROR, code=USAGE_ERROR, **said)
            if owed:
                message = "'%s' is for a daemon of one's own: a PartCAD server is stopped where it runs" % method
                await self._refuse(request_id, USAGE_ERROR, message)
            return

        # What the frame's header says of its sender: whether files may go to it as they are.
        observe(frame.headers, self.connection.peer)
        if owed:
            self._pending[_key(request_id)] = (method, request_id, time.monotonic())
            self._settle()
        else:
            self._record(audit.CALL, outcome=audit.SENT, **said)
        self.connection.take(request)

    def _still_good(self) -> bool:
        return self._principal.valid() and time.monotonic() < self._until

    async def _answer_here(self, method: str, params: Any, owed: bool, request_id: Any) -> None:
        began = time.monotonic()
        code = then = None
        fields = {"method": method, "id": request_id, **subject(method, params)}
        try:
            try:
                result = await self._methods(method, params)
                if isinstance(result, Then):
                    result, then = result.result, result.then
                message = {"jsonrpc": "2.0", "id": request_id, "result": result}
            except ServerError as e:
                code = e.code
                error = {"code": e.code, "message": str(e), **({} if e.data is None else {"data": e.data})}
                message = {"jsonrpc": "2.0", "id": request_id, "error": error}
            except asyncio.CancelledError:
                self._record(audit.CALL, outcome=audit.CANCELLED, ms=_ms(began), **fields)
                raise
            except Leaving:
                # It waited for a turn there will not be.
                code = RESTARTING
                message = _error(request_id, code, NO_TIME)
            except Exception:  # pylint: disable=broad-except
                _logger.exception("'%s' failed", method)
                code = INTERNAL_ERROR
                error = {"code": code, "message": "The server failed to answer; its log says why"}
                message = {"jsonrpc": "2.0", "id": request_id, "error": error}
            fields["ms"] = _ms(began)
            if code == FORBIDDEN:
                self._record(audit.DENY, **fields)
            elif code is not None:
                self._record(audit.CALL, outcome=audit.ERROR, code=code, **fields)
            else:
                self._record(audit.CALL, outcome=audit.OK, **fields)
            if owed:
                self._write(message)
            if then is not None:
                # Behind the answer, which the loop writes first.
                self._loop.call_soon(then)
        finally:
            self._own -= 1
            self._settle()

    async def _refuse(self, request_id: Any, code: int, message: str) -> None:
        self._write(_error(request_id, code, message))

    # ---- what the daemon answered

    def _answered(self, request_id: Any, code: Optional[int]) -> None:
        pending = self._pending.pop(_key(request_id), None)
        if pending is None:
            return
        method, request_id, began = pending
        fields = {"method": method, "id": request_id, "ms": _ms(began)}
        if code is None:
            self._record(audit.CALL, outcome=audit.OK, **fields)
        elif code == REQUEST_CANCELLED:
            self._record(audit.CALL, outcome=audit.CANCELLED, **fields)
        else:
            self._record(audit.CALL, outcome=audit.ERROR, code=code, **fields)
        self._settle()

    def abandon(self) -> None:
        """Record what the connection ended without an answer to: it is cancelled as its client goes."""
        for method, request_id, began in self._pending.values():
            self._record(audit.CALL, method=method, id=request_id, outcome=audit.CANCELLED, ms=_ms(began))
        self._pending.clear()
        self._settle()

    async def give_up(self) -> None:
        """End the answers being made here: nobody is left to be told them."""
        for answering in list(self._answering):
            answering.cancel()
        await asyncio.gather(*self._answering, return_exceptions=True)

    async def close(self, code: int = CLOSE_OK, message: str = "") -> None:
        await self._out.close(FLUSH_SECONDS)
        with suppress(Exception):
            await asyncio.wait_for(self._channel.close(code=code, message=message.encode("utf-8")[:120]), 10)


# What is asked of a tunnel that takes nothing more is answered with, by the code it is to be closed with.
NO_TIME = "The server is stopping, and did not finish this: ask again, of another server or of this one once it is back"
# The workspace is another's now, or nobody's ('Gateway.reconfigure').
_STOPPING = (INTERNAL_ERROR, "The server serves this workspace no more as it did: connect again")
_NO_MORE = {
    CLOSE_CREDENTIAL_EXPIRED: (
        FORBIDDEN,
        "The credential this connection was opened with is no longer good: connect again",
    ),
    CLOSE_RESTARTING: (RESTARTING, NO_TIME),
}


def _error(request_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _ms(began: float) -> int:
    return int((time.monotonic() - began) * 1000)


def _key(request_id: Any) -> str:
    """An id as a key: 1 and "1" are two requests, and an id can be anything at all."""
    return json.dumps(request_id, sort_keys=True)


async def carry(tunnel: Tunnel, incoming: Awaitable[int]) -> None:
    """Run one tunnel to its end, whichever end it is, and close it.

    ``incoming`` feeds the tunnel what its client sends and answers with the code
    to close with once the client is done. The tunnel ends with the first of: the
    client, the client being found gone, or having been told to :meth:`Tunnel.leave`.
    """
    client = asyncio.ensure_future(incoming)
    leaving = asyncio.ensure_future(tunnel.left())
    gone = asyncio.ensure_future(tunnel.gone())
    tasks: set = {client, leaving, gone}
    code, message = CLOSE_OK, ""
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if client in done:
            try:
                code = client.result()
            except FrameTooLarge as e:
                code, message = CLOSE_TOO_LARGE, str(e)
            except FrameError as e:
                code, message = CLOSE_PROTOCOL_ERROR, str(e)
        elif leaving in done:
            code = leaving.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await tunnel.give_up()
        tunnel.abandon()
        await tunnel.close(code, message)
