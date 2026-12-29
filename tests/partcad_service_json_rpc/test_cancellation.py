#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Cancelling a request, and serving requests in turn, apart from reading them.

``core.cancellation`` is the flag a ``$/cancelRequest`` sets and the safe points
that look at it; ``transport.dispatch`` serves requests, those about one context
one at a time and in turns per connection, and what each connection keeps of its
own requests is there too, so that a cancellation can find them. The transports
that use both are tested beside them (``test_socket_server.py``,
``test_stdio.py``, ``test_win_pipe_serving.py``), and requests on different
contexts in ``test_side_by_side.py``; these pin the pieces on their own.
"""

import asyncio
import queue
import threading
import time

import pytest

from partcad_service_json_rpc.core import cancellation, lanes, serving
from partcad_service_json_rpc.core.events import EventEmitter
from partcad_service_json_rpc.rpc.dispatcher import INTERNAL_ERROR, REQUEST_CANCELLED, Dispatcher
from partcad_service_json_rpc.transport import dispatch as dispatching
from partcad_service_json_rpc.transport.dispatch import STOPPING, Dispatch, Job, Requests
from partcad_utils import interruption, timeouts

# Long enough not to matter on a loaded machine; every wait below ends as soon
# as what it waits for happens.
TIMEOUT = 30


class Session:
    def __init__(self):
        self.emitter = EventEmitter()


# ---- the flag ----------------------------------------------------------------


def test_a_request_cancelled_while_queued_never_starts_and_is_answered_by_whoever_cancelled_it():
    token = cancellation.CancelToken()
    assert token.cancel() is True
    assert token.start() is False
    assert token.cancelled


def test_a_request_cancelled_while_running_is_only_asked_to_stop():
    token = cancellation.CancelToken()
    assert token.start() is True
    assert token.cancel() is False
    assert token.cancelled


def test_a_running_request_is_stopped_with_its_reason_before_it_is_seen_to_be_cancelled():
    # A safe point that stops it in between answers it with the scope's reason,
    # which for a request a newer one replaced is what the client is told.
    token = cancellation.CancelToken()
    token.start()
    seen = []
    token.scope.register(lambda: seen.append((token.scope.reason, token.cancelled)))
    token.cancel(lanes.SUPERSEDED)
    assert seen == [(lanes.SUPERSEDED, False)]
    assert token.cancelled


def test_a_safe_point_outside_a_request_does_nothing():
    # An operation called directly -- by a test, by the legacy adapter -- is
    # never stopped by one.
    cancellation.check()
    assert cancellation.cancelled() is False


def test_a_safe_point_stops_a_cancelled_request_and_only_while_it_is_served():
    token = cancellation.CancelToken()
    token.cancel()
    with cancellation.serving(token):
        with pytest.raises(cancellation.RequestCancelled):
            cancellation.check()
    cancellation.check()


def test_a_safe_point_inside_the_coroutines_a_request_runs_sees_the_flag():
    # Operations run their work with 'asyncio.run' and 'gather'; each task
    # starts with a copy of the context it was made in, and so with the flag.
    token = cancellation.CancelToken()
    token.cancel()

    async def one():
        cancellation.check()

    async def everything():
        return await asyncio.gather(one(), one(), return_exceptions=True)

    with cancellation.serving(token):
        results = asyncio.run(everything())
    assert all(isinstance(result, cancellation.RequestCancelled) for result in results)


# ---- the dispatcher ------------------------------------------------------------


def test_a_handler_that_stops_at_a_safe_point_is_answered_request_cancelled():
    token = cancellation.CancelToken()
    token.start()

    def work(session, params):
        try:
            token.cancel()
            cancellation.check()
        except Exception:  # pylint: disable=broad-except
            # What an operation reporting one object's failure and carrying on
            # does: it must not swallow a cancellation.
            return "swallowed"
        return "finished"

    response = Dispatcher({"work": work}).dispatch({"jsonrpc": "2.0", "id": 4, "method": "work"}, None, token)
    assert response == {"jsonrpc": "2.0", "id": 4, "error": {"code": REQUEST_CANCELLED, "message": "Request cancelled"}}


def test_a_cancelled_notification_is_answered_with_nothing():
    token = cancellation.CancelToken()
    token.start()
    token.cancel()
    response = Dispatcher({"work": lambda s, p: cancellation.check()}).dispatch(
        {"jsonrpc": "2.0", "method": "work"}, None, token
    )
    assert response is None


def test_a_request_that_reaches_no_safe_point_finishes_as_usual():
    # A cancellation is a hint, and the protocol allows answering anyway.
    token = cancellation.CancelToken()
    token.start()

    def work(session, params):
        token.cancel()
        return "done"

    response = Dispatcher({"work": work}).dispatch({"jsonrpc": "2.0", "id": 1, "method": "work"}, None, token)
    assert response["result"] == "done"


# ---- serving one at a time -------------------------------------------------------


class Served:
    """Answers and finishes, recorded per request id."""

    def __init__(self):
        self.answers = {}
        self.finished = []
        self.lock = threading.Lock()

    def job(self, request, requests=None, sink=None):
        def respond(response):
            with self.lock:
                self.answers[response.get("id")] = response

        def finish(job):
            with self.lock:
                self.finished.append(job.request.get("id"))
            if requests is not None:
                requests.untrack(job)

        job = Job(request, sink, respond, finish)
        if requests is not None:
            requests.track(job)
        return job


def request(request_id, method, **params):
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}


@pytest.fixture
def gate():
    """A handler that waits until the test lets it go; released however the test ends."""
    entered = threading.Event()
    release = threading.Event()

    def wait(session, params):
        entered.set()
        assert release.wait(TIMEOUT)
        return "released"

    yield entered, release, wait
    release.set()


def test_connections_take_turns_rather_than_one_going_first_with_everything(gate):
    entered, release, wait = gate
    order = []

    def note(session, params):
        order.append(params["who"])
        return params["who"]

    dispatch = Dispatch(Dispatcher({"wait": wait, "note": note}), Session())
    served = Served()
    try:
        dispatch.submit(served.job(request(0, "wait")), "editor")
        assert entered.wait(TIMEOUT)
        # The editor asks for three tabs at once; a command typed meanwhile
        # is served after the first of them, not after all three.
        for n in (1, 2, 3):
            dispatch.submit(served.job(request(n, "note", who="editor %d" % n)), "editor")
        dispatch.submit(served.job(request(9, "note", who="pc")), "pc")
        release.set()
        assert eventually(lambda: len(served.finished) == 5)
        assert order == ["editor 1", "pc", "editor 2", "editor 3"]
    finally:
        dispatch.stop()


def eventually(condition, timeout=TIMEOUT):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


# ---- what a client that waits for its turn is told ---------------------------------


class Told:
    """The events of one connection, as its client would read them."""

    def __init__(self):
        self.events = []

    def __call__(self, event, payload):
        self.events.append((event, payload))

    @property
    def windows(self):
        """The windows it was told of the running request: not the one that says that it waits, nor the signs of life."""
        return [each for each in self._markers() if each[1] not in (dispatching.PULSE_EVERY, dispatching.BEHIND)]

    @property
    def waiting(self):
        """Whether it was told that it waits, and that it does no more: each START and END of that."""
        return [kind for kind, seconds in self._markers() if seconds == dispatching.BEHIND]

    @property
    def pulses(self):
        return [kind for kind, seconds in self._markers() if seconds == dispatching.PULSE_EVERY]

    @property
    def words(self):
        return [each["message"] for _event, each in self.events if isinstance(each, dict) and each.get("kind") == "log"]

    def _markers(self):
        found = [each for _event, each in self.events if isinstance(each, dict) and each.get("kind") in timeouts.KINDS]
        return [(each["kind"], each["seconds"]) for each in found]


class Stepped:
    """A handler that does what the test tells it to while it runs: 'do(what)' returns once it was done."""

    def __init__(self):
        self.entered = threading.Event()
        self._asked, self._done = queue.Queue(), queue.Queue()

    def __call__(self, session, params):
        self.entered.set()
        while True:
            step = self._asked.get(timeout=TIMEOUT)
            if step is None:
                return "stepped"
            step(session.emitter.emit)
            self._done.put(None)

    def do(self, step):
        self._asked.put(step)
        self._done.get(timeout=TIMEOUT)

    def window(self, kind, seconds):
        self.do(lambda emit: emit("log", timeouts.event(kind, seconds, "//pkg", "tower")))

    def say(self, message="working"):
        self.do(lambda emit: emit("log", {"kind": "log", "levelno": 20, "message": message}))

    def end(self):
        self._asked.put(None)


@pytest.fixture
def ahead(monkeypatch):
    """A request that runs, stepped by the test, for connection 'first'; and what the others are told of it."""
    # Words are a test of their own, and a sign of life is only given in the ones that let time pass for it.
    monkeypatch.setattr(dispatching, "WAITING_AFTER", 1000.0)
    runs = Stepped()
    dispatch = Dispatch(Dispatcher({"run": runs, "quick": lambda s, p: "quick"}), Session())
    served, own = Served(), Told()
    dispatch.submit(served.job(request("first", "run"), sink=own), "first")
    assert runs.entered.wait(TIMEOUT)

    def behind(name, method="quick", connection=None):
        told = Told()
        dispatch.submit(served.job(request(name, method), sink=told), connection or name)
        return told

    yield runs, behind, served, own, dispatch
    runs.end()
    dispatch.stop()


def test_a_window_of_the_running_request_is_every_waiting_clients_too(ahead):
    """Whether it opens while they wait or was open as they came; and it is closed to them when it closes."""
    runs, behind, _served, own, _dispatch = ahead
    early = behind("early")
    runs.window(timeouts.START, 900.0)
    late = behind("late")
    assert early.windows == late.windows == own.windows == [(timeouts.START, 900.0)]
    runs.window(timeouts.END, 900.0)
    assert early.windows == late.windows == own.windows == [(timeouts.START, 900.0), (timeouts.END, 900.0)]
    # Said to be the other command's, and not of anything they asked for.
    assert {(timeouts.reason(marker), marker["package"]) for _event, marker in early.events} == {(timeouts.AHEAD, None)}
    # One that comes after it closed has nothing to wait for by it.
    assert behind("later").windows == []


def test_a_window_left_open_ends_with_the_request_and_before_the_next_one(ahead):
    """Of three, the third waits for the second by the second's own windows, and not by what the first left open."""
    runs, behind, served, _own, _dispatch = ahead
    second, third = behind("second", "run"), behind("third")
    assert second.waiting == third.waiting == [timeouts.START]
    runs.window(timeouts.START, 900.0)
    runs.entered.clear()
    runs.end()
    assert runs.entered.wait(TIMEOUT)
    assert third.windows == second.windows == [(timeouts.START, 900.0), (timeouts.END, 900.0)]
    # The one whose turn it is waits no more, and the other one still does.
    assert second.waiting == [timeouts.START, timeouts.END]
    assert third.waiting == [timeouts.START]
    runs.window(timeouts.START, 60.0)
    assert third.windows[2:] == [(timeouts.START, 60.0)]
    runs.end()
    assert eventually(lambda: "third" in served.answers)
    assert third.windows[2:] == [(timeouts.START, 60.0), (timeouts.END, 60.0)]


