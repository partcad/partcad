#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""One tunnel: a client's connection carried to a worker, and what is decided of each message on the way.

Section 5.4 of ``docs/design/server.md``. Client to worker, each frame is held whole
and its method looked up: a call the caller's role does not include is answered
here and never reaches the worker, a ``server.`` method is the gateway's own, and
anything else is forwarded **byte for byte**. Worker to client, frames are passed
on as they arrive, delimited only so that an answer of the gateway's is never
written into the middle of one, and read only for the request each answers and
whether it failed, which is what the audit log says.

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
from typing import Any, Awaitable, Callable, Dict, Optional, Protocol, Set

from partcad_utils import server_policy
from partcad_utils.frame_stream import FrameError, FrameTooLarge
from partcad_utils.framing import encode_message
from partcad_utils.server_protocol import CLOSE_CREDENTIAL_EXPIRED, FORBIDDEN

from . import audit
from .auth import Principal
from .frames import AnswerFrames, RequestFrame, RequestFrames
from .workers import READ_SIZE, Connection

_logger = logging.getLogger("partcad_server")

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
CLOSE_WORKER_GONE = 1011

# How long a client may take nothing of what it is sent. The worker's writer gives
# up on a connection that stopped reading after a minute; this is the same bound
# for what the gateway itself is holding.
SEND_SECONDS = 90.0


class Channel(Protocol):
    """A client's end: the WebSocket, or what stands in for one in a test."""

    async def send_bytes(self, data: bytes) -> Any: ...

    async def close(self, *, code: int = CLOSE_OK, message: bytes = b"") -> Any: ...


class ServerError(Exception):
    """A gateway's method refuses: a JSON-RPC error with this code."""

    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.data = data


# Answers a 'server.' method: its result, or :class:`ServerError`.
Methods = Callable[[str, Any], Awaitable[Any]]


def refusal(method: Any, params: Any, role: Optional[str]) -> Optional[str]:
    """Why ``role`` may not make this call of a worker, or None if it may."""
    required = server_policy.required_role(method, params)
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
    """A message's body, read as the worker reads it (``framing.decode_body``), or :class:`FrameError`."""
    try:
        return json.loads(body)
    except (ValueError, RecursionError) as e:
        raise FrameError("the body of a message is not JSON") from e


