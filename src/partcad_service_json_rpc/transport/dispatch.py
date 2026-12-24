#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Serving requests one at a time, apart from reading them.

The session is every client's at once and is not safe to use from two threads:
the emitter has one sink, which is bound to whichever connection is being
served; the warm contexts are reloaded in place between requests; ``activate``
reloads ``partcad`` itself. So the daemon serves one request at a time, as it
always has.

What changed is *who waits*. A connection used to be served by the thread that
read it, which held the one dispatch lock for as long as its request ran -- so
nothing more was read from that client meanwhile, a ``$/cancelRequest`` sat
unread behind the very request it was about, and a client that stopped reading
its answers stalled the daemon for everybody. Now each connection's reader only
reads, and hands requests to :class:`Dispatch`, whose one thread serves them.
The reader is free to take a cancellation as it arrives (see
``core.cancellation``) and every write goes through the connection's own writer,
so serving never waits on a client.

Turns are taken **per connection**: the dispatch thread serves the oldest
request of the next connection in turn, not the oldest request of all. A client
that sends ten requests at once -- the editor, when a selection asks for several
tabs -- would otherwise put a ``pc`` command typed meanwhile behind all ten. A
connection's own requests are served in the order it sent them.
"""

import collections
import contextlib
import logging
import sys
import threading
import traceback
from typing import Callable, Optional

from ..core.cancellation import CancelToken, cancelled_response
from ..core.lanes import SUPERSEDED, lane_of
from ..rpc.dispatcher import INTERNAL_ERROR

_logger = logging.getLogger(__name__)

# What a request still queued is told when the daemon stops before serving it.
STOPPING = "Request cancelled: the PartCAD service is stopping"


def request_id_of(request):
    """``(True, id)`` for a request that is owed an answer, ``(False, None)`` otherwise."""
    if isinstance(request, dict) and "id" in request:
        return True, request["id"]
    return False, None


def client_level(level) -> Optional[int]:
    """The level a request of a client that said it logs at 'level' is logged at, or None where it said none.

    Review G4 of the D re-check: the daemon logged at the level of whichever
    client started it, so one started by 'pc --quiet' left every later 'pc' in
    the workspace with nothing to show. Each client filters what it is sent by
    its own level, so the daemon need log no lower than the client asks - and
    never above ERROR: an error is what makes a quiet command exit non-zero, and
    the daemon's own log keeps it.
    """
    if isinstance(level, bool) or not isinstance(level, int):
        return None
    return max(logging.DEBUG, min(level, logging.ERROR))


def connection_level(session, level) -> Optional[int]:
    """What a connection that stated 'level' (None: none) is told: that, or the daemon's own ('Session.default_log_level').

    None - everything - for a session that cannot say its own (one standing in
    for the daemon's in a test).
    """
    if level is not None:
        return level
    default: Optional[Callable[[], Optional[int]]] = getattr(session, "default_log_level", None)
    return default() if callable(default) else None


def state_level(session, connection, level) -> None:
    """Tell 'session' what 'connection' (an object of its own) logs at, None once it has gone ('Session.state_log_level').

    Nothing for a session that keeps no levels (one standing in for the
    daemon's in a test).
    """
    state = getattr(session, "state_log_level", None)
    if callable(state):
        state(connection, level)


def at_level(sink, level):
    """'sink', passing over the log lines under 'level': what one connection is told (review H1 of the G re-check).

    PartCAD's logger is at the lowest level any connection needs
    ('Session.apply_log_level'), so a line one connection asked for is made
    whoever else is connected, and each connection is told what its own level
    lets through - the level is the connection's, and no request sets the shared
    logger to its own and back. Only a line has a level: the process, action,
    timeout and feed markers - CRITICAL records, so that no level drops them -
    and every other event pass as they are.
    """
    if level is None:
        return sink

    def told(event, payload):
        if event == "log" and isinstance(payload, dict) and payload.get("kind") == "log":
            levelno = payload.get("levelno")
            if isinstance(levelno, int) and not isinstance(levelno, bool) and levelno < level:
                return
        sink(event, payload)

    return told


class Job:
    """One request, from the moment it is read until it is answered.

    ``sink`` is bound to the session's emitter while it runs, so that what the
    request emits reaches its own client; None leaves the emitter alone (stdio,
    which binds its one sink for good). ``respond`` writes an answer and must
    not raise. ``on_finish`` runs once, when nothing more will be written for
    it -- after the answer, or once it is known there will be none.
    """

    __slots__ = ("request", "token", "sink", "lane", "level", "_respond", "_on_finish", "_finished", "_lock")

    def __init__(self, request, sink, respond: Callable[[dict], None], on_finish: Callable[["Job"], None], level=None):
        self.request = request
        # What its client said it logs at ('client_level'): PartCAD logs this
        # request at that, and None leaves the daemon's own level (review G4).
        self.level = client_level(level)
        self.token = CancelToken()
        # Which of its client's requests a newer one makes stale (see 'core.lanes').
        self.lane = lane_of(request)
        self.sink = sink
        self._respond = respond
        self._on_finish = on_finish
        self._finished = False
        self._lock = threading.Lock()

    @property
    def owed_answer(self) -> bool:
        return request_id_of(self.request)[0]

    def respond(self, response: Optional[dict]) -> None:
        if response is not None:
            self._respond(response)

    def finish(self) -> None:
        with self._lock:
            if self._finished:
                return
            self._finished = True
        self._on_finish(self)

    def drop(self, why: Optional[str] = None, now: bool = False) -> bool:
        """Cancel it; if it had not started, answer it with ``why`` (unless None) and finish it.

        True when it had not started. A running request is flagged, and what of
        it can be stopped is (see ``core.cancellation``); it is finished, and
        answered with ``why``, by whoever is running it.
        """
        if not self.token.cancel(why, now=now):
            return False
        owed, request_id = request_id_of(self.request)
        if owed and why is not None:
            self.respond(cancelled_response(request_id, why))
        self.finish()
        return True


class Requests:
    """One connection's requests that are queued or running.

    What ``$/cancelRequest`` looks a request up in, by its id, and what a
    connection waits on before it is closed, so that what its client asked for
    is answered even after the client has stopped sending.
    """

    def __init__(self):
        self._cond = threading.Condition()
        self._jobs: set = set()
        self._by_id: dict = {}

    def track(self, job: Job) -> None:
        """Track 'job', and cancel what of this connection's it makes stale (see ``core.lanes``).

        Called before 'job' is queued: a stale request still waiting is answered
        and never runs, and one running is stopped where it can be, so that
        'job' is what runs next.
        """
        owed, request_id = request_id_of(job.request)
        with self._cond:
            stale = [other for other in self._jobs if job.lane is not None and other.lane == job.lane]
            self._jobs.add(job)
            if owed:
                try:
                    self._by_id[request_id] = job
                except TypeError:
                    # An id JSON-RPC does not allow (an object, an array): it is
                    # still answered, it just cannot be cancelled.
                    pass
        for other in stale:
            other.drop(SUPERSEDED)

    def untrack(self, job: Job) -> None:
        owed, request_id = request_id_of(job.request)
        with self._cond:
            self._jobs.discard(job)
            if owed:
                try:
                    if self._by_id.get(request_id) is job:
                        del self._by_id[request_id]
                except TypeError:
                    pass
            self._cond.notify_all()

    def cancel(self, params) -> None:
        """Act on a ``$/cancelRequest``: answer the request now if it is still queued, or flag it.

        One that is not here -- answered already, or never sent -- is nothing to
        do: a cancellation crosses its answer on the wire all the time. One with
        ``now`` - a second Ctrl-C - stops what is closing what the request made
        as well, which a first one leaves to finish for whoever stopped it
        (``interruption.Scope.abandon``).
        """
        request_id = params.get("id") if isinstance(params, dict) else None
        now = isinstance(params, dict) and params.get("now") is True
        with self._cond:
            try:
                job = self._by_id.get(request_id)
            except TypeError:
                job = None
        if job is not None:
            job.drop("Request cancelled", now=now)

    def cancel_all(self) -> None:
        """Cancel everything owed an answer: the client can no longer read one.

        Nothing is answered, since there is nobody to answer, and nothing is
        closed for them either: what would close a video of what ran stops too
        (``interruption.Scope.abandon``). A notification is left to run: its
        client asked for what it does, not for a reply.
        """
        with self._cond:
            owed = [job for job in self._jobs if job.owed_answer]
        for job in owed:
            job.drop(None, now=True)

    def wait_idle(self, timeout: Optional[float] = None) -> bool:
        """Wait until nothing is queued or running; False if ``timeout`` ran out first."""
        with self._cond:
            return self._cond.wait_for(lambda: not self._jobs, timeout)


class Dispatch:
    """The one thread that serves requests, taking connections in turn.

    Started with the first request and ended by :meth:`stop`, which answers
    whatever is still queued rather than leaving its clients to wait for a
    daemon that is leaving.
    """

    def __init__(self, dispatcher, session, name: str = "partcad-dispatch"):
        self._dispatcher = dispatcher
        self._session = session
        self._name = name
        self._cond = threading.Condition()
        # Each connection's queue, and the connections that have something
        # queued, in the order they get their turn.
        self._queues: dict = {}
        self._turns: collections.deque = collections.deque()
        self._stopped = False
        self._thread: Optional[threading.Thread] = None

    def submit(self, job: Job, connection) -> None:
        """Queue ``job`` behind the other requests of ``connection`` (any hashable key)."""
        with self._cond:
            if not self._stopped:
                queue = self._queues.get(connection)
                if queue is None:
                    queue = self._queues[connection] = collections.deque()
                    self._turns.append(connection)
                queue.append(job)
                if self._thread is None:
                    self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
                    self._thread.start()
                self._cond.notify()
                return
        job.drop(STOPPING)

    def stop(self) -> None:
        """Serve nothing more; answer what is still queued. The running request is left to finish."""
        with self._cond:
            self._stopped = True
            left = [job for queue in self._queues.values() for job in queue]
            self._queues.clear()
            self._turns.clear()
            self._cond.notify_all()
        for job in left:
            job.drop(STOPPING)

    def _next(self) -> Optional[Job]:
        with self._cond:
            while not self._turns and not self._stopped:
                self._cond.wait()
            if self._stopped:
                return None
            connection = self._turns.popleft()
            queue = self._queues[connection]
            job = queue.popleft()
            if queue:
                # Its next request waits for every other connection's turn.
                self._turns.append(connection)
            else:
                del self._queues[connection]
            return job

    def _run(self) -> None:
        while True:
            job = self._next()
            if job is None:
                return
            self._serve(job)

    def _serve(self, job: Job) -> None:
        if not job.token.start():
            # Cancelled while it waited, and answered by whoever cancelled it.
            job.finish()
            return
        session = self._session
        if job.sink is not None:
            # Told what its connection's level lets through - the one it stated,
            # or the daemon's own (review H1 of the G re-check).
            session.emitter.set_sink(at_level(job.sink, connection_level(session, job.level)))
        response = None
        try:
            response = self._dispatcher.dispatch(job.request, session, job.token)
        except BaseException as e:  # pylint: disable=broad-except
            # The dispatcher answers every Exception itself; this is anything
            # else a handler let out (a SystemExit, say). It is that request's
            # failure, and this thread is every client's: it must not end here.
            detail = traceback.format_exc()
            _logger.error("Unhandled %s in JSON-RPC dispatch: %s", e.__class__.__name__, detail)
            print("PartCAD daemon: a request ended in %r" % e, file=sys.stderr)
            owed, request_id = request_id_of(job.request)
            if owed:
                response = {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": INTERNAL_ERROR, "message": str(e) or e.__class__.__name__},
                }
        finally:
            if job.sink is not None:
                session.emitter.set_sink(None)
        try:
            self._answer(job, response)
        finally:
            job.finish()

    @staticmethod
    def _answer(job: Job, response) -> None:
        """Write the answer -- or, if it cannot be encoded, say so instead.

        The transport encodes it here, on this thread, and an answer JSON cannot
        carry (a handler returning an object it does not know) raises. On the
        thread a connection used to be served by, that ended the connection; on
        this one it would end serving for everybody.
        """
        try:
            job.respond(response)
        except Exception as e:  # pylint: disable=broad-except
            owed, request_id = request_id_of(job.request)
            _logger.error("The answer to a JSON-RPC request could not be sent: %s", e)
            if owed:
                with contextlib.suppress(Exception):
                    job.respond(
                        {
                            "jsonrpc": "2.0",
                            "id": request_id,
                            "error": {"code": INTERNAL_ERROR, "message": "The answer could not be sent: %s" % e},
                        }
                    )