def test_a_request_that_says_anything_is_a_sign_of_life_to_who_waits_and_a_silent_one_is_none(ahead, monkeypatch):
    runs, behind, _served, own, _dispatch = ahead
    waits = behind("waits")
    # Nothing was said, so it is told no more than that it waits: a request that is stuck is given up on by everybody.
    assert waits.waiting == [timeouts.START] and len(waits.events) == 1
    runs.say("one")
    assert waits.pulses == [timeouts.START, timeouts.END]
    # What it said is its own client's, who is told no more than that.
    assert waits.words == [] and own.words == ["one"] and own.pulses == []
    # Not one for each of thousands of events.
    monkeypatch.setattr(dispatching, "PULSE_EVERY", 1000.0)
    for _ in range(50):
        runs.say()
    assert len(waits.events) == 3 and len(own.words) == 51
    monkeypatch.setattr(dispatching, "PULSE_EVERY", 0.0)
    runs.say()
    assert len(waits.events) == 5


def test_the_running_connections_own_requests_and_a_cancelled_one_are_told_nothing(ahead):
    """Its client hears the running one as it is; and one that was answered waits for nothing."""
    runs, behind, served, _own, dispatch = ahead
    same = behind("same", connection="first")
    requests, gone = Requests(), Told()
    dispatch.submit(served.job(request("gone", "quick"), requests, sink=gone), requests)
    requests.cancel({"id": "gone"})
    runs.window(timeouts.START, 900.0)
    runs.say()
    assert same.events == []
    # Told that it waits while it did, and nothing after it was answered.
    assert gone.waiting == [timeouts.START] and len(gone.events) == 1


