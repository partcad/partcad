#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Optional HTTP transport for the JSON-RPC service.

``POST /rpc`` carries JSON-RPC 2.0 request/response. The server-to-client
notification stream is delivered over Server-Sent Events at ``GET /events``.
There is no authentication, so it is served to this machine alone (``__main__``
refuses any address but a loopback one), and a loopback address alone is not
that: a page in a browser on this machine reaches one too, under its own name by
DNS rebinding or by simply posting to it. So a request a browser made for a page
- one with an ``Origin`` - and one for a ``Host`` that is not a loopback name are
answered ``403``, whatever they ask (:func:`only_this_machine`). Neither is ever
said by ``curl`` or by a client that is a program. Requests are dispatched in
a worker thread so a long CAD operation does not block the event loop, and
events are marshalled back onto the loop thread-safely.

There are no attachments here (see ``partcad_utils.framing``): a file in an
answer is base64 text, as it always was over HTTP, which is what any HTTP client
of this already reads. ``framing.json_body`` is what writes it so, and a file
handed out from its file (``framing.FileAttachment`` - a render, an export's
kept files) is read and encoded a chunk at a time as it is sent, off the loop,
with the body's length announced first: the daemon never holds one whole, here
any more than on its socket. A file found shorter by then than when the answer
was made cannot be sent whole, and the connection is cut short rather than the
body ending early under its announced length.

**Nothing is encoded on the event loop.** The loop is every client's: an answer
carrying a forty-megabyte file used to be base64-encoded and dumped there, and
every other request and event stream waited for it. An answer is encoded on the
worker thread that produced it, and an event once, on the thread that emitted
it, however many subscribers it then goes to.

**Every event goes to every subscriber**, as it always has: a subscriber does not
say who it is (``GET /events`` takes nothing). And for the same reason everything
asked here is of one connection, as far as the daemon can tell: requests are
served as every transport's are (``dispatch.Dispatch``), one at a time for each
context, and one that names no context is about the last one anybody here loaded. A subscriber that
stops reading is dropped rather than buffered for without limit, by the policy
the socket daemon applies to its connections (``transport.writer``).
"""

import asyncio
import collections
import contextlib
import sys
from typing import Optional

from aiohttp import web

from partcad_utils.framing import AttachmentError, frame_size, json_body, piece_chunks, streamed, to_json
from partcad_utils.server_protocol import is_loopback

from ..rpc.dispatcher import PARSE_ERROR, Dispatcher
from .dispatch import Dispatch, Job, Requests
from .writer import MAX_BACKLOG, WRITE_TIMEOUT


class _Subscriber:
    """One ``GET /events`` stream: the events waiting for it, and whether it was dropped.

    Touched on the loop's thread only.
    """

    def __init__(self, max_backlog: int = MAX_BACKLOG):
        self.events: collections.deque = collections.deque()
        self.ready = asyncio.Event()
        self.backlog = 0
        self.max_backlog = max_backlog
        self.dropped = None

    def put(self, data: bytes) -> None:
        if self.dropped is not None:
            return
        if self.backlog + len(data) > self.max_backlog and self.events:
            self.drop("it stopped reading, and %d MB were waiting for it" % ((self.backlog + len(data)) >> 20))
            return
        self.events.append(data)
        self.backlog += len(data)
        self.ready.set()

    def drop(self, why: str) -> None:
        if self.dropped is None:
            self.dropped = why
            self.events.clear()
            self.backlog = 0
            self.ready.set()
            print("PartCAD service: dropped an event stream: %s" % why, file=sys.stderr, flush=True)


@web.middleware
async def only_this_machine(request: web.Request, handler) -> web.StreamResponse:
    """Refuse what a web page can send here, before anything reads it: see the module's docstring."""
    if request.headers.get("Origin") is not None:
        return web.Response(status=403, text="PartCAD serves no web page: a request with an Origin is refused\n")
    if not is_loopback(request.headers.get("Host")):
        return web.Response(
            status=403, text="PartCAD serves this machine alone: ask for it as localhost or 127.0.0.1\n"
        )
    return await handler(request)


