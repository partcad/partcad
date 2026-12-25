#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Requests on different contexts are served at once, and nothing of one is another's.

Specifications 41 to 46 of ``docs/design/server.md`` (section 5.6). Whose turn a
request waits for is ``rpc.turns``, who serves it ``transport.dispatch``, and what
finds a request from whatever thread works for it ``core.serving``. The whole of
it in a real daemon, with two real workspaces, is in ``test_side_by_side_e2e.py``.
"""

import asyncio
import contextvars
import importlib
import inspect
import logging
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from partcad import concurrency, sandbox_lock, sync_threads
from partcad_service_json_rpc.core import cancellation, operations, serving
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc import turns
from partcad_service_json_rpc.rpc.dispatcher import REQUEST_CANCELLED, Dispatcher
from partcad_service_json_rpc.rpc.methods import build_registry
from partcad_service_json_rpc.transport.dispatch import Dispatch, Job, Requests, default_requests
from partcad_utils import interruption
from partcad_utils import logging as pc_logging

# Long enough not to matter on a loaded machine; every wait ends as soon as what
# it waits for happens. What is held to *not* happen is watched for this long.
TIMEOUT = 60
QUIET = 0.3


class Connection:
    """One client: what it asked, what it was answered, and every event it was sent."""

    def __init__(self, dispatch):
        self.dispatch = dispatch
        self.requests = Requests()
        self.answers = {}
        self.events = []
        self.changed = threading.Condition()
        self.asked = 0

    def ask(self, method, **params):
        self.asked += 1
        request = {"jsonrpc": "2.0", "id": self.asked, "method": method, "params": params}

        def respond(response):
            with self.changed:
                self.answers[response["id"]] = response
                self.changed.notify_all()

        def sink(event, payload):
            # As a transport writes one.
            with self.changed:
                self.events.append(serving.notification(event, payload))

        job = Job(request, sink, respond, self.requests.untrack)
        self.requests.track(job)
        self.dispatch.submit(job, self.requests)
        return self.asked

    def answered(self, request_id, timeout=TIMEOUT):
        with self.changed:
            return self.changed.wait_for(lambda: request_id in self.answers, timeout)

    def result(self, request_id):
        assert self.answered(request_id)
        return self.answers[request_id]["result"]


class Held:
    """A handler each call of which waits until the test lets the one it names go."""

    def __init__(self):
        self.entered = []
        self.doors = {}
        self.changed = threading.Condition()

    def __call__(self, session, params):
        name = params["as"]
        with self.changed:
            self.entered.append(name)
            self.changed.notify_all()
        assert self.doors.setdefault(name, threading.Event()).wait(TIMEOUT)
        return name

    def inside(self, name, timeout=TIMEOUT):
        with self.changed:
            return self.changed.wait_for(lambda: name in self.entered, timeout)

    def let_go(self, *names):
        for name in names:
            self.doors.setdefault(name, threading.Event()).set()


@pytest.fixture
def held():
    waiting = Held()
    yield waiting
    waiting.let_go(*waiting.entered)


@pytest.fixture
def daemon(held):
    """Makes a daemon of a registry: 'info' waits for the test, and what else it is given."""
    made = []

    def make(session=None, requests=None, **registry):
        dispatch = Dispatch(
            Dispatcher({"info": held, **{name.replace("_", "."): fn for name, fn in registry.items()}}),
            session if session is not None else Session(),
            requests=requests,
        )
        made.append(dispatch)
        return dispatch

    yield make
    for dispatch in made:
        dispatch.stop()


# ---- 41: a turn for each context ------------------------------------------------


def test_a_request_on_one_context_does_not_wait_for_one_on_another(daemon, held):
    dispatch = daemon(version=lambda s, p: "now")
    one, other = Connection(dispatch), Connection(dispatch)

    first = one.ask("info", context="a", **{"as": "a1"})
    assert held.inside("a1")
    held.let_go("b1")
    assert other.result(other.ask("info", context="b", **{"as": "b1"})) == "b1"
    # And from the same connection as well: a context is who takes turns.
    held.let_go("c1")
    assert one.result(one.ask("info", context="c", **{"as": "c1"})) == "c1"
    # What is about no context is served beside them.
    assert other.result(other.ask("version")) == "now"

    assert first not in one.answers
    held.let_go("a1")
    assert one.result(first) == "a1"


def test_two_requests_on_one_context_are_served_one_after_the_other_and_connections_take_turns(daemon, held):
    dispatch = daemon()
    editor, pc = Connection(dispatch), Connection(dispatch)
    editor.ask("info", context="a", **{"as": "editor 1"})
    assert held.inside("editor 1")
    waiting = [editor.ask("info", context="a", **{"as": name}) for name in ("editor 2", "editor 3")]
    typed = pc.ask("info", context="a", **{"as": "pc"})
    assert not held.inside("editor 2", timeout=QUIET) and not held.inside("pc", timeout=0)

    held.let_go("editor 1", "editor 2", "editor 3", "pc")
    for request_id in waiting:
        assert editor.answered(request_id)
    assert pc.answered(typed)
    assert held.entered == ["editor 1", "editor 2", "pc", "editor 3"]


def test_no_more_contexts_are_served_at_once_than_the_daemon_is_told(daemon, held):
    dispatch = daemon(requests=2, version=lambda s, p: "now")
    client = Connection(dispatch)
    for name in ("a", "b", "c"):
        client.ask("info", context=name, **{"as": name})
    assert held.inside("a") and held.inside("b")
    assert not held.inside("c", timeout=QUIET)
    # What is about no context is not one of them.
    assert client.result(client.ask("version")) == "now"
    held.let_go("a")
    assert held.inside("c")


def test_a_daemon_that_is_told_nothing_serves_a_context_for_each_core_and_never_one_alone(monkeypatch):
    from partcad_service_json_rpc.transport import dispatch

    monkeypatch.setattr(dispatch, "cpu_cores", lambda: 1)
    assert default_requests() > 1
    monkeypatch.setattr(dispatch, "cpu_cores", lambda: 48)
    assert default_requests() == 48


def test_a_request_cancelled_while_it_waits_for_its_turn_is_answered_beside_the_one_it_waits_for(daemon, held):
    dispatch = daemon()
    client = Connection(dispatch)
    first = client.ask("info", context="a", **{"as": "a1"})
    assert held.inside("a1")
    second = client.ask("info", context="a", **{"as": "a2"})
    client.requests.cancel({"id": second})
    assert client.answered(second) and client.answers[second]["error"]["code"] == REQUEST_CANCELLED
    assert first not in client.answers


def test_threads_end_with_the_daemon(daemon, held):
    dispatch = daemon()
    client = Connection(dispatch)
    held.let_go("a", "b")
    for name in ("a", "b"):
        assert client.result(client.ask("info", context=name, **{"as": name})) == name
    dispatch.stop()
    deadline = time.monotonic() + TIMEOUT
    while dispatch._threads and time.monotonic() < deadline:
        time.sleep(0.01)
    assert dispatch._threads == 0


# ---- 42: whose events they are ----------------------------------------------------


def logs(connection):
    return [event["params"]["message"] for event in connection.events if event["method"] == "log"]


@pytest.fixture
def forwarded():
    """A session PartCAD's logger is forwarded to, as a daemon's is."""
    from partcad_utils import logging_remote_server

    session = Session(settings={"verbosity": "debug"})
    session.apply_log_level()
    logger = logging.getLogger("partcad")
    logging_remote_server.init(hook=session._log_hook)
    try:
        yield session
    finally:
        logging_remote_server.fini()
        logger.setLevel(logging.NOTSET)


def test_what_a_request_logs_from_any_thread_reaches_its_own_connection_and_says_which_request(daemon, forwarded):
    pool = sync_threads.ThreadPoolManager(4)
    both = threading.Barrier(2)

    async def everywhere(who):
        async def on_a_slot():
            # On a pool's thread, with the other request's work on another.
            both.wait(TIMEOUT)
            pc_logging.info("%s: from a slot" % who)
            await pool.run(pc_logging.info, "%s: from a slot's slot" % who)

        pc_logging.info("%s: from its own thread" % who)
        await pool.run_async(on_a_slot)
        await pool.run_detached(pc_logging.info, "%s: from the other pool" % who)
        await asyncio.to_thread(pc_logging.error, "%s: an error, from a borrowed thread" % who)

    def work(session, params):
        asyncio.run(everywhere(params["who"]))
        session.emitter.info("%s: an event" % params["who"])

    dispatch = daemon(session=forwarded, test=work)
    connections = {who: Connection(dispatch) for who in ("a", "b")}
    # So that the two have different ids.
    connections["b"].asked = 40
    try:
        asked = {who: client.ask("test", context=who, who=who) for who, client in connections.items()}
        for who, client in connections.items():
            assert client.answered(asked[who])
            assert logs(client) == [
                "%s: from its own thread" % who,
                "%s: from a slot" % who,
                "%s: from a slot's slot" % who,
                "%s: from the other pool" % who,
                "%s: an error, from a borrowed thread" % who,
            ]
            assert client.events[-1]["params"] == "%s: an event" % who
            assert {event["request"] for event in client.events} == {asked[who]}
    finally:
        pool.shutdown()


def test_what_is_logged_for_no_request_reaches_no_connection_and_is_in_the_daemon_s_own_log(tmp_path, daemon, held):
    from partcad_utils import logging_remote_server

    session = Session(settings={"verbosity": "debug"})
    session.apply_log_level()
    logging_remote_server.init(hook=session._log_hook, log_file=str(tmp_path / "partcad.log"))
    left = {}

    def work(session, params):
        # A thread that outlives the request, and runs in its context.
        left["thread"] = threading.Thread(target=contextvars.copy_context().run, args=(late,))

    over = threading.Event()

    def late():
        assert over.wait(TIMEOUT)
        pc_logging.info("after the answer")

    try:
        dispatch = daemon(session=session, test=work)
        busy, client = Connection(dispatch), Connection(dispatch)
        busy.ask("info", context="busy", **{"as": "busy"})
        assert held.inside("busy")
        assert client.answered(client.ask("test", context="a"))
        assert client.requests.wait_idle(TIMEOUT)

        pc_logging.info("for nobody")
        left["thread"].start()
        over.set()
        left["thread"].join(TIMEOUT)

        assert logs(busy) == [] and logs(client) == []
        kept = (tmp_path / "partcad.log").read_text()
        assert "for nobody" in kept and "after the answer" in kept
    finally:
        logging_remote_server.fini()
        logging.getLogger("partcad").setLevel(logging.NOTSET)


def test_a_process_of_one_request_does_not_wait_for_one_of_another(daemon, held):
    """The lock that keeps processes from nesting was the program's, and nothing said that a request waited at it."""

    def work(session, params):
        with pc_logging.Process("Work", params["as"]):
            return held(session, params)

    dispatch = daemon(test=work)
    client = Connection(dispatch)
    client.ask("test", context="a", **{"as": "a"})
    assert held.inside("a")
    client.ask("test", context="b", **{"as": "b"})
    assert held.inside("b")