def test_a_window_that_opens_as_a_client_queues_is_told_to_it_once():
    """Between being queued and being told what is open: told by both, it would be closed to the client by one."""
    told, served = Told(), Served()
    job, first = served.job(request("new", "quick"), sink=told), served.job(request("first", "run"))
    waits = dispatching.Waits(Session())
    running = waits.relayed(first, lambda event, payload: None)
    running("log", timeouts.event(timeouts.START, 900.0, "//pkg", "tower"))
    assert told.events == []
    # However often it is looked at who waits.
    for _ in range(2):
        waits.now({"new": (job, (first,))}, {"first"})
        waits.say()
    assert told.waiting == [timeouts.START] and told.windows == [(timeouts.START, 900.0)]
    waits.ended(first)
    waits.now({}, {"new"})
    waits.say()
    assert told.waiting == [timeouts.START, timeouts.END]
    assert told.windows == [(timeouts.START, 900.0), (timeouts.END, 900.0)]


def _asks(name, method, context=None):
    return {**request(name, method), "params": {} if context is None else {"context": context}}


@pytest.fixture
def side_by_side(monkeypatch):
    """Two requests that run at once, each stepped by the test and about a context of its own, and room for no third."""
    monkeypatch.setattr(dispatching, "WAITING_AFTER", 1000.0)
    one, two = Stepped(), Stepped()
    methods = {"one": one, "two": two, "quick": lambda s, p: "quick", "activate": lambda s, p: "loaded"}
    dispatch, served = Dispatch(Dispatcher(methods), Session(), requests=2), Served()

    def ask(name, method, context=None, connection=None):
        told = Told()
        dispatch.submit(served.job(_asks(name, method, context), sink=told), connection or name)
        return told

    for name, runs in (("one", one), ("two", two)):
        ask(name, name, context="/" + name)
        assert runs.entered.wait(TIMEOUT)
    yield one, two, ask, served, dispatch
    one.end()
    two.end()
    dispatch.stop()