class Tunnel:
    """One client connection: its principal, its role on the workspace, its worker, and its requests."""

    def __init__(
        self,
        channel: Channel,
        principal: Principal,
        role: Callable[[], Optional[str]],
        methods: Methods,
        record: Callable[..., None],
        max_request_size: int,
        max_age: float,
        worker: Optional[Connection] = None,
        workspace: Optional[str] = None,
    ):
        self.workspace = workspace
        self.auth = principal.auth
        # The listener it came by ('app.Listening').
        self.listening: Any = None
        self._channel = channel
        self._principal = principal
        self._role = role
        self._methods = methods
        self._record = record
        self._worker = worker
        self._frames = RequestFrames(max_request_size)
        self._until = time.monotonic() + max_age
        # Written by the relay of the worker's frames, and by the answers made
        # here: one whole frame at a time.
        self._sending = asyncio.Lock()
        # What was forwarded and is not answered yet, by its id as JSON: the method
        # and when it was sent.
        self._pending: Dict[str, tuple] = {}
        self._own = 0
        # The answers being made here: one can take as long as a clone does, and the
        # tunnel goes on meanwhile.
        self._answering: Set["asyncio.Task[None]"] = set()
        self._idle = asyncio.Event()
        self._idle.set()
        self._leaving: Optional[int] = None
        self._left = asyncio.Event()

    @property
    def has_worker(self) -> bool:
        return self._worker is not None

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

    async def left(self) -> int:
        """Wait until a tunnel told to :meth:`leave` owes nothing; the code it is to be closed with."""
        await self._left.wait()
        return self._leaving if self._leaving is not None else CLOSE_OK

    # ---- client to worker

    async def receive(self, data: bytes) -> None:
        """Take what the client sent. Raises :class:`FrameError` where it is not the protocol."""
        for frame in self._frames.feed(data):
            await self._request(frame)

    async def _request(self, frame: RequestFrame) -> None:
        request = decode(frame.body)
        if not isinstance(request, dict) or not isinstance(request.get("method"), str):
            # A batch, an answer, or nothing: the daemon serves none of them, and
            # one that is not understood here is not passed on.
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
                expired = self._leaving == CLOSE_CREDENTIAL_EXPIRED
                self._record(audit.DENY, **said)
                why = "The credential this connection was opened with is no longer good: connect again"
                if owed:
                    code = FORBIDDEN if expired else INTERNAL_ERROR
                    await self._refuse(request_id, code, why if expired else "The server is stopping: connect again")
                return

        if server_policy.is_server_method(method):
            # Counted before the next request is read, as a forwarded one is.
            self._own += 1
            self._settle()
            answering = asyncio.ensure_future(self._answer_here(method, params, owed, request_id))
            self._answering.add(answering)
            answering.add_done_callback(self._answering.discard)
            return
        if self._worker is None:
            if owed:
                message = "No workspace is on this connection, which answers the server's own methods: '%s'" % method
                await self._refuse(request_id, METHOD_NOT_FOUND, message[:300])
            return
        refused = refusal(method, params, self._role())
        if refused is not None:
            self._record(audit.DENY, **said)
            if owed:
                await self._refuse(request_id, FORBIDDEN, refused)
            return

        if owed:
            self._pending[_key(request_id)] = (method, request_id, time.monotonic())
            self._settle()
        else:
            self._record(audit.CALL, outcome=audit.SENT, **said)
        self._worker.writer.write(frame.raw)
        await self._worker.writer.drain()

    def _still_good(self) -> bool:
        return self._principal.valid() and time.monotonic() < self._until

    async def _answer_here(self, method: str, params: Any, owed: bool, request_id: Any) -> None:
        began = time.monotonic()
        code = None
        fields = {"method": method, "id": request_id, **subject(method, params)}
        try:
            try:
                message = {"jsonrpc": "2.0", "id": request_id, "result": await self._methods(method, params)}
            except ServerError as e:
                code = e.code
                error = {"code": e.code, "message": str(e), **({} if e.data is None else {"data": e.data})}
                message = {"jsonrpc": "2.0", "id": request_id, "error": error}
            except asyncio.CancelledError:
                self._record(audit.CALL, outcome=audit.CANCELLED, ms=_ms(began), **fields)
                raise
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
                # A client that has gone is noticed by whoever reads from it.
                with suppress(OSError, asyncio.TimeoutError, RuntimeError):
                    await self._send_message(message)
        finally:
            self._own -= 1
            self._settle()

    async def _refuse(self, request_id: Any, code: int, message: str) -> None:
        await self._send_message({"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}})

    async def _send_message(self, message: dict) -> None:
        async with self._sending:
            await self._send(b"".join(encode_message(message)))

    async def _send(self, data: bytes) -> None:
        await asyncio.wait_for(self._channel.send_bytes(data), SEND_SECONDS)

    # ---- worker to client

    async def relay_answers(self) -> None:
        """Pass on what the worker sends, until it closes the connection."""
        assert self._worker is not None
        frames = AnswerFrames()
        holding = False
        try:
            while True:
                data = await self._worker.reader.read(READ_SIZE)
                if not data:
                    return
                for piece in frames.feed(data):
                    if not holding:
                        await self._sending.acquire()
                        holding = True
                    await self._send(piece.data)
                    if piece.last:
                        self._sending.release()
                        holding = False
                        if piece.answer is not None:
                            self._answered(piece.answer.id, piece.answer.code)
        finally:
            if holding:
                self._sending.release()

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
        """Record what the connection ended without an answer to: the worker cancels it as its client goes."""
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
        with suppress(Exception):
            await asyncio.wait_for(self._channel.close(code=code, message=message.encode("utf-8")[:120]), 10)


def _ms(began: float) -> int:
    return int((time.monotonic() - began) * 1000)


def _key(request_id: Any) -> str:
    """An id as a key: 1 and "1" are two requests, and an id can be anything at all."""
    return json.dumps(request_id, sort_keys=True)


async def carry(tunnel: Tunnel, incoming: Awaitable[int]) -> None:
    """Run one tunnel to its end, whichever end it is, and close it.

    ``incoming`` feeds the tunnel what its client sends and answers with the code
    to close with once the client is done. The tunnel ends with the first of: the
    client, the worker, or having been told to :meth:`Tunnel.leave`.
    """
    client = asyncio.ensure_future(incoming)
    leaving = asyncio.ensure_future(tunnel.left())
    tasks: set = {client, leaving}
    worker = None
    if tunnel.has_worker:
        worker = asyncio.ensure_future(tunnel.relay_answers())
        tasks.add(worker)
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
            except (OSError, asyncio.TimeoutError):
                code, message = CLOSE_WORKER_GONE, "the worker of this workspace closed the connection"
        elif leaving in done:
            code = leaving.result()
        else:
            code, message = CLOSE_WORKER_GONE, "the worker of this workspace closed the connection"
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await tunnel.give_up()
        tunnel.abandon()
        await tunnel.close(code, message)