def test_a_pool_s_thread_is_part_of_the_request_it_works_for(daemon):
    """Not only for what it says: what cancels the request finds what runs there, and a safe point there stops it."""
    seen = {}

    def work(session, params):
        def here():
            seen["request"] = serving.current()
            seen["scope"] = interruption.current()
            cancellation.check()

        seen["asked in"] = (serving.current(), interruption.current())
        asyncio.run(sync_threads.threadpool_manager.run(here))

    client = Connection(daemon(test=work))
    assert client.answered(client.ask("test", context="a"))
    assert (seen["request"], seen["scope"]) == seen["asked in"]
    assert seen["request"] is not None and seen["scope"] is not None


# ---- 43: the three kinds -------------------------------------------------------------


def test_every_method_is_a_context_s_nobody_s_or_everybody_s():
    kinds = (turns.CONTEXTS, turns.NOBODYS, turns.EVERYBODYS)
    registered = set(build_registry())
    said = set().union(*kinds)
    assert registered - said == set(), "say in 'rpc.turns' whose turn these wait for"
    assert said - registered == set(), "these are no methods any more"
    assert sum(len(kind) for kind in kinds) == len(said), "a method is of one kind"


def test_a_method_that_reads_a_context_is_served_in_its_turn():
    """What is served beside anything must not touch what is reloaded in place under a context's turn."""
    from partcad_service_json_rpc.rpc import methods

    for name in turns.NOBODYS & set(methods._OPERATIONS):
        source = inspect.getsource(methods._OPERATIONS[name])
        for forbidden in ("_ctx(", "partcad_ctx", ".contexts"):
            assert forbidden not in source, "%s reads a context (%s): it is a context's" % (name, forbidden)