def test_what_is_told_is_of_the_request_it_waits_for_and_of_no_other(side_by_side):
    """Several are served at once: a window of one is nothing to who waits for the other."""
    one, two, ask, served, _dispatch = side_by_side
    behind_one, behind_two = ask("a", "quick", "/one"), ask("b", "quick", "/two")
    two.window(timeouts.START, 60.0)
    one.window(timeouts.START, 900.0)
    one.say()
    assert behind_one.windows == [(timeouts.START, 900.0)] and behind_two.windows == [(timeouts.START, 60.0)]
    assert behind_one.pulses == [timeouts.START, timeouts.END] and behind_two.pulses == []
    two.end()
    assert eventually(lambda: "b" in served.answers)
    assert behind_two.windows == [(timeouts.START, 60.0), (timeouts.END, 60.0)]
    assert behind_one.windows == [(timeouts.START, 900.0)] and behind_one.waiting == [timeouts.START]


def test_who_waits_for_room_or_for_everybody_is_told_of_everything_that_runs(side_by_side):
    one, two, ask, served, _dispatch = side_by_side
    one.window(timeouts.START, 900.0)
    # About a context nobody is served on: there is no room for a third.
    room = ask("room", "quick", "/three")
    two.window(timeouts.START, 60.0)
    assert room.windows == [(timeouts.START, 900.0), (timeouts.START, 60.0)]
    # One that is everybody's: it waits for all of them, and whoever comes after it does as well.
    alone, after = ask("alone", "activate"), ask("after", "quick", "/one")
    assert sorted(alone.windows) == sorted(after.windows) == sorted(room.windows)
    one.end()
    assert eventually(lambda: (timeouts.END, 900.0) in room.windows)
    assert "room" not in served.answers
    two.end()
    assert eventually(lambda: {"room", "alone", "after"} <= set(served.answers))
    for told in (room, alone, after):
        assert sorted(told.waiting) == [timeouts.END, timeouts.START]
        assert (timeouts.END, 60.0) in told.windows and (timeouts.END, 900.0) in told.windows


def test_what_is_told_of_another_s_request_is_said_as_the_one_that_waits(side_by_side):
    """An event says whose request it is of: the id of somebody else's is not this client's to hear."""
    one, _two, _ask, served, dispatch = side_by_side
    whose = []

    def sink(event, payload):
        whose.append(serving.notification(event, payload).get("request"))

    dispatch.submit(served.job(_asks("mine", "quick", "/one"), sink=sink), "mine")
    one.window(timeouts.START, 900.0)
    one.say()
    assert set(whose) == {"mine"} and len(whose) == 4


def test_a_client_dropped_as_it_is_told_holds_nobody_up(side_by_side):
    """One that stopped reading is found out as something is written to it, and what it asked for is cancelled there."""
    one, _two, ask, served, dispatch = side_by_side
    gone = Requests()

    def drops(event, payload):
        # From another thread as well, which has to be able to: it waits for what this one holds.
        other = threading.Thread(target=dispatch.counts, daemon=True)
        other.start()
        other.join(TIMEOUT)
        assert not other.is_alive()
        gone.cancel_all()

    dispatch.submit(served.job(_asks("gone", "quick", "/one"), gone, sink=drops), gone)
    behind = ask("behind", "quick", "/one")
    one.window(timeouts.START, 900.0)
    assert eventually(lambda: behind.windows == [(timeouts.START, 900.0)])
    assert gone.wait_idle(TIMEOUT)


def test_a_client_that_cannot_be_told_harms_neither_the_request_nor_the_others(ahead):
    runs, behind, served, own, dispatch = ahead

    def broken(event, payload):
        raise ValueError("no such connection")

    dispatch.submit(served.job(request("broken", "quick"), sink=broken), "broken")
    other = behind("other")
    runs.window(timeouts.START, 900.0)
    assert other.windows == own.windows == [(timeouts.START, 900.0)]
    runs.end()
    assert eventually(lambda: "first" in served.answers and "other" in served.answers)
    assert served.answers["first"]["result"] == "stepped"


def test_a_client_that_waits_for_long_is_told_so_once_and_one_that_does_not_is_not(gate, monkeypatch):
    entered, release, wait = gate
    monkeypatch.setattr(dispatching, "WAITING_AFTER", 0.05)
    dispatch = Dispatch(Dispatcher({"wait": wait, "quick": lambda s, p: "quick"}), Session())
    served, running, waits, quiet = Served(), Told(), Told(), Told()
    try:
        dispatch.submit(served.job(request(1, "wait"), sink=running), "runs")
        assert entered.wait(TIMEOUT)
        dispatch.submit(served.job(request(2, "quick"), sink=waits), "waits")
        # One that shows errors only is not told: it is no error.
        over = threading.Event()
        silent = Job(request(3, "quick"), quiet, lambda response: None, lambda job: over.set(), level=40)
        dispatch.submit(silent, "quiet")
        assert eventually(lambda: waits.words)
        time.sleep(0.2)
        assert waits.words == [dispatching.WAITING] and running.words == [] and quiet.words == []
        release.set()
        assert eventually(lambda: 2 in served.answers)
        # Nothing runs any more, so this one is served and not told to wait. It is made sure of: the other one is
        # served after the answer above, and the thread takes a moment to see that there is no next one.
        assert over.wait(TIMEOUT)
        assert eventually(lambda: dispatch.counts()["running"] == 0)
        prompt = Told()
        dispatch.submit(served.job(request(4, "quick"), sink=prompt), "prompt")
        assert eventually(lambda: 4 in served.answers)
        time.sleep(0.2)
        assert prompt.events == []
    finally:
        dispatch.stop()


