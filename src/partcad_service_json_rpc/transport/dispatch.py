#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Serving requests side by side - one for each context - apart from reading them.

A context is reloaded in place between requests, so two requests about one are
served one after the other. Two about different ones have nothing to do with each
other and are served at once, each on a thread of its own; so a ``pc`` command in
one package does not wait for a simulation in another. Which context a request is
about, and which few methods are about none or about all of them, is
``rpc.turns``'s to say. What a request logs and emits finds its own connection
wherever it is made (``core.serving``).

**Reading never waits for serving.** Each connection's reader only reads, and
hands requests to :class:`Dispatch`. So it is free to take a cancellation as it
arrives (see ``core.cancellation``), and every write goes through the
connection's own writer, so serving never waits on a client either.

Turns are taken **per connection**: what is served next is the oldest request of
the next connection in turn, not the oldest request of all. A client that sends
ten requests at once -- the editor, when a selection asks for several tabs --
would otherwise put a ``pc`` command typed meanwhile behind all ten. A
connection's own requests about one context are served in the order it sent them.

And whoever waits for its turn is **told** (:class:`Waits`). A client gives up
on a service that says nothing for five minutes, and it is the client whose
request runs that hears of it: the one behind it heard nothing, and was told
that the service had stopped responding while it was serving somebody else.
"""

import collections
import contextlib
import contextvars
import logging
import sys
import threading
import time
import traceback
import typing
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from partcad_utils import logging as pc_logging
from partcad_utils import shows, timeouts
from partcad_utils.user_config import cpu_cores

from ..core import serving
from ..core.cancellation import REQUEST_CANCELLED, CancelToken, cancelled_response
from ..core.lanes import SUPERSEDED, lane_of
from ..rpc import turns
from ..rpc.dispatcher import INTERNAL_ERROR

if typing.TYPE_CHECKING:
    from ..core.session import Session

_logger = logging.getLogger(__name__)

# What a request still queued is told when the daemon stops before serving it.
STOPPING = "Request cancelled: the PartCAD service is stopping"

# What a client that waits for another's request is told, once it has waited for
# WAITING_AFTER seconds: most turns are taken sooner than anybody would notice.
WAITING = "Waiting for another command: the PartCAD service runs one at a time for each workspace"
WAITING_AFTER = 3.0

# The window every client that waits has open for as long as it does, in seconds:
# shorter than any wait a client is given, so that it lengthens none, and what
# tells it that it is behind another command ('timeouts.AHEAD'), whether or not
# that one declares anything.
BEHIND = 0.001

# How often, in seconds, a sign of life of a running request is passed on to
# those that wait for it. Of thousands of events a second it is one, and a client
# that waits gives up no more than this sooner than the one it waits for.
PULSE_EVERY = 1.0

# Never fewer contexts served at once than this, however few the cores: what a
# request mostly does is wait for its sandboxes, of which there are never fewer
# than this either ('user_config.THREADS_MAX_MINIMUM').
MIN_REQUESTS = 4

# Never fewer contexts kept loaded than this, however few the cores: they are what a
# server is quick with, and what each costs is memory.
MIN_CONTEXTS = 16

# How many requests about no context are served at once. Beside everything else,
# and there are few of them: a bound on what one client can have started, not a
# budget.
BESIDE_REQUESTS = 32

# How long a thread that served a request waits for another before it ends.
_IDLE_SECONDS = 30.0


def default_requests() -> int:
    """How many contexts are served at once when nothing says: one for each core."""
    return max(MIN_REQUESTS, cpu_cores())


def default_contexts() -> int:
    """How many contexts a server keeps loaded when nothing says: one for each core, and sixteen at least."""
    return max(MIN_CONTEXTS, cpu_cores())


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


def connection_level(session: "Session", level) -> Optional[int]:
    """What a connection that stated 'level' (None: none) is told: that, or the daemon's own ('Session.default_log_level').

    None - everything - for a session that cannot say its own (one standing in
    for the daemon's in a test).
    """
    if level is not None:
        return level
    default: Optional[Callable[[], Optional[int]]] = getattr(session, "default_log_level", None)
    return default() if callable(default) else None


def state_level(session: "Session", connection, level) -> None:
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

    ``sink`` takes what the request emits while it runs, which reaches its own
    client that way; None leaves that to the session's emitter. ``respond`` writes an answer and must
    not raise. ``on_finish`` runs once, when nothing more will be written for
    it -- after the answer, or once it is known there will be none.
    """

    __slots__ = (
        "request",
        "token",
        "sink",
        "lane",
        "level",
        "viewer_port",
        "kind",
        "turn",
        "client",
        "on_dropped",
        "_respond",
        "_on_finish",
        "_finished",
        "_lock",
    )

    def __init__(self, request, sink, respond: Callable[[dict], None], on_finish: Callable[["Job"], None], level=None):
        self.request = request
        # What its client said it logs at ('client_level'): PartCAD logs this
        # request at that, and None leaves the daemon's own level (review G4).
        self.level = client_level(level)
        # Where its client's editor listens ('connection.VIEWER_PORT_METHOD'):
        # what it shows goes there, and None leaves the daemon's own (#1150).
        self.viewer_port: Optional[int] = None
        self.token = CancelToken()
        # Which of its client's requests a newer one makes stale (see 'core.lanes').
        self.lane = lane_of(request)
        # Whose turn it waits for, and which connection's it is: said as it is
        # queued ('Dispatch.submit').
        self.kind = turns.CONTEXT
        self.turn: Optional[str] = None
        self.client: Optional[serving.Client] = None
        # Run when it is cancelled before it started: what waited behind it need not.
        self.on_dropped: Optional[Callable[[], None]] = None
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

    def drop(self, why: Optional[str] = None, now: bool = False, code: int = REQUEST_CANCELLED) -> bool:
        """Cancel it; if it had not started, answer it with ``why`` (unless None) and ``code``, and finish it.

        True when it had not started. A running request is flagged, and what of
        it can be stopped is (see ``core.cancellation``); it is finished, and
        answered with ``why``, by whoever is running it.
        """
        if not self.token.cancel(why, now=now):
            return False
        owed, request_id = request_id_of(self.request)
        if owed and why is not None:
            self.respond(cancelled_response(request_id, why, code))
        self.finish()
        if self.on_dropped is not None:
            self.on_dropped()
        return True


class Requests:
    """One connection's requests that are queued or running.

    What ``$/cancelRequest`` looks a request up in, by its id, and what a
    connection waits on before it is closed, so that what its client asked for
    is answered even after the client has stopped sending.
    """

    def __init__(self, client: Optional[serving.Client] = None):
        # What the connection means by a request that names no context, and what confines it.
        self.client = client if client is not None else serving.Client()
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


class Hold(Job):
    """A context's turn, had by something that is no request: nothing is served there while it is held.

    What moves the files of a workspace takes one ('server.workspaces'), so that no
    request finds them changing under it. Waited for and held like a request, by a
    thread of its own; ``entered`` is told once it is had, and ``dropped`` once it is
    known that it never will be.
    """

    __slots__ = ("_entered", "_over")

    def __init__(self, turn: str, entered: Callable[[], None], dropped: Callable[[], None] = lambda: None):
        super().__init__(None, None, lambda response: None, lambda job: dropped())
        self.turn = turn
        self._entered = entered
        self._over = threading.Event()

    def release(self) -> None:
        """Let the next request have the turn, or give up waiting for it."""
        self._over.set()
        self.drop()

    def hold(self) -> None:
        self._entered()
        self._over.wait()


class _Wait:
    """One connection that waits for another's request, and what it was told of that."""

    __slots__ = ("job", "ahead", "told", "notice", "noticed")

    def __init__(self) -> None:
        # Which of its requests waits, None once that one was cancelled and
        # there is no other; and the ones that run that it waits for.
        self.job: Optional[Job] = None
        self.ahead: Tuple[Job, ...] = ()
        # The seconds of each window that is open to it.
        self.told: List[float] = []
        # What tells it in words that it waits, and whether that was done.
        self.notice: Optional[threading.Timer] = None
        self.noticed = False


class Waits:
    """What the connections that wait for their turn are told of the requests they wait for.

    A client's bound is on silence (``partcad_utils.timeouts``), and it is the
    running request's own client that hears what it does. Whoever waits behind
    it is told the same two things, in the markers a client reads already:

    - the **windows** the running request has open, so that it waits as long as
      the client ahead of it does - from when they open, or from when it queued;
    - that there was a **sign of life**, a window opened and closed again, when
      the request emits anything at all: a long command that declares nothing is
      not silent to its own client either.

    So a client waits while a request ahead of it says what it does, or has a
    window open, and no longer: one that is really stuck says nothing, and
    everybody gives up on it. That it is waiting at all it is told by a window
    of its own (``BEHIND``), and a person is told in words, once, when the wait
    is long enough to notice.

    Which ones it waits for is ``Dispatch``'s to say, since several are served at
    once: the one that has the turn it waits for, or every one that runs where
    there is no room for one more, or where one is to be served alone. What
    others do is nothing to it. Nor is any of this for a connection that has a
    request of its own running, whose client hears that one as it is.

    Nobody is told anything under a lock: a client found to have stopped reading
    as it is told is dropped there and then, which cancels its requests, and that
    asks for the lock of ``Dispatch``. What is to be said is put down in order
    under this class's own (``_out``), and said by one thread at a time.
    """

    def __init__(self, session: Any) -> None:
        self._session = session
        self._lock = threading.Lock()
        self._waits: Dict[Any, _Wait] = {}
        # What each running request has open, and when it was last passed on that it lives.
        self._open: Dict[Job, List[float]] = {}
        self._pulsed: Dict[Job, float] = {}
        self._out: "collections.deque[Tuple[Job, dict]]" = collections.deque()
        self._saying = False

    def now(self, waiting: Dict[Any, Tuple[Job, Tuple[Job, ...]]], served: Set[Any]) -> None:
        """What waits for what from now on: the request of each connection that does, and the ones it waits for.

        Asked with the lock of ``Dispatch`` held, so that each answer is newer than the
        last, and followed by :meth:`say` once it is let go of. ``served`` has the
        connections a request of which runs.
        """
        with self._lock:
            if not waiting and not self._waits:
                return
            for connection in list(self._waits):
                if connection not in waiting:
                    self._waits_no_more(connection, connection in served)
            for connection, (job, ahead) in waiting.items():
                wait = self._waits.get(connection)
                if wait is None:
                    wait = self._waits[connection] = _Wait()
                    wait.notice = threading.Timer(WAITING_AFTER, self._noticed, (connection, wait))
                    wait.notice.daemon = True
                    wait.notice.start()
                if wait.job is not job:
                    # The one it was told by was cancelled: a client with one request at a
                    # time begins each with none open, and to one with several they are closed.
                    self._open_to(wait, [], job)
                    wait.job = job
                wait.ahead = ahead
                self._open_to(wait, self._windows(wait), job)

    def _waits_no_more(self, connection: Any, served: bool) -> None:
        wait = self._waits[connection]
        if wait.job is not None and not wait.job.token.cancelled:
            self._open_to(wait, [], wait.job)
        wait.told, wait.job, wait.ahead = [], None, ()
        if not served and not wait.noticed:
            # Its request was cancelled, or made stale by a newer one that is about to be
            # queued, which has then waited since this one did.
            return
        if wait.notice is not None:
            wait.notice.cancel()
        del self._waits[connection]

    def _windows(self, wait: _Wait) -> List[float]:
        return [BEHIND] + [seconds for job in wait.ahead for seconds in self._open.get(job, ())]

    def _open_to(self, wait: _Wait, windows: List[float], job: Job) -> None:
        """Have ``windows`` open to a connection that waits, and no other, by telling ``job``'s client what changes."""
        close, left = [], list(windows)
        for seconds in wait.told:
            if seconds in left:
                left.remove(seconds)
            else:
                close.append(seconds)
        for kind, changed in ((timeouts.END, close), (timeouts.START, left)):
            for seconds in changed:
                self._put(job, kind, seconds)
        wait.told = list(windows)

    def relayed(self, running: Job, sink: Callable[[str, Any], None]) -> Callable[[str, Any], None]:
        """The ``sink`` of a request that runs, which tells those that wait for it what that means for them."""

        def told(event: str, payload: Any) -> None:
            sink(event, payload)
            self._heard(running, event, payload)

        return told

    def _heard(self, running: Job, event: str, payload: Any) -> None:
        kind = payload.get("kind") if event == "log" and isinstance(payload, dict) else None
        seconds = timeouts.seconds(payload.get(timeouts.SECONDS)) if kind in timeouts.KINDS else None
        if kind is None or seconds is None:
            # Looked at before the lock is taken: a run's feed is thousands of these.
            if not self._waits or time.monotonic() - self._pulsed.get(running, float("-inf")) < PULSE_EVERY:
                return
            with self._lock:
                self._pulsed[running] = time.monotonic()
                for wait in self._behind(running):
                    self._put(wait.job, timeouts.START, PULSE_EVERY)
                    self._put(wait.job, timeouts.END, PULSE_EVERY)
        else:
            with self._lock:
                windows = self._open.setdefault(running, [])
                if kind == timeouts.START:
                    windows.append(seconds)
                elif seconds in windows:
                    windows.remove(seconds)
                for wait in self._behind(running):
                    self._open_to(wait, self._windows(wait), wait.job)
        self.say()

    def _behind(self, running: Job) -> list:
        return [wait for wait in self._waits.values() if wait.job is not None and running in wait.ahead]

    def ended(self, running: Job) -> None:
        """It is over, and what it left open with it; whoever waited for it is told by :meth:`now`."""
        with self._lock:
            self._open.pop(running, None)
            self._pulsed.pop(running, None)

    def _noticed(self, connection: Any, wait: _Wait) -> None:
        """A connection has waited for long enough to be told so in words, by whichever of its requests still does."""
        with self._lock:
            if self._waits.get(connection) is not wait:
                # Its turn came as this went off.
                return
            wait.noticed = True
            if wait.job is None:
                # With none left, the next one it queues begins to wait anew.
                del self._waits[connection]
                return
            line = {"kind": "log", "levelno": logging.INFO, "message": WAITING, "created": time.time()}
            self._out.append((wait.job, line))
        self.say()

    def _put(self, job: Optional[Job], kind: str, seconds: float) -> None:
        if job is not None:
            self._out.append((job, timeouts.event(kind, seconds, None, None, timeouts.AHEAD)))

    def say(self) -> None:
        """Say what is to be said, unless a thread is at it, which then says this as well. Under no lock."""
        while True:
            with self._lock:
                if self._saying or not self._out:
                    return
                self._saying = True
                out, self._out = self._out, collections.deque()
            try:
                for job, payload in out:
                    self._send(job, payload)
            finally:
                with self._lock:
                    self._saying = False

    def _send(self, job: Job, payload: dict) -> None:
        if job.sink is None or job.token.cancelled:
            return
        named, request_id = request_id_of(job.request)
        try:
            # As its own, whoever's thread this is: an event says whose request it is of.
            with serving.serving(serving.Serving(None, job.client, job.turn, named, request_id)):
                at_level(job.sink, connection_level(self._session, job.level))("log", payload)
        except Exception as e:  # pylint: disable=broad-except
            # On a running request's thread, or a timer's: whatever is wrong with
            # one client that waits is nothing to the request.
            _logger.debug("A client that waits could not be told of it: %s", e)


class _Queue:
    """What one connection has queued, in the order it sent it."""

    __slots__ = ("waiting", "alone", "later")

    def __init__(self):
        # Its requests by whose turn they wait for: a context's name, or the
        # request itself where it waits for none.
        self.waiting: "collections.OrderedDict[Any, collections.deque]" = collections.OrderedDict()
        # One of its own that is everybody's: what it sent before is served
        # first, and what it sent after ('later') is not looked at until that is
        # done, since it was sent to come after it.
        self.alone: Optional[Job] = None
        self.later: collections.deque = collections.deque()

    def add(self, job: Job) -> None:
        if self.alone is not None:
            self.later.append(job)
        elif job.kind == turns.EVERYBODY:
            self.alone = job
        else:
            key = job if job.kind == turns.NOBODY else (job.turn,)
            self.waiting.setdefault(key, collections.deque()).append(job)

    def take(self, key) -> Job:
        jobs = self.waiting[key]
        job = jobs.popleft()
        if not jobs:
            del self.waiting[key]
        return job

    def went_alone(self) -> None:
        """What it asked for alone is done: what it sent after that is next."""
        self.alone = None
        later, self.later = self.later, collections.deque()
        for job in later:
            self.add(job)

    def left(self) -> list:
        """Everything still to be served, but what is being served alone right now."""
        jobs = [job for queue in self.waiting.values() for job in queue]
        return jobs + ([self.alone] if self.alone is not None else []) + list(self.later)

    def __bool__(self) -> bool:
        return bool(self.waiting or self.alone is not None or self.later)


class Dispatch:
    """Serves requests: one at a time for each context, and as many contexts at once as ``requests`` says.

    On threads started as they are needed and ended when they are not, or by
    :meth:`stop`, which answers whatever is still queued rather than leaving its
    clients to wait for a daemon that is leaving.

    A request that is everybody's (``rpc.turns``) is served alone. It waits for
    what its own connection sent before it, then nothing else starts until what
    was running has ended and it is done.
    """

    def __init__(
        self,
        dispatcher,
        session: "Session",
        name: str = "partcad-dispatch",
        requests: Optional[int] = None,
        contexts: Optional[int] = None,
    ):
        self._dispatcher = dispatcher
        self._session = session
        self._name = name
        self._requests = requests if requests is not None else default_requests()
        # How many contexts stay warm, None for as many as there are.
        self._contexts = contexts
        self._cond = threading.Condition()
        # Each connection's queue, in the order they get their turn.
        self._queues: "collections.OrderedDict[Any, _Queue]" = collections.OrderedDict()
        # What a connection that is not a 'Requests' means by a request that names no context.
        self._others: dict = {}
        # The contexts a request is being served on, how many requests about none
        # are, and whether one is served alone.
        self._busy: set = set()
        self._beside = 0
        self._alone = False
        # Each of those requests, by whose it is; and what the connections that
        # wait for one of another's are told of it.
        self._running: Dict[Job, Any] = {}
        self._waits = Waits(session)
        # How many requests of a connection are about each context, to be served
        # or being served: when the last one is done, the connection lets go of a
        # context it has since moved on from ('Client.forget').
        self._about: dict = {}
        # What was picked to be served, for the next idle thread.
        self._handed: collections.deque = collections.deque()
        self._idle = 0
        self._threads = 0
        self._started = 0
        self._stopped = False
        # What is still queued is answered with, once it is.
        self._left_with = (STOPPING, REQUEST_CANCELLED)

    def submit(self, job: Job, connection) -> None:
        """Queue ``job`` behind the other requests of ``connection``: a :class:`Requests`, or any hashable key.

        By the thread that read it, in the order it was read: which context a
        request that names none is about depends on what was sent before it.
        """
        client = getattr(connection, "client", None)
        if client is None:
            client = self._others.setdefault(connection, serving.Client())
        job.client = client
        # Not under the lock: it can look at a disk.
        job.kind, job.turn = turns.turn_of(self._session, job.request, client)
        self._add(job, connection)

    def hold(self, hold: Hold) -> None:
        """Have ``hold`` wait for its turn as a request does; :meth:`Hold.release` ends it, had or not."""
        hold.client = serving.Client()
        self._add(hold, hold)

    def limit(self, requests: Optional[int], contexts: Optional[int]) -> None:
        """Serve and keep warm this many from now on."""
        with self._cond:
            self._requests = requests if requests is not None else default_requests()
            self._contexts = contexts
            self._hand_out()
        self._waits.say()

    def counts(self) -> dict:
        """How many requests are being served, and how many wait."""
        with self._cond:
            running = len(self._busy) + self._beside + self._alone
            return {"running": running, "waiting": sum(len(queue.left()) for queue in self._queues.values())}

    def _add(self, job: Job, connection) -> None:
        with self._cond:
            if not self._stopped:
                queue = self._queues.get(connection)
                if queue is None:
                    queue = self._queues[connection] = _Queue()
                job.on_dropped = self._look_again
                about = (job.client, job.turn)
                self._about[about] = self._about.get(about, 0) + 1
                queue.add(job)
                self._hand_out()
            stopped = self._stopped
            why, code = self._left_with
        if stopped:
            job.drop(why, code=code)
        else:
            self._waits.say()

    def stop(self, why: str = STOPPING, code: int = REQUEST_CANCELLED) -> None:
        """Serve nothing more; answer what is still queued with ``why``. What is running is left to finish."""
        with self._cond:
            self._stopped = True
            self._left_with = (why, code)
            left = list(self._handed)
            self._handed.clear()
            for queue in self._queues.values():
                left += queue.left()
            self._queues.clear()
            self._look_who_waits()
            self._cond.notify_all()
        self._waits.say()
        for job in left:
            # Not one being served alone, which has started and is only asked to stop.
            if job.token.queued:
                job.drop(why, code=code)

    def _next(self) -> Optional[Job]:
        """What is to be served next, or None: nothing that waits may start now. Under the lock."""
        if self._alone:
            return None
        for connection, queue in self._queues.items():
            if queue.alone is not None and not queue.waiting:
                # Its connection has nothing left to be served before it, so it is
                # what everybody waits for now.
                if (self._busy or self._beside) and queue.alone.token.queued:
                    return None
                self._alone = True
                self._running[queue.alone] = connection
                return queue.alone
        for connection, queue in self._queues.items():
            for key in queue.waiting:
                if isinstance(key, Job):
                    if self._beside >= BESIDE_REQUESTS:
                        continue
                    self._beside += 1
                elif key[0] in self._busy or len(self._busy) >= self._requests:
                    continue
                else:
                    self._busy.add(key[0])
                job = queue.take(key)
                if queue:
                    # Its next request waits for every other connection's turn.
                    self._queues.move_to_end(connection)
                else:
                    del self._queues[connection]
                self._running[job] = connection
                return job
        return None

    def _look_again(self) -> None:
        with self._cond:
            self._hand_out()
        self._waits.say()

    def _look_who_waits(self) -> None:
        """Say to ``Waits`` which connections wait for another's request, and for which. Under the lock."""
        # What is about no context is over at once, mostly, and keeps its client from no turn.
        served = {connection for job, connection in self._running.items() if job.kind != turns.NOBODY}
        # One that is served alone, or is about to be once what runs has ended, is waited for by everybody.
        alone = self._alone or any(queue.alone is not None and not queue.waiting for queue in self._queues.values())
        waiting = {}
        for connection, queue in self._queues.items() if self._running else ():
            if connection in served:
                continue
            job = next((job for job in queue.left() if job.sink is not None and not job.token.cancelled), None)
            ahead = self._ahead_of(job, alone) if job is not None else ()
            if job is not None and ahead:
                waiting[connection] = (job, ahead)
        self._waits.now(waiting, served)

    def _ahead_of(self, job: Job, alone: bool) -> Tuple[Job, ...]:
        """The requests one that is still queued waits for. Under the lock, with everything handed out that may be."""
        if not alone and job.kind == turns.CONTEXT and job.turn in self._busy:
            return tuple(each for each in self._running if each.kind == turns.CONTEXT and each.turn == job.turn)
        if not alone and job.kind != turns.EVERYBODY:
            # There is no room for one more of its kind.
            return tuple(each for each in self._running if each.kind == job.kind)
        return tuple(self._running)

    def _done(self, job: Job) -> None:
        dropped = []
        self._waits.ended(job)
        with self._cond:
            self._running.pop(job, None)
            if job.kind == turns.EVERYBODY:
                self._alone = False
                for connection, queue in list(self._queues.items()):
                    if queue.alone is job:
                        queue.went_alone()
                        if not queue:
                            del self._queues[connection]
            elif job.kind == turns.NOBODY:
                self._beside -= 1
            else:
                self._busy.discard(job.turn)
            about = (job.client, job.turn)
            self._about[about] -= 1
            if not self._about[about]:
                del self._about[about]
                if job.client is not None:
                    job.client.forget(job.turn)
            if self._contexts is not None:
                # With this lock held, so that no turn of the ones it lets go of starts meanwhile.
                dropped = self._session.surplus_contexts(self._contexts, set(self._busy))
            self._hand_out()
        self._waits.say()
        # Freed out here: a package graph is not a small thing to take apart.
        del dropped

    def _hand_out(self) -> None:
        """Give a thread everything that may be served now. Under the lock."""
        if self._stopped:
            return
        while True:
            job = self._next()
            if job is None:
                self._look_who_waits()
                return
            self._handed.append(job)
            if self._idle >= len(self._handed):
                self._cond.notify()
                continue
            self._threads += 1
            self._started += 1
            threading.Thread(target=self._run, name="%s-%d" % (self._name, self._started), daemon=True).start()

    def _take(self) -> Optional[Job]:
        with self._cond:
            self._idle += 1
            try:
                self._cond.wait_for(lambda: self._handed or self._stopped, _IDLE_SECONDS)
                if self._handed:
                    return self._handed.popleft()
                self._threads -= 1
                return None
            finally:
                self._idle -= 1

    def _run(self) -> None:
        while True:
            job = None  # what the last one was asked with is not kept until the next
            job = self._take()
            if job is None:
                return
            try:
                # In a context of its own, whatever a handler sets in it.
                contextvars.Context().run(self._serve, job)
            finally:
                self._done(job)

    def _serve(self, job: Job) -> None:
        if not job.token.start():
            # Cancelled while it waited, and answered by whoever cancelled it.
            job.finish()
            return
        if isinstance(job, Hold):
            job.hold()
            return
        session = self._session
        sink = None
        if job.sink is not None:
            # Told what its connection's level lets through - the one it stated,
            # or the daemon's own (review H1 of the G re-check).
            sink = self._waits.relayed(job, at_level(job.sink, connection_level(session, job.level)))
        named, request_id = request_id_of(job.request)
        request = serving.Serving(sink, job.client, job.turn, named, request_id)
        response = None
        try:
            with serving.serving(request), pc_logging.processes_of_its_own(), shows.to_port(job.viewer_port):
                response = self._dispatcher.dispatch(job.request, session, job.token)
        except BaseException as e:  # pylint: disable=broad-except
            # The dispatcher answers every Exception itself; this is anything
            # else a handler let out (a SystemExit, say). It is that request's
            # failure, and must not take the thread, and what waits for its
            # turn, with it.
            detail = traceback.format_exc()
            _logger.error("Unhandled %s in JSON-RPC dispatch: %s", e.__class__.__name__, detail)
            print("PartCAD daemon: a request ended in %r" % e, file=sys.stderr)
            if named:
                response = {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": INTERNAL_ERROR, "message": str(e) or e.__class__.__name__},
                }
        try:
            self._answer(job, response)
        finally:
            job.finish()

    @staticmethod
    def _answer(job: Job, response) -> None:
        """Write the answer -- or, if it cannot be encoded, say so instead.

        The transport encodes it here, on this thread, and an answer JSON cannot
        carry (a handler returning an object it does not know) raises.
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
