#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Threaded JSON-RPC server over an AF_UNIX socket.

This is what the per-workspace daemon serves. Every connection is a bidirectional
JSON-RPC endpoint using the same ``Content-Length`` framing as the stdio channel.
A single shared warm :class:`Session` backs all connections, and requests are
served one at a time by one thread (``dispatch.Dispatch``); while a request is
handled the session emitter is bound to the calling connection's writer, so
events (logs, items, stats, prompts) are routed back to that client only.

Each connection has a thread that reads it and a thread that writes it
(``writer.SocketWriter``), and neither waits for a request to be served: the
reader goes on reading, which is how a ``$/cancelRequest`` reaches a request
that is queued or running (``core.cancellation``), and the writer sends what is
queued for its client at whatever pace that client reads -- so a client that
stops reading delays nobody else, and is dropped if it does not start again.

The server can also be asked to :meth:`~SocketServer.restart`: it stops
listening, lets every connection finish what it is doing, tells each one to
reconnect, and only then returns -- see ``config_restart`` for why, and for what
it owes a connection that is in the middle of a request.

``daemon.stop`` and ``log.mode`` are handled at the transport level rather than
by the dispatcher: they are properties of the *connection*, and the dispatcher
only ever sees ``(request, session)`` -- and the session is shared by every
client of this daemon, so a setting stored there would be one client deciding
for all of them. Whether a connection's client reads attachments is the same
kind of thing, and is kept beside them (a ``framing.Peer`` per connection).
"""

import os
import socket
import sys
import threading
import typing
from typing import Callable, Mapping, Optional

from partcad_utils.framing import Peer, read_message, write_message
from partcad_utils.logging_ansi_render import AnsiEventRenderer
from partcad_utils.workspace import LIVENESS_METHOD

from ..config_restart import GRACE_SECONDS, SETTINGS_METHOD, Connections, settings_differ
from ..core.cancellation import CANCEL_METHOD
from ..core.events import (
    EVENTS,
    TERMINAL,
    TERMINAL_TEXT,
    forwarded_beside_drawing,
    log_mode_result,
    terminal_params,
)
from ..rpc.dispatcher import INVALID_PARAMS, Dispatcher, Handler
from .dispatch import Dispatch, Job, Requests, client_level, state_level
from .writer import MAX_BACKLOG, WRITE_TIMEOUT, SocketWriter

if typing.TYPE_CHECKING:
    from ..core.session import Session

# How long a closing connection waits for what it still has to send, and how
# long `daemon.stop` waits for its answer to leave before the daemon does.
_FLUSH_SECONDS = 5.0

# How often a connection whose client stopped sending is asked whether it has
# gone altogether, while what it asked for is still being worked on.
_GONE_POLL_SECONDS = 0.25


def peer_gone(conn) -> bool:
    """Whether the client closed its end altogether - not only its sending half, after which it may still read.

    A peer that shut down its sending half leaves this end unable to read; one
    that closed the connection, or died, leaves it unable to read or write.
    'poll' says the second as 'POLLHUP', and is asked about writing alone:
    macOS says 'POLLHUP' of whichever side it was asked about, and takes being
    asked for 'POLLHUP' itself as being asked about reading, so that a client
    that had only stopped sending was cancelled as gone. Without 'poll'
    (Windows serves a named pipe, where there is no half-close) nothing can be
    told, and False keeps the old answer.
    """
    import select

    poller = getattr(select, "poll", None)
    if poller is None:
        return False
    watch = poller()
    try:
        watch.register(conn, select.POLLOUT)
        ready = watch.poll(0)
    except (OSError, ValueError):
        return True
    return any(events & (select.POLLHUP | select.POLLERR | select.POLLNVAL) for _fd, events in ready)


STOP_METHOD = "daemon.stop"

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


class SocketServer:
    """Serves the shared session over a stream socket: a reader and a writer per connection, one dispatcher."""

    def __init__(
        self,
        session: "Session",
        registry: Mapping[str, Handler],
        on_shutdown: Optional[Callable] = None,
        restart_grace: float = GRACE_SECONDS,
        launch_settings=(),
        write_timeout: float = WRITE_TIMEOUT,
        max_backlog: int = MAX_BACKLOG,
    ):
        self._session = session
        self._dispatcher = Dispatcher(registry)
        self._on_shutdown = on_shutdown
        # One request at a time, whichever connection it came from: the session
        # is not safe to use from two threads (see 'dispatch').
        self._dispatch = Dispatch(self._dispatcher, session)
        self._server_sock: Optional[socket.socket] = None
        self._path: Optional[str] = None
        self._listener_lock = threading.Lock()
        self._stop = threading.Event()
        self._restart = threading.Event()
        self._restart_grace = restart_grace
        # The launcher flags this daemon was started with, to answer
        # `daemon.settings` (see `config_restart.SETTINGS_METHOD`).
        self._launch_settings = list(launch_settings)
        self._connections = Connections()
        # When a client that stops reading is dropped (see 'writer').
        self._write_timeout = write_timeout
        self._max_backlog = max_backlog

    def serve_unix(self, path: str) -> None:
        """Bind an AF_UNIX socket at ``path`` and serve until stopped."""
        if os.path.exists(path):
            # The caller has already determined no live daemon owns it.
            os.unlink(path)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(path)
        os.chmod(path, 0o600)
        server.listen(64)
        self._server_sock = server
        self._path = path
        self._accept_loop()

    def serve_accepted(self, server_sock: socket.socket, path: str) -> None:
        """Serve on an already-bound/listening socket (used after daemonizing)."""
        self._server_sock = server_sock
        self._path = path
        self._accept_loop()

    def _accept_loop(self) -> None:
        # A poll timeout lets the loop notice stop(): closing the listening
        # socket from another thread does not reliably interrupt a blocked
        # accept().
        assert self._server_sock is not None
        self._server_sock.settimeout(0.5)
        while not self._stop.is_set() and not self._restart.is_set():
            try:
                conn, _ = self._server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            self._start_connection(conn)
        if self._restart.is_set() and not self._stop.is_set():
            # A client that connected just before the socket was unlinked is
            # queued in the backlog, and closing the listener would reset it:
            # a `pc` command failing because the configuration changed. So
            # whatever is queued is taken first, and only then is it closed.
            self._server_sock.setblocking(False)
            while True:
                try:
                    conn, _ = self._server_sock.accept()
                except OSError:
                    break
                conn.setblocking(True)
                self._start_connection(conn)
            self._close_listener()
            # Returning is what ends the daemon, so the connections it still
            # has are waited for here, on the thread that would end it.
            self._connections.drain(self._restart_grace, until=self._stop)
            self.stop()

    def _start_connection(self, conn: socket.socket) -> None:
        conn.settimeout(None)
        # Counted from here rather than from inside its thread, so that a
        # restart deciding whether anyone is left cannot miss a connection
        # whose thread has not got going yet.
        token = self._connections.add()
        threading.Thread(target=self._handle_connection, args=(conn, token), daemon=True).start()

    def _handle_connection(self, conn: socket.socket, token: Optional[int] = None) -> None:
        rfile = conn.makefile("rb")
        # What this client asked for and has not been answered yet: what a
        # `$/cancelRequest` is looked up in, and cancelled wholesale if the
        # client stops being reachable.
        requests = Requests()

        def dropped(why):
            print("PartCAD daemon: dropped a connection: %s" % why, file=sys.stderr, flush=True)
            requests.cancel_all()

        # Every frame for this client is queued here and sent by a thread of its
        # own; nothing serving a request ever waits on the client to read.
        wfile = SocketWriter(conn, on_drop=dropped, timeout=self._write_timeout, max_backlog=self._max_backlog)
        write_lock = threading.Lock()
        # What this client has said it reads: whether its files may go as raw
        # attachments rather than as base64 (see 'partcad_utils.framing').
        peer = Peer()

        def write(message):
            write_message(wfile, message, attachments=peer.attachments)

        # Per connection, because the ANSI footer is drawn by moving the cursor
        # back over the lines it last wrote: one renderer shared between two
        # clients would have each erasing lines from the other's terminal.
        renderer: list = [None]
        # Whether this client reads the drawing as text rather than base64
        # (see `events.terminal_params`); said with `log.mode`.
        as_text = [False]
        # Whether it wants the progress markers and the warnings beside the
        # drawing (see `events.EVENTS`); said with `log.mode` too.
        beside = [False]
        # What this client logs at, said with `log.mode` ('level'); None leaves
        # the daemon's own (review G4 of the D re-check) - held by the session
        # under this connection's own key while it lasts ('state_log_level').
        level: list[Optional[int]] = [None]
        connection = object()

        def send(event, payload):
            try:
                with write_lock:
                    write({"jsonrpc": "2.0", "method": event, "params": payload})
            except (OSError, ValueError):
                # The client went away. The renderer's ticking thread outlives
                # the read loop by up to one tick, so this is reached in normal
                # operation, not only on a crash.
                pass

        def sink(event, payload):
            # Read once: `log.mode` is answered by the reader, which may swap
            # the renderer while a request of this connection is emitting.
            rendering = renderer[0]
            if rendering is not None and event == "log":
                # Rendered instead of forwarded. The renderer writes through
                # `send` itself -- from the dispatch thread and from its own
                # ticking thread -- so nothing is emitted here; but what the
                # client asked to have beside the drawing goes as it is too.
                rendering.handle(payload)
                if beside[0] and forwarded_beside_drawing(payload):
                    send(event, payload)
                return
            send(event, payload)

        def start_rendering():
            renderer[0] = AnsiEventRenderer(lambda text: send(TERMINAL, terminal_params(text, as_text[0])))

        if token is None:
            token = self._connections.add()
        self._connections.ready(token, send)
        try:
            while not self._stop.is_set():
                request = read_message(rfile, peer)
                if request is None:
                    break

                if isinstance(request, dict) and request.get("method") == STOP_METHOD:
                    if "id" in request:
                        with write_lock:
                            write({"jsonrpc": "2.0", "id": request["id"], "result": {"stopped": True}})
                        # Sent before the daemon goes, not merely queued: the
                        # process may be gone before the writer gets to it.
                        wfile.wait_sent(_FLUSH_SECONDS)
                    self.stop()
                    break

                if isinstance(request, dict) and request.get("method") == SETTINGS_METHOD:
                    differ = settings_differ(request.get("params"), self._launch_settings)
                    if differ:
                        # Before answering: by the time the launcher reads the
                        # answer the socket is gone, and it can bind its own.
                        self.restart()
                    if "id" in request:
                        with write_lock:
                            write_message(
                                wfile,
                                {
                                    "jsonrpc": "2.0",
                                    "id": request["id"],
                                    "result": {"restarting": differ, "settings": self._launch_settings},
                                },
                            )
                    continue

                if isinstance(request, dict) and request.get("method") == LOG_MODE_METHOD:
                    # Handled here, so `Dispatcher` never sees it -- and neither
                    # does its parameter checking. JSON-RPC allows `params` to be
                    # an array, and `.get` on a list raises, which would take the
                    # connection down rather than answer the request.
                    params = request.get("params")
                    if params is not None and not isinstance(params, dict):
                        if "id" in request:
                            with write_lock:
                                write_message(
                                    wfile,
                                    {
                                        "jsonrpc": "2.0",
                                        "id": request["id"],
                                        "error": {
                                            "code": INVALID_PARAMS,
                                            "message": "Invalid params: expected an object",
                                        },
                                    },
                                )
                        continue
                    if "level" in (params or {}):
                        # What this client logs at, for its requests to be
                        # logged at (see 'dispatch.client_level'): said alone by
                        # 'pc', which leaves how this connection is drawn as it is.
                        assert params is not None
                        level[0] = client_level(params["level"])
                        state_level(self._session, connection, level[0])
                        if set(params) == {"level"}:
                            if "id" in request:
                                with write_lock:
                                    write_message(
                                        wfile,
                                        {
                                            "jsonrpc": "2.0",
                                            "id": request["id"],
                                            "result": log_mode_result(renderer[0] is not None, as_text[0], beside[0]),
                                        },
                                    )
                            continue
                    wants_ansi = bool((params or {}).get("ansi"))
                    as_text[0] = bool((params or {}).get(TERMINAL_TEXT))
                    beside[0] = bool((params or {}).get(EVENTS))
                    if wants_ansi and renderer[0] is None:
                        start_rendering()
                    elif not wants_ansi and renderer[0] is not None:
                        renderer[0].close()
                        renderer[0] = None
                    if "id" in request:
                        with write_lock:
                            write_message(
                                wfile,
                                {
                                    "jsonrpc": "2.0",
                                    "id": request["id"],
                                    "result": log_mode_result(renderer[0] is not None, as_text[0], beside[0]),
                                },
                            )
                    continue

                if isinstance(request, dict) and request.get("method") == LIVENESS_METHOD:
                    # Answered now, not queued: it reads the registry and
                    # nothing else, and a liveness probe queued behind the
                    # request being served timed out and took this daemon for
                    # gone -- which is what made `pc daemon stop` say there was
                    # nothing to stop while one was busy or stuck.
                    response = self._dispatcher.dispatch(request, self._session)
                    if response is not None:
                        with write_lock:
                            write(response)
                    continue

                if isinstance(request, dict) and request.get("method") == CANCEL_METHOD:
                    # A notification, answered by the request it names: at once
                    # if that one is still queued, by its handler if it is
                    # running (see 'core.cancellation'). Sent as a request it is
                    # answered as well, with nothing: JSON-RPC answers every
                    # message that has an id, and its sender is waiting.
                    requests.cancel(request.get("params"))
                    if "id" in request:
                        with write_lock:
                            write({"jsonrpc": "2.0", "id": request["id"], "result": None})
                    continue

                self._submit(request, requests, sink, write, write_lock, token, level[0])
        except OSError:
            pass
        finally:
            # What this client asked for is still answered after it stops
            # sending: a client may close its half of the connection and go on
            # reading. One that has gone altogether - closed, killed, kill -9
            # included - is cancelled as '$/cancelRequest' would cancel it, so
            # that nothing goes on being worked on, or written, for nobody: the
            # writer would find out only at its next send, and a sandbox
            # working in silence makes none (a projection ran on for minutes
            # and wrote its file into '-O' long after its client had died).
            while not requests.wait_idle(_GONE_POLL_SECONDS):
                if peer_gone(conn):
                    print(
                        "PartCAD daemon: a client went away with its requests unanswered: they are cancelled",
                        file=sys.stderr,
                        flush=True,
                    )
                    requests.cancel_all()
                    requests.wait_idle()
                    break
            wfile.close(_FLUSH_SECONDS)
            # Its level goes with it: PartCAD logs no lower for a client gone.
            state_level(self._session, connection, None)
            self._connections.remove(token)
            if renderer[0] is not None:
                # A client that disconnects mid-operation leaves a thread
                # redrawing a footer into a closed socket.
                renderer[0].close()
                renderer[0] = None
            for closing in (rfile, conn):
                try:
                    closing.close()
                except OSError:
                    pass

    def _submit(self, request, requests: Requests, sink, write, write_lock, token, level=None) -> None:
        """Queue a request for dispatch, as this connection's next - logged at 'level', what its client said."""

        def respond(response):
            with write_lock:
                write(response)

        def finish(job):
            requests.untrack(job)
            self._connections.end(token)

        job = Job(request, sink, respond, finish, level=level)
        requests.track(job)
        # Busy from here until the answer is written: a restart waits for it,
        # and tells this connection to reconnect only after.
        self._connections.begin(token)
        self._dispatch.submit(job, requests)

    def restart(self) -> None:
        """Stop listening now, and stop serving once the connections are done.

        Returns at once; ``serve_*`` is what returns later, when nobody is left
        who is owed a wait. From this moment the socket is gone, so a client
        that looks for the daemon finds none and starts another -- which is
        the restart.
        """
        if self._stop.is_set() or self._restart.is_set():
            return
        # Only unlinked here. The accept loop closes the listener itself, once
        # it has taken what is already queued on it.
        with self._listener_lock:
            self._unlink()
            self._restart.set()

    def _close_listener(self) -> None:
        # Remove the rendezvous point before tearing down the listener, not
        # after: a client that connects in between would otherwise reach a
        # socket that is about to stop accepting. It also makes the shutdown
        # observable in one order -- once the accept loop has exited, the socket
        # file is already gone, rather than being unlinked by whichever thread
        # called stop() some time later.
        #
        # Once only, and the path is forgotten when it is done. After a restart
        # this path is where the *next* daemon listens, and a stop() at the end
        # of the drain that unlinked it again would take that one off the map
        # while it was still serving.
        with self._listener_lock:
            self._unlink()
            if self._server_sock is not None:
                try:
                    self._server_sock.close()
                except OSError:
                    pass

    def _unlink(self) -> None:
        if self._path and os.path.exists(self._path):
            try:
                os.unlink(self._path)
            except OSError:
                pass
        self._path = None

    def stop(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        self._close_listener()
        self._dispatch.stop()
        if self._on_shutdown is not None:
            self._on_shutdown()