def test_a_queued_request_cancelled_is_answered_at_once_and_never_runs(gate):
    entered, release, wait = gate
    ran = []
    dispatch = Dispatch(Dispatcher({"wait": wait, "quick": lambda s, p: ran.append(1)}), Session())
    served = Served()
    requests = Requests()
    try:
        dispatch.submit(served.job(request(1, "wait"), requests), requests)
        assert entered.wait(TIMEOUT)
        dispatch.submit(served.job(request(2, "quick"), requests), requests)

        requests.cancel({"id": 2})

        # Answered before the request ahead of it has finished.
        assert served.answers[2]["error"]["code"] == REQUEST_CANCELLED
        assert 1 not in served.answers
        release.set()
        assert requests.wait_idle(TIMEOUT)
        assert served.answers[1]["result"] == "released"
        assert ran == []
    finally:
        dispatch.stop()


def test_a_running_request_cancelled_stops_at_its_next_safe_point():
    started = threading.Event()
    stopped_at = []

    def steps(session, params):
        started.set()
        for step in range(1000):
            try:
                cancellation.check()
            except cancellation.RequestCancelled:
                stopped_at.append(step)
                raise
            time.sleep(0.01)
        return "all of them"

    dispatch = Dispatch(Dispatcher({"steps": steps}), Session())
    served = Served()
    requests = Requests()
    try:
        dispatch.submit(served.job(request(1, "steps"), requests), requests)
        assert started.wait(TIMEOUT)
        requests.cancel({"id": 1})
        assert requests.wait_idle(TIMEOUT)
        assert served.answers[1]["error"]["code"] == REQUEST_CANCELLED
        assert stopped_at and stopped_at[0] < 1000
    finally:
        dispatch.stop()


def test_a_cancellation_for_a_request_that_is_not_there_is_nothing_to_do():
    # It crosses the answer on the wire all the time.
    requests = Requests()
    requests.cancel({"id": 7})
    requests.cancel(None)
    requests.cancel([7])
    assert requests.wait_idle(0)


def test_a_client_that_cannot_be_reached_has_its_requests_cancelled_but_not_its_notifications(gate):
    entered, release, wait = gate
    ran = []
    dispatch = Dispatch(Dispatcher({"wait": wait, "note": lambda s, p: ran.append(p)}), Session())
    served = Served()
    requests = Requests()
    try:
        dispatch.submit(served.job(request(1, "wait"), requests), requests)
        assert entered.wait(TIMEOUT)
        dispatch.submit(served.job(request(2, "note", n=2), requests), requests)
        dispatch.submit(served.job({"jsonrpc": "2.0", "method": "note", "params": {"n": 3}}, requests), requests)

        requests.cancel_all()
        release.set()

        assert requests.wait_idle(TIMEOUT)
        # Nobody to answer the queued one, and it did not run; the running one
        # was flagged and finished (it reached no safe point); the notification
        # is what the client asked to have done, and was.
        assert 2 not in served.answers
        assert ran == [{"n": 3}]
    finally:
        dispatch.stop()


def test_a_cancel_asked_now_abandons_the_request_and_a_plain_one_only_interrupts_it():
    """Review G2: a first Ctrl-C leaves what closes the video of what ran to finish; a second ('now') stops it too."""
    started = threading.Event()
    release = threading.Event()
    seen = {}

    def closing(session, params):
        scope = seen["scope"] = interruption.current()
        started.set()
        release.wait(TIMEOUT)
        seen["interrupted"], seen["abandoned"] = scope.interrupted, scope.abandoned
        while not scope.abandoned and time.monotonic() < seen["deadline"]:
            time.sleep(0.01)
        seen["abandoned at the end"] = scope.abandoned
        return "closed"

    dispatch = Dispatch(Dispatcher({"closing": closing}), Session())
    served = Served()
    requests = Requests()
    try:
        seen["deadline"] = time.monotonic() + TIMEOUT
        dispatch.submit(served.job(request(1, "closing"), requests), requests)
        assert started.wait(TIMEOUT)
        requests.cancel({"id": 1})
        release.set()
        time.sleep(0.2)
        # 'now' is only ever true: anything else is a plain cancel.
        requests.cancel({"id": 1, "now": "yes"})
        time.sleep(0.2)
        assert seen["scope"].interrupted and not seen["scope"].abandoned
        requests.cancel({"id": 1, "now": True})
        assert requests.wait_idle(TIMEOUT)
        assert seen["interrupted"] and not seen["abandoned"] and seen["abandoned at the end"]
    finally:
        dispatch.stop()