def test_what_is_everybody_s_is_served_alone(daemon, held):
    running = threading.Event()
    done = threading.Event()

    def reset(session, params):
        running.set()
        assert done.wait(TIMEOUT)
        return "reset"

    dispatch = daemon(daemon_reset=reset, version=lambda s, p: "now")
    one, other = Connection(dispatch), Connection(dispatch)
    one.ask("info", context="a", **{"as": "a1"})
    before = one.ask("info", context="a", **{"as": "a2"})
    assert held.inside("a1")
    try:
        alone = one.ask("daemon.reset")
        after = one.ask("info", context="b", **{"as": "b1"})
        # It was sent after two requests of its own, which are served first.
        held.let_go("a1")
        assert held.inside("a2")
        assert not running.is_set()
        # And from now on nothing else starts, whoever asks and whatever for.
        beside = other.ask("info", context="c", **{"as": "c1"})
        version = other.ask("version")
        assert not held.inside("c1", timeout=QUIET) and version not in other.answers

        held.let_go("a2")
        assert running.wait(TIMEOUT)
        assert one.answered(before)
        assert not held.inside("b1", timeout=QUIET) and not held.inside("c1", timeout=0)
        assert version not in other.answers
    finally:
        done.set()
    held.let_go("b1", "c1")
    assert one.result(alone) == "reset"
    assert one.answered(after) and other.answered(beside) and other.answered(version)


