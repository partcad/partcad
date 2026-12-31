#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What one client's connection is to the service, whatever carries it: a socket, or a WebSocket.

What a connection said of itself is its own and nobody else's, which is why it is
here and not on the session: whether it reads attachments, whether it wants its log
drawn or as records, what level it logs at, the requests it has made, and the
context it means when it names none. The transport reads frames and hands each to
:meth:`Connection.take`; what goes back is handed to the transport's ``write``, a
whole message at a time and from any thread.
"""

import threading
from typing import Any, Callable, Optional

from partcad_utils.framing import Peer
from partcad_utils.logging_ansi_render import AnsiEventRenderer
from partcad_utils.shows import editor_port

from ..core.cancellation import CANCEL_METHOD
from ..core.events import (
    EVENTS,
    TERMINAL,
    TERMINAL_TEXT,
    forwarded_beside_drawing,
    log_mode_result,
    terminal_params,
)
from ..core.serving import Client, notification
from ..rpc.dispatcher import INVALID_PARAMS
from .dispatch import Dispatch, Job, Requests, client_level, state_level

# "Send me the display, not the records." A client that cannot host the ANSI
# progress state machine -- the VS Code extension, which is TypeScript -- asks
# for this once, right after connecting, and from then on its log events arrive
# as rendered bytes on the ``terminal`` notification instead of as structured
# records on ``log``. Instead of, not as well as: the two carry the same
# information, and sending both would double the traffic to no end.
#
# `"text": true` beside it says the client reads each piece of the drawing as a
# JSON string (`events.TERMINAL_TEXT`) rather than as base64; a client that does
# not say so is one from before, and gets the base64 it reads. The answer
# repeats both, so a client can tell which it got.
LOG_MODE_METHOD = "log.mode"

# "My editor listens here." A client in an editor window -- the extension, or a
# `pc` in one of its terminals -- says which loopback port that window's Digital
# Thread is on, ``{"port": N}``, and the shows of its requests go there rather
# than to the port the daemon's own environment names (#1150): the daemon serves
# every window of its workspace, and each listens on a port of its own. Said
# again, it replaces what was said; a port that is not one forgets it.
VIEWER_PORT_METHOD = "viewer.port"


class Connection:
    """One client, and what it asked.

    ``write`` sends it one message; it may be called from any thread, and an
    OSError or a ValueError of it is a client that has gone. ``begun`` and
    ``ended`` are told of each request, before it is queued and once nothing more
    is written for it.
    """

    def __init__(
        self,
        session: Any,
        dispatch: Dispatch,
        write: Callable[[dict], None],
        client: Optional[Client] = None,
        begun: Optional[Callable[[], None]] = None,
        ended: Optional[Callable[[], None]] = None,
    ):
        self._session = session
        self._dispatch = dispatch
        self._write = write
        self._begun = begun
        self._ended = ended
        # What this client asked for and has not been answered yet: what a
        # `$/cancelRequest` is looked up in, and cancelled wholesale if the
        # client stops being reachable.
        self.requests = Requests(client)
        # What this client has said it reads: whether its files may go as raw
        # attachments rather than as base64 (see 'partcad_utils.framing').
        self.peer = Peer()
        # Per connection, because the ANSI footer is drawn by moving the cursor
        # back over the lines it last wrote: one renderer shared between two
        # clients would have each erasing lines from the other's terminal.
        self._renderer: Optional[AnsiEventRenderer] = None
        # Whether this client reads the drawing as text rather than base64
        # (see `events.terminal_params`); said with `log.mode`.
        self._as_text = False
        # Whether it wants the progress markers and the warnings beside the
        # drawing (see `events.EVENTS`); said with `log.mode` too.
        self._beside = False
        # What this client logs at, said with `log.mode` ('level'); None leaves
        # the daemon's own (review G4 of the D re-check) - held by the session
        # under this connection while it lasts ('state_log_level').
        self._level: Optional[int] = None
        # Where its editor's Digital Thread listens, said with `viewer.port`;
        # None leaves the daemon's own (#1150).
        self.viewer_port: Optional[int] = None
        self._lock = threading.Lock()

    # ---- to the client

    def send(self, event: str, payload: Any) -> None:
        """An event, as it is; nothing where the client has gone."""
        try:
            self._write(notification(event, payload))
        except (OSError, ValueError):
            # The client went away. The renderer's ticking thread outlives the
            # connection by up to one tick, so this is reached in normal
            # operation, not only on a crash.
            pass

    def sink(self, event: str, payload: Any) -> None:
        # Read once: `log.mode` is answered by the reader, which may swap the
        # renderer while a request of this connection is emitting.
        rendering = self._renderer
        if rendering is not None and event == "log":
            # Rendered instead of forwarded. The renderer writes through `send`
            # itself -- from the thread that logged and from its own ticking
            # thread -- so nothing is emitted here; but what the client asked to
            # have beside the drawing goes as it is too.
            rendering.handle(payload)
            if self._beside and forwarded_beside_drawing(payload):
                self.send(event, payload)
            return
        self.send(event, payload)

    def respond(self, response: dict) -> None:
        self._write(response)

    # ---- from the client

    def take(self, request: Any) -> None:
        """Serve one request it sent: at once where it is about the connection, and in its turn otherwise."""
        method = request.get("method") if isinstance(request, dict) else None
        if method == LOG_MODE_METHOD:
            self._log_mode(request)
        elif method == VIEWER_PORT_METHOD:
            self._viewer_port(request)
        elif method == CANCEL_METHOD:
            # A notification, answered by the request it names: at once if that
            # one is still queued, by its handler if it is running (see
            # 'core.cancellation'). Sent as a request it is answered as well,
            # with nothing: JSON-RPC answers every message that has an id, and
            # its sender is waiting.
            self.requests.cancel(request.get("params"))
            if "id" in request:
                self.respond({"jsonrpc": "2.0", "id": request["id"], "result": None})
        else:
            job = Job(request, self.sink, self.respond, self._finish, level=self._level)
            job.viewer_port = self.viewer_port
            self.requests.track(job)
            if self._begun is not None:
                self._begun()
            self._dispatch.submit(job, self.requests)

    def _finish(self, job: Job) -> None:
        self.requests.untrack(job)
        if self._ended is not None:
            self._ended()

    def _log_mode(self, request: dict) -> None:
        # Handled here, so the dispatcher never sees it -- and neither does its
        # parameter checking. JSON-RPC allows `params` to be an array, and `.get`
        # on a list raises, which would take the connection down rather than
        # answer the request.
        params = request.get("params")
        if params is not None and not isinstance(params, dict):
            if "id" in request:
                error = {"code": INVALID_PARAMS, "message": "Invalid params: expected an object"}
                self.respond({"jsonrpc": "2.0", "id": request["id"], "error": error})
            return
        params = params or {}
        if "level" in params:
            # What this client logs at, for its requests to be logged at (see
            # 'dispatch.client_level'): said alone by 'pc', which leaves how this
            # connection is drawn as it is.
            self._level = client_level(params["level"])
            state_level(self._session, self, self._level)
        if set(params) != {"level"}:
            self._as_text = bool(params.get(TERMINAL_TEXT))
            self._beside = bool(params.get(EVENTS))
            with self._lock:
                if params.get("ansi") and self._renderer is None:
                    self._renderer = AnsiEventRenderer(
                        lambda text: self.send(TERMINAL, terminal_params(text, self._as_text))
                    )
                elif not params.get("ansi"):
                    self._stop_rendering()
        if "id" in request:
            result = log_mode_result(self._renderer is not None, self._as_text, self._beside)
            self.respond({"jsonrpc": "2.0", "id": request["id"], "result": result})

    def _viewer_port(self, request: dict) -> None:
        # Handled here for the reason `log.mode` is.
        params = request.get("params")
        self.viewer_port = editor_port(params.get("port")) if isinstance(params, dict) else None
        if "id" in request:
            self.respond({"jsonrpc": "2.0", "id": request["id"], "result": {"port": self.viewer_port}})

    def _stop_rendering(self) -> None:
        rendering, self._renderer = self._renderer, None
        if rendering is not None:
            # A client that disconnects mid-operation leaves a thread redrawing
            # a footer into a closed connection.
            rendering.close()

    def close(self) -> None:
        """The client has gone, or is being let go; whatever it asked for is its transport's to have cancelled."""
        # Its level goes with it: PartCAD logs no lower for a client gone.
        state_level(self._session, self, None)
        with self._lock:
            self._stop_rendering()