def test_a_client_that_cannot_be_reached_abandons_what_it_asked_for(gate):
    """Review G2: nobody is left to keep the video of what ran, and the daemon stops closing it."""
    entered, release, wait = gate
    scopes = []

    def held(session, params):
        scopes.append(interruption.current())
        return wait(session, params)

    dispatch = Dispatch(Dispatcher({"wait": held}), Session())
    served = Served()
    requests = Requests()
    try:
        dispatch.submit(served.job(request(1, "wait"), requests), requests)
        assert entered.wait(TIMEOUT)
        requests.cancel_all()
        assert scopes[0].interrupted and scopes[0].abandoned
        release.set()
        assert requests.wait_idle(TIMEOUT)
    finally:
        dispatch.stop()


def test_a_client_s_level_is_held_between_debug_and_error_and_nothing_else_is_one():
    """Review G4: a quiet client is still told of an error, which is what makes it exit non-zero."""
    import logging

    from partcad_service_json_rpc.transport.dispatch import client_level

    assert client_level(logging.DEBUG) == logging.DEBUG
    assert client_level(logging.INFO) == logging.INFO
    assert client_level(logging.CRITICAL + 1) == logging.ERROR
    assert client_level(1) == logging.DEBUG
    for not_one in (None, True, "debug", 10.0, [10]):
        assert client_level(not_one) is None


def test_a_request_is_told_what_its_client_s_level_lets_through_and_moves_no_logger():
    """Review H1 of the G re-check (it was G4's test of a level set around each request, and back): each request's
    sink passes over the lines under its client's level - the daemon's own for a client that stated none - and passes
    every marker; the shared logger is left where it is."""
    import logging

    from partcad_service_json_rpc.core.session import Session as DaemonSession
    from partcad_service_json_rpc.transport.dispatch import at_level, connection_level

    logger = logging.getLogger("partcad")
    before = logger.level
    seen = []

    def speak(session, params):
        seen.append(logger.level)
        for levelno in (logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR):
            session.emitter.emit("log", {"kind": "log", "levelno": levelno, "message": logging.getLevelName(levelno)})
        session.emitter.emit("log", {"kind": "process_start", "op": "Speak", "package": "//"})
        session.emitter.emit("items", {"name": "//"})
        return "ok"

    session = DaemonSession(settings={"verbosity": "info"})
    dispatch = Dispatch(Dispatcher({"speak": speak}), session)
    requests = Requests()
    try:
        logger.setLevel(logging.DEBUG)
        for n, said, lines in (
            (1, logging.DEBUG, ["DEBUG", "INFO", "WARNING", "ERROR"]),
            (2, None, ["INFO", "WARNING", "ERROR"]),
            (3, logging.ERROR, ["ERROR"]),
        ):
            told = []
            job = Job(
                request(n, "speak"), lambda e, p: told.append((e, p)), lambda r: None, requests.untrack, level=said
            )
            requests.track(job)
            dispatch.submit(job, requests)
            assert requests.wait_idle(TIMEOUT)
            assert [p["message"] for e, p in told if e == "log" and p["kind"] == "log"] == lines
            assert ("log", {"kind": "process_start", "op": "Speak", "package": "//"}) in told
            assert ("items", {"name": "//"}) in told
        assert seen == [logging.DEBUG] * 3 and logger.level == logging.DEBUG
    finally:
        dispatch.stop()
        logger.setLevel(before)
    # A session that cannot say its own level (one standing in for the daemon's) is told everything.
    assert connection_level(object(), None) is None and connection_level(object(), logging.INFO) == logging.INFO

    def sink(event, payload):
        pass

    assert at_level(sink, None) is sink


def test_the_daemon_s_logger_is_at_the_lowest_level_any_connection_needs():
    """Review H1: set as connections state levels and go, and as PartCAD loads - never around a request."""
    import logging

    from partcad_service_json_rpc.core.session import Session as DaemonSession

    logger = logging.getLogger("partcad")
    before = logger.level
    try:
        logger.setLevel(logging.NOTSET)
        started = DaemonSession(settings={"verbosity": "info"})
        assert started.default_log_level() == logging.INFO
        started.apply_log_level()
        assert logger.level == logging.INFO
        verbose, quiet = object(), object()
        started.state_log_level(quiet, logging.ERROR)
        assert logger.level == logging.INFO, "a quiet connection does not raise what the daemon logs"
        started.state_log_level(verbose, logging.DEBUG)
        assert logger.level == logging.DEBUG
        started.state_log_level(verbose, None)
        assert logger.level == logging.INFO
        started.state_log_level(quiet, None)
        assert logger.level == logging.INFO
        # Started with no 'verbosity': the logger is left unset, as it always was, until a connection states a
        # level - and unset again when none does; a connection that states none is told what unset lets through.
        logger.setLevel(logging.NOTSET)
        bare = DaemonSession()
        bare.apply_log_level()
        assert logger.level == logging.NOTSET
        assert bare.default_log_level() == logging.INFO
        bare.state_log_level(verbose, logging.DEBUG)
        assert logger.level == logging.DEBUG
        bare.state_log_level(verbose, None)
        assert logger.level == logging.NOTSET
    finally:
        logger.setLevel(before)