def test_a_request_that_is_everybody_s_and_cancelled_holds_nobody_up(daemon, held):
    dispatch = daemon(daemon_reset=lambda s, p: pytest.fail("it was cancelled"))
    one, other = Connection(dispatch), Connection(dispatch)
    one.ask("info", context="a", **{"as": "a1"})
    assert held.inside("a1")
    reset = other.ask("daemon.reset")
    waiting = one.ask("info", context="b", **{"as": "b1"})
    assert not held.inside("b1", timeout=QUIET)
    held.let_go("b1")
    other.requests.cancel({"id": reset})
    assert other.answered(reset)
    # With the one before it still running, and nothing else asked meanwhile.
    assert one.answered(waiting)


# ---- 44: the context a connection means ---------------------------------------------


@pytest.fixture
def workspaces(tmp_path, monkeypatch):
    """A session with the real 'partcad', and two packages it can load."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "partcad.yaml").write_text("name: //%s\ndesc: the package %s\n" % (name, name))
    session = Session()
    session.partcad = importlib.import_module("partcad")
    return session, {name: str(tmp_path / name) for name in ("one", "two")}


def loaded(connection):
    return [event["params"]["root"] for event in connection.events if event["method"] == "packageLoaded"]


def test_a_request_that_names_no_context_is_about_the_one_its_own_connection_loaded(daemon, workspaces):
    session, path = workspaces
    registry = {name.replace(".", "_"): fn for name, fn in build_registry().items() if name in turns._MAKERS}

    def which(session, params):
        ctx = operations._ctx(session, params)
        return ctx.name if ctx is not None else None

    dispatch = daemon(session=session, test=which, **{k: v for k, v in registry.items() if k != "ensure_loaded"})
    editor, pc = Connection(dispatch), Connection(dispatch)
    assert editor.answered(editor.ask("package.load", path=path["one"]))
    assert loaded(editor) == ["//one"]

    made = pc.result(pc.ask("context.create", url=Path(path["two"]).as_uri()))["context"]
    assert pc.result(pc.ask("test", context=made)) == "//two"

    assert editor.result(editor.ask("test")) == "//one"
    # The other's too, which moves for each of them alone.
    assert pc.result(pc.ask("test")) == "//two"
    # And one that loaded nothing is about nothing, whatever the others did.
    stranger = Connection(dispatch)
    assert stranger.result(stranger.ask("test")) is None


def test_a_request_is_about_the_context_loaded_before_it_was_sent_not_since(daemon, workspaces, held):
    session, path = workspaces

    def which(session, params):
        if params.get("as"):
            held(session, params)
        return operations._ctx(session, params).name

    dispatch = daemon(session=session, test=which, package_load=operations.package_load)
    editor = Connection(dispatch)
    editor.ask("package.load", path=path["one"])
    slow = editor.ask("test", **{"as": "slow"})
    editor.ask("package.load", path=path["two"])
    # Served beside it, since it is about another package.
    assert editor.result(editor.ask("test")) == "//two"
    assert slow not in editor.answers
    held.let_go("slow")
    assert editor.result(slow) == "//one"
    # Nothing it moved on from is kept.
    assert editor.requests.wait_idle(TIMEOUT)
    deadline = time.monotonic() + TIMEOUT
    while len(editor.requests.client.contexts) > 1 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert [ctx.name for ctx in editor.requests.client.contexts.values()] == ["//two"]


def test_a_context_dropped_under_a_client_that_names_it_is_made_again(workspaces):
    session, path = workspaces
    made = operations.context_create(session, {"url": Path(path["one"]).as_uri()})["context"]
    # Another command changed the package between this client's two requests.
    (Path(path["one"]) / "partcad.yaml").write_text("name: //one\ndesc: changed since\n")
    operations._invalidate_context(session, {"context": made})
    assert session.contexts == {} and session.partcad_ctx is None

    ctx = operations._ctx(session, {"context": made})
    assert ctx.get_project("//one").desc == "changed since"
    assert session.contexts == {made: ctx}
    with pytest.raises(operations.JsonRpcError, match="Unknown context"):
        operations._ctx(session, {"context": "never made"})


# ---- 45: what the process is sized by -------------------------------------------------


def test_no_request_changes_what_the_process_is_sized_by(daemon, workspaces, monkeypatch):
    session, path = workspaces
    monkeypatch.setattr(sandbox_lock, "process_slots", sandbox_lock.ProcessSlots(8))
    from partcad import cache_hash
    from partcad.lint.lint import Linting
    from partcad.qual.qualification import Qualification

    pools = sync_threads.threadpool_manager

    def sizes():
        return (
            session.partcad.sandbox_lock.process_slots.count,
            pools.constrained_executor.size,
            pools.unconstrained_executor.size,
            cache_hash.fingerprint_sample_size(),
            Qualification.MAX_CONCURRENT_TESTS,
            Linting.MAX_CONCURRENT_CHECKS,
            concurrency.default_limit(),
        )

    own = sizes()
    held_to = {}

    def look(session, params):
        ctx = operations._ctx(session, params)
        allowance = sandbox_lock._allowance.get()
        held_to[ctx.name] = allowance.count if allowance is not None else None
        ctx.get_all_tests()
        assert sizes() == own

    dispatch = daemon(session=session, context_create=operations.context_create, test=look)
    client = Connection(dispatch)
    for name, asks in (("one", 5), ("two", 64)):
        config = {"threadsMax": asks, "fileFingerprintSampleSize": 10}
        made = client.result(client.ask("context.create", url=Path(path[name]).as_uri(), userConfig=config))["context"]
        client.result(client.ask("test", context=made))
        assert sizes() == own
    # One that asks for less is held to it, and one that asks for more has what there is.
    assert held_to == {"//one": 5, "//two": None}
    # And none of it is left to anybody.
    assert sandbox_lock._allowance.get() is None


def test_a_request_held_to_fewer_sandboxes_takes_no_more_and_leaves_the_rest_to_others(monkeypatch):
    slots = sandbox_lock.ProcessSlots(8)
    monkeypatch.setattr(sandbox_lock, "process_slots", slots)

    def request():
        sandbox_lock.limit(SimpleNamespace(threads_max=4))
        # Asked again by the next thing the request does: the same four.
        sandbox_lock.limit(SimpleNamespace(threads_max=4))
        most = 0
        running = 0

        async def sandbox():
            nonlocal most, running
            async with slots.slot_async():
                running += 1
                most = max(most, running)
                await asyncio.sleep(0.01)
                running -= 1

        async def many():
            await asyncio.gather(*(sandbox() for _ in range(20)))

        asyncio.run(many())
        return most

    assert contextvars.copy_context().run(request) == 4
    assert slots._in_use == 0
    with slots.slot(), slots.slot(), slots.slot(), slots.slot(), slots.slot():
        assert slots._in_use == 5


# ---- 46: a reload -------------------------------------------------------------------


def test_a_reload_leaves_no_warm_context_on_the_modules_it_replaced(monkeypatch, workspaces):
    session, path = workspaces
    made = operations.context_create(session, {"url": Path(path["one"]).as_uri()})["context"]
    client = serving.Client()
    client.turn = "loaded"
    with serving.serving(serving.Serving(client=client, turn="loaded")):
        operations.package_load(session, {"path": path["two"]})
        assert session.partcad_ctx.name == "//two"
    assert list(session.contexts) == [made]

    # What a reload does to the contexts, without doing it to the modules every
    # other test here holds.
    monkeypatch.setattr(session.partcad, "fini", lambda: None)
    from partcad_service_json_rpc.core import session as session_module

    monkeypatch.setattr(session_module, "sys", SimpleNamespace(modules={}))
    monkeypatch.setattr(session_module.importlib, "reload", lambda module: module)
    old = dict(session.contexts)
    session.load_partcad()
    assert session.contexts == {} and client.contexts == {} and session.partcad_ctx is None

    # Each is made again when it is asked for, by whoever goes on asking.
    assert operations._ctx(session, {"context": made}) is not old[made]
    with serving.serving(serving.Serving(client=client, turn="loaded")):
        assert operations._ctx(session, {}).name == "//two"


def test_behind_a_server_activate_reloads_nothing(monkeypatch, workspaces):
    from partcad_utils.server_policy import ServerPolicy

    session, path = workspaces
    made = operations.context_create(session, {"url": Path(path["one"]).as_uri()})["context"]
    warm = session.contexts[made]
    session.policy = ServerPolicy(root=path["one"])
    monkeypatch.setattr(session, "load_partcad", lambda: pytest.fail("a server runs a release"))
    monkeypatch.setattr(session.partcad.healthcheck.tests, "run_healthchecks", lambda: None)
    said = []
    session.emitter.set_sink(lambda event, payload: said.append(event))

    operations.activate(session, {})

    assert said == ["loaded"]
    assert session.contexts == {made: warm}
    assert turns.kind_of(session, "activate") == turns.NOBODY
    session.policy = None
    assert turns.kind_of(session, "activate") == turns.EVERYBODY