def build_app(session, registry) -> web.Application:
    """Build the aiohttp application serving the JSON-RPC service."""
    app = web.Application(middlewares=[only_this_machine])
    # No traceback in HTTP error responses: this transport has no authentication,
    # so a caller must not be able to read server paths and stack frames by
    # provoking an exception. The traceback is still logged server-side.
    dispatcher = Dispatcher(registry, include_traceback=False)
    subscribers: set = set()
    state: dict[str, Optional[asyncio.AbstractEventLoop]] = {"loop": None}

    def sink(event, payload):
        # Encoded here, once, on the thread that emitted it -- not on the loop,
        # and not once per subscriber.
        data = ("data: %s\n\n" % to_json({"jsonrpc": "2.0", "method": event, "params": payload})).encode("utf-8")
        loop = state["loop"]
        for subscriber in list(subscribers):
            if loop is not None:
                with contextlib.suppress(RuntimeError):
                    # The loop has closed: nobody is listening any more.
                    loop.call_soon_threadsafe(subscriber.put, data)
            else:
                subscriber.put(data)

    session.emitter.set_sink(sink)
    dispatch = Dispatch(dispatcher, session)
    everybody = Requests()

    def answer(body, loop, answered: asyncio.Future) -> None:
        def settle(set_outcome, outcome):
            def settled():
                if not answered.done():
                    set_outcome(outcome)

            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(settled)

        def respond(response):
            # Encoded here, on the thread that served it: the pieces of its JSON,
            # a file among them read as it is sent.
            settle(answered.set_result, json_body(response))

        def finished(job):
            if not job.owed_answer:
                # A notification: an empty object, once it is done.
                settle(answered.set_result, json_body({}))

        job = Job(body, sink, respond, finished)
        dispatch.submit(job, everybody)

    async def handle_rpc(request: web.Request) -> web.StreamResponse:
        loop = asyncio.get_running_loop()
        state["loop"] = loop
        try:
            body = await request.json()
        except Exception:  # pylint: disable=broad-except
            return web.json_response(
                {"jsonrpc": "2.0", "id": None, "error": {"code": PARSE_ERROR, "message": "Parse error"}}
            )
        answered = loop.create_future()
        # Off the loop: whose turn it waits for can take a look at a disk.
        await loop.run_in_executor(None, answer, body, loop, answered)
        pieces = await answered
        if not streamed(pieces):
            # What 'web.json_response' would have sent, minus encoding it here.
            return web.Response(body=b"".join(pieces), content_type="application/json", charset="utf-8")
        resp = web.StreamResponse(status=200)
        resp.content_type = "application/json"
        resp.charset = "utf-8"
        resp.content_length = frame_size(pieces)
        await resp.prepare(request)
        chunks = (chunk for piece in pieces for chunk in piece_chunks(piece))
        try:
            while True:
                # Read and encoded off the loop: a disk is not the loop's to wait for.
                chunk = await loop.run_in_executor(None, next, chunks, None)
                if chunk is None:
                    break
                await resp.write(chunk)
        except AttachmentError as e:
            print("PartCAD service: an answer was cut short: %s" % e, file=sys.stderr, flush=True)
            if request.transport is not None:
                request.transport.close()
            return resp
        await resp.write_eof()
        return resp

    async def handle_events(request: web.Request) -> web.StreamResponse:
        state["loop"] = asyncio.get_running_loop()
        resp = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
            },
        )
        await resp.prepare(request)
        subscriber = _Subscriber()
        subscribers.add(subscriber)
        try:
            while True:
                while not subscriber.events and subscriber.dropped is None:
                    subscriber.ready.clear()
                    await subscriber.ready.wait()
                if subscriber.dropped is not None:
                    break
                data = subscriber.events.popleft()
                subscriber.backlog -= len(data)
                try:
                    # A write waits for the client to take what is buffered; one
                    # that takes nothing for this long has stopped reading.
                    await asyncio.wait_for(resp.write(data), WRITE_TIMEOUT)
                except asyncio.TimeoutError:
                    subscriber.drop("it accepted nothing it was sent for %gs" % WRITE_TIMEOUT)
                    break
        except (asyncio.CancelledError, ConnectionResetError):
            pass
        finally:
            subscribers.discard(subscriber)
        return resp

    app.router.add_post("/rpc", handle_rpc)
    app.router.add_get("/events", handle_events)
    return app


def serve_http(session, registry, host: str, port: int) -> None:
    """Serve the JSON-RPC service over HTTP until interrupted.

    The session already has remote-log forwarding started by ``_build_session``;
    its ``log`` events are delivered to clients over the SSE channel.
    """
    web.run_app(build_app(session, registry), host=host, port=port, print=None)