def test_stopping_answers_what_is_still_queued_and_ends_the_thread(gate):
    entered, release, wait = gate
    dispatch = Dispatch(Dispatcher({"wait": wait, "quick": lambda s, p: "ran"}), Session(), name="pc-test-dispatch")
    served = Served()
    dispatch.submit(served.job(request(1, "wait")), "c")
    assert entered.wait(TIMEOUT)
    dispatch.submit(served.job(request(2, "quick")), "c")

    dispatch.stop()

    assert served.answers[2]["error"] == {"code": REQUEST_CANCELLED, "message": STOPPING}
    release.set()
    assert eventually(lambda: not any(t.name.startswith("pc-test-dispatch") for t in threading.enumerate()))
    # And anything sent after is answered the same, not left waiting.
    dispatch.submit(served.job(request(3, "quick")), "c")
    assert served.answers[3]["error"]["message"] == STOPPING


def test_a_handler_that_lets_out_more_than_an_exception_does_not_take_the_thread_with_it():
    def leave(session, params):
        raise SystemExit(3)

    dispatch = Dispatch(Dispatcher({"leave": leave, "quick": lambda s, p: "still here"}), Session())
    served = Served()
    requests = Requests()
    try:
        dispatch.submit(served.job(request(1, "leave"), requests), requests)
        dispatch.submit(served.job(request(2, "quick"), requests), requests)
        assert requests.wait_idle(TIMEOUT)
        assert served.answers[1]["error"]["code"] == INTERNAL_ERROR
        assert served.answers[2]["result"] == "still here"
    finally:
        dispatch.stop()


def test_what_a_request_emits_reaches_its_own_sink_only_while_it_runs():
    seen = []
    session = Session()

    def work(session, params):
        session.emitter.emit("items", params["n"])
        return params["n"]

    dispatch = Dispatch(Dispatcher({"work": work}), session)
    served = Served()
    requests = Requests()
    try:
        dispatch.submit(served.job(request(1, "work", n=1), requests, lambda e, p: seen.append(("a", p))), requests)
        dispatch.submit(served.job(request(2, "work", n=2), requests, lambda e, p: seen.append(("b", p))), requests)
        assert requests.wait_idle(TIMEOUT)
        assert seen == [("a", 1), ("b", 2)]
        session.emitter.emit("items", 3)
        assert seen == [("a", 1), ("b", 2)]
    finally:
        dispatch.stop()


def test_an_answer_that_cannot_be_encoded_is_said_so_and_serving_goes_on():
    # The transport encodes the answer on the dispatch thread; an answer JSON
    # cannot carry must not end serving for everybody.
    import json

    answers = []

    def respond(response):
        answers.append(json.loads(json.dumps(response)))

    dispatch = Dispatch(Dispatcher({"odd": lambda s, p: object(), "quick": lambda s, p: "fine"}), Session())
    requests = Requests()
    try:
        for job in (
            Job(request(1, "odd"), None, respond, requests.untrack),
            Job(request(2, "quick"), None, respond, requests.untrack),
        ):
            requests.track(job)
            dispatch.submit(job, requests)
        assert requests.wait_idle(TIMEOUT)
        assert answers[0]["id"] == 1 and answers[0]["error"]["code"] == INTERNAL_ERROR
        assert answers[1] == {"jsonrpc": "2.0", "id": 2, "result": "fine"}
    finally:
        dispatch.stop()


# ---- what a newer request makes stale ---------------------------------------------


def test_a_request_is_in_a_lane_only_when_it_asks_for_a_cut():
    show = request(1, "inspect.object", package="//pkg", object="bracket", section={"x": [0, 5]})
    assert lanes.lane_of(show) is not None
    # The section, and how a redraw of the same object is drawn, do not tell two apart.
    again = request(2, "inspect.object", package="//pkg", object="bracket", section=None, cam={"machine": "fff"})
    assert lanes.lane_of(again) == lanes.lane_of(show)
    other = request(3, "inspect.object", package="//pkg", object="bolt", section={"x": [0, 5]})
    assert lanes.lane_of(other) != lanes.lane_of(show)
    # A show that says nothing of a section, a summary, and a notification are in none.
    assert lanes.lane_of(request(4, "inspect.object", package="//pkg", object="bracket")) is None
    assert lanes.lane_of(request(5, "inspect.object", object="bracket", section=None, verbal=True)) is None
    assert lanes.lane_of({"jsonrpc": "2.0", "method": "inspect.object", "params": {"section": None}}) is None
    # Nor is one the dispatcher refuses: it would stop the one before it for nothing.
    assert lanes.lane_of({key: value for key, value in show.items() if key != "jsonrpc"}) is None
    assert lanes.lane_of(dict(show, jsonrpc="1.0")) is None

    cut = request(6, "cae.analyze", object="bracket", analysis="fea", scenario="loaded", section={"z": [0, 1]})
    assert lanes.lane_of(cut) is not None
    assert lanes.lane_of(request(7, "cae.analyze", object="bracket", analysis="fea", scenario="loaded")) is None
    assert lanes.lane_of(
        request(8, "cae.analyze", object="bracket", analysis="fea", scenario="loaded", section={"z": [1, 2]})
    ) == lanes.lane_of(cut)
    assert lanes.lane_of(
        request(9, "cae.analyze", object="bracket", analysis="fea", scenario="other", section={"z": [1, 2]})
    ) != lanes.lane_of(cut)
    assert lanes.lane_of(request(10, "render.inline", object="bracket", section={"z": [1, 2]})) is None


def _show(request_id, high):
    return request(request_id, "inspect.object", package="//pkg", object="bracket", section={"x": [0, high]})


def test_a_newer_cut_drops_the_queued_one_and_stops_the_running_one(gate):
    entered, release, wait = gate
    started = threading.Event()
    stopped = threading.Event()

    def show(session, params):
        if params["section"]["x"][1] == 1:
            # The cut of the first: it stops only when stopped from outside.
            scope = interruption.current()
            started.set()
            scope.register(stopped.set)
            assert stopped.wait(TIMEOUT)
            scope.check()
        return params["section"]

    dispatch = Dispatch(Dispatcher({"inspect.object": show, "wait": wait}), Session())
    served = Served()
    requests = Requests()
    try:
        dispatch.submit(served.job(_show(1, 1), requests), requests)
        assert started.wait(TIMEOUT)
        dispatch.submit(served.job(request(2, "wait"), requests), requests)
        dispatch.submit(served.job(_show(3, 2), requests), requests)
        # The running one is stopped, and answered with why.
        assert eventually(lambda: 1 in served.answers)
        assert served.answers[1]["error"] == {"code": REQUEST_CANCELLED, "message": lanes.SUPERSEDED}
        assert entered.wait(TIMEOUT)
        dispatch.submit(served.job(_show(4, 3), requests), requests)
        # Still queued behind 'wait': answered at once, and it never runs.
        assert served.answers[3]["error"] == {"code": REQUEST_CANCELLED, "message": lanes.SUPERSEDED}
        release.set()
        assert requests.wait_idle(TIMEOUT)
        assert served.answers[4]["result"] == {"x": [0, 3]}
    finally:
        dispatch.stop()


def test_a_client_is_told_that_it_waits_whichever_of_its_requests_does(gate, monkeypatch):
    """The one it began to wait with may be cancelled: the next is told, whether it was queued by then or comes later."""
    entered, release, wait = gate
    monkeypatch.setattr(dispatching, "WAITING_AFTER", 1000.0)
    dispatch = Dispatch(Dispatcher({"wait": wait, "quick": lambda s, p: "quick"}), Session())
    served, editor, first, second, third = Served(), Requests(), Told(), Told(), Told()
    waiting = dispatch._waits._waits  # pylint: disable=protected-access

    def time_passes():
        """What the timer does when it goes off."""
        notice = waiting[editor].notice
        notice.function(*notice.args)

    try:
        dispatch.submit(served.job(request(1, "wait"), sink=Told()), "runs")
        assert entered.wait(TIMEOUT)
        dispatch.submit(served.job(request(2, "quick"), editor, sink=first), editor)
        editor.cancel({"id": 2})
        time_passes()
        assert first.words == [] and editor not in waiting
        dispatch.submit(served.job(request(3, "quick"), editor, sink=second), editor)
        dispatch.submit(served.job(request(4, "quick"), editor, sink=third), editor)
        editor.cancel({"id": 3})
        time_passes()
        assert first.words == second.words == [] and third.words == [dispatching.WAITING]
        # Once for a wait, however many more it asks for.
        dispatch.submit(served.job(request(5, "quick"), editor, sink=second), editor)
        assert second.words == [] and len(waiting) == 1
    finally:
        release.set()
        dispatch.stop()


def test_another_clients_cut_of_the_same_object_is_not_stale(gate):
    entered, release, wait = gate
    dispatch = Dispatch(Dispatcher({"inspect.object": lambda s, p: p["section"], "wait": wait}), Session())
    served = Served()
    editor, agent = Requests(), Requests()
    try:
        dispatch.submit(served.job(request(1, "wait"), editor), editor)
        assert entered.wait(TIMEOUT)
        dispatch.submit(served.job(_show(2, 1), editor), editor)
        dispatch.submit(served.job(_show(3, 2), agent), agent)
        release.set()
        assert editor.wait_idle(TIMEOUT) and agent.wait_idle(TIMEOUT)
        assert served.answers[2]["result"] == {"x": [0, 1]}
        assert served.answers[3]["result"] == {"x": [0, 2]}
    finally:
        dispatch.stop()


def test_a_running_request_cancelled_by_its_client_stops_its_cut_too():
    started = threading.Event()

    def show(session, params):
        scope = interruption.current()
        stopped = threading.Event()
        scope.register(stopped.set)
        started.set()
        assert stopped.wait(TIMEOUT)
        raise interruption.Interrupted(scope.reason)

    dispatch = Dispatch(Dispatcher({"inspect.object": show}), Session())
    served = Served()
    requests = Requests()
    try:
        dispatch.submit(served.job(_show(1, 1), requests), requests)
        assert started.wait(TIMEOUT)
        requests.cancel({"id": 1})
        assert requests.wait_idle(TIMEOUT)
        assert served.answers[1]["error"] == {"code": REQUEST_CANCELLED, "message": "Request cancelled"}
    finally:
        dispatch.stop()
