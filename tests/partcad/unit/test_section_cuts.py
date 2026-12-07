#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How a cut is run, whatever it is a cut of: 'partcad.section_cuts'.

One of a part at a time, the same question asked twice cut once, a few kept in
memory, and stopped when the request that asked for it is interrupted - the
sandbox's task cancelled, which is what kills its process tree.
"""

import asyncio
import threading
import time

import pytest

from partcad import section_cuts, shape_envelope
from partcad_utils import interruption


@pytest.fixture(autouse=True)
def no_cuts_kept():
    section_cuts.forget()
    yield
    section_cuts.forget()


def _answer(cut="made", errors=()):
    return 0, shape_envelope.serialize({"success": True, "exception": None, "cut": cut, "errors": list(errors)}), ""


class Sandbox:
    """A runtime whose every run waits for 'release' (when given), counting how many run at once."""

    def __init__(self, release=None, answer=None):
        self.release = release
        self.answer = answer or _answer()
        self.runs = []
        self.running = 0
        self.most = 0
        self.cancelled = 0
        self.started = threading.Event()
        self._lock = threading.Lock()

    async def ensure_async(self, requirement):
        pass

    async def run_async(self, argv, stdin):
        request = shape_envelope.deserialize(stdin() if callable(stdin) else stdin)
        with self._lock:
            self.runs.append(request)
            self.running += 1
            self.most = max(self.most, self.running)
        self.started.set()
        try:
            if self.release is not None:
                while not self.release.is_set():
                    await asyncio.sleep(0.01)
            return self.answer
        except asyncio.CancelledError:
            # Where 'runtime' kills the process tree.
            self.cancelled += 1
            raise
        finally:
            with self._lock:
                self.running -= 1


class Context:
    def __init__(self, sandbox):
        self.sandbox = sandbox

    def get_python_runtime(self, version=None):
        return self.sandbox


def _cut(context, owner="//pkg:part", section=1, key="same", scope=None):
    async def run():
        return await section_cuts.run_async(
            context, owner, "section.py", {"section": {"x": [0, section]}}, key=key, failed="Failed to cut"
        )

    with interruption.serving(scope):
        return asyncio.run(run())


def _until(condition, timeout=10):
    """Wait for 'condition' to hold, for up to 'timeout' seconds; whether it did."""
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            return False
        threading.Event().wait(0.01)
    return True


def _waiting(owner):
    """How many cuts of 'owner' wait for their turn."""
    with section_cuts._lock:
        lane = section_cuts._lanes.get(owner)
        return 0 if lane is None else len(lane.waiting)


def _in_threads(*calls):
    """Run each call on a thread of its own, at once; what each returned or raised, in order."""
    results = [None] * len(calls)

    def run(index, call):
        try:
            results[index] = call()
        except BaseException as e:  # noqa: B036
            results[index] = e

    threads = [threading.Thread(target=run, args=(index, call)) for index, call in enumerate(calls)]
    for thread in threads:
        thread.start()
    return threads, results


def test_a_part_is_cut_once_at_a_time_and_another_part_meanwhile():
    release = threading.Event()
    sandbox = Sandbox(release)
    context = Context(sandbox)
    threads, results = _in_threads(
        lambda: _cut(context, section=1, key="a"),
        lambda: _cut(context, section=2, key="b"),
        lambda: _cut(context, owner="//pkg:other", section=3, key="c"),
    )
    try:
        # The other part's cut runs; the second of this part's waits its turn
        # rather than start a second sandbox over the same part.
        assert _until(lambda: sandbox.running == 2 and _waiting("//pkg:part") == 1)
        assert sandbox.running == 2
        assert section_cuts.busy("//pkg:part") and section_cuts.busy("//pkg:other")
    finally:
        release.set()
        for thread in threads:
            thread.join(10)
    assert all(isinstance(result, section_cuts.Cut) for result in results), results
    assert len(sandbox.runs) == 3 and sandbox.most == 2
    assert not section_cuts.busy("//pkg:part")


def test_the_same_question_asked_meanwhile_is_cut_once():
    release = threading.Event()
    sandbox = Sandbox(release)
    context = Context(sandbox)
    threads, results = _in_threads(lambda: _cut(context), lambda: _cut(context))
    try:
        assert _until(lambda: sandbox.running == 1 and _waiting("//pkg:part") == 1)
    finally:
        release.set()
        for thread in threads:
            thread.join(10)
    assert len(sandbox.runs) == 1
    assert results[0] is results[1]


def test_the_answer_is_remembered_before_the_turn_is_handed_on(monkeypatch):
    # The gap between the two is where the one that waited with the same
    # question would find nothing and cut it again: it is handed the turn on its
    # own thread, at once.
    remembered_at_release = []
    release = section_cuts._release

    def releasing(owner):
        remembered_at_release.append(section_cuts.kept(owner))
        release(owner)

    monkeypatch.setattr(section_cuts, "_release", releasing)
    _cut(Context(Sandbox()))
    assert remembered_at_release == [1]


def test_a_question_not_to_be_remembered_is_cut_every_time():
    sandbox = Sandbox()
    context = Context(sandbox)
    _cut(context, key=None)
    _cut(context, key=None)
    assert len(sandbox.runs) == 2


def test_a_part_keeps_its_last_few_of_each_kind_and_the_last_few_parts_keep_any():
    sandbox = Sandbox()
    context = Context(sandbox)
    for k in range(section_cuts.CUTS_PER_PART + 1):
        _cut(context, key=k)
    assert section_cuts.kept("//pkg:part") == section_cuts.CUTS_PER_PART
    for k in range(section_cuts.PARTS_KEPT):
        _cut(context, owner="//pkg:part%d" % k, key=0)
    assert section_cuts.kept("//pkg:part") == 0
    assert section_cuts.kept("//pkg:part%d" % (section_cuts.PARTS_KEPT - 1)) == 1


@pytest.mark.parametrize(
    "answer, message",
    [
        ((1, b"", ""), r"Failed to cut \("),
        ((0, b"", "Traceback: it broke"), "it broke"),
        ((0, shape_envelope.serialize({"success": False, "exception": "no kernel"}), ""), "no kernel"),
        ((0, shape_envelope.serialize(["not", "an", "answer"]), ""), "Failed to cut"),
    ],
)
def test_a_sandbox_that_did_not_cut_is_a_failure_and_is_not_remembered(answer, message):
    sandbox = Sandbox(answer=answer)
    context = Context(sandbox)
    for _ in range(2):
        with pytest.raises(Exception, match=message):
            _cut(context)
    assert len(sandbox.runs) == 2
    assert not section_cuts.busy("//pkg:part")


def test_an_answer_the_caller_refuses_is_not_remembered():
    sandbox = Sandbox(answer=_answer(cut=None))
    context = Context(sandbox)

    def refuse(cut):
        raise Exception("no tree")

    async def run():
        return await section_cuts.run_async(
            context, "//pkg:part", "section.py", {"section": {"x": [0, 1]}}, key="k", check=refuse
        )

    for _ in range(2):
        with pytest.raises(Exception, match="no tree"):
            asyncio.run(run())
    assert len(sandbox.runs) == 2


def test_what_could_not_be_cut_is_the_callers_to_pass_on():
    cut = _cut(Context(Sandbox(answer=_answer(cut=None, errors=["nothing inside"]))))
    assert cut.cut is None and cut.errors == ["nothing inside"]


def test_an_interrupted_request_kills_its_cut_and_the_part_is_free_again():
    release = threading.Event()
    sandbox = Sandbox(release)
    context = Context(sandbox)
    scope = interruption.Scope()
    threads, results = _in_threads(lambda: _cut(context, scope=scope))
    try:
        assert sandbox.started.wait(10)
        scope.interrupt("Superseded")
        threads[0].join(10)
    finally:
        # Never reached by a cut that stopped, which is the point; a test that
        # failed above must not leave one polling for ever.
        release.set()
        threads[0].join(10)
    assert isinstance(results[0], interruption.Interrupted) and results[0].reason == "Superseded"
    assert sandbox.cancelled == 1
    assert not section_cuts.busy("//pkg:part")
    # Nothing was remembered of it: the next ask cuts.
    assert isinstance(_cut(context), section_cuts.Cut)
    assert len(sandbox.runs) == 2


def test_an_interrupted_request_waiting_its_turn_stops_waiting_and_the_next_gets_it():
    release = threading.Event()
    sandbox = Sandbox(release)
    context = Context(sandbox)
    scope = interruption.Scope()
    first, first_result = _in_threads(lambda: _cut(context, key="a"))
    waiting, third = [], []
    try:
        assert sandbox.started.wait(10)
        waiting, waiting_result = _in_threads(lambda: _cut(context, key="b", scope=scope))
        # In the queue, not stopped at the door: what is under test is a wait
        # that is interrupted.
        assert _until(lambda: _waiting("//pkg:part") == 1)
        third, third_result = _in_threads(lambda: _cut(context, key="c"))
        assert _until(lambda: _waiting("//pkg:part") == 2)
        scope.interrupt()
        waiting[0].join(10)
        assert isinstance(waiting_result[0], interruption.Interrupted)
        assert _waiting("//pkg:part") == 1
    finally:
        release.set()
        for thread in first + waiting + third:
            thread.join(10)
    assert isinstance(first_result[0], section_cuts.Cut) and isinstance(third_result[0], section_cuts.Cut)
    # The one that stopped waiting never ran.
    assert [run["section"]["x"][1] for run in sandbox.runs] == [1, 1]
    assert not section_cuts.busy("//pkg:part")


def test_a_request_interrupted_before_it_cut_starts_no_sandbox():
    sandbox = Sandbox()
    scope = interruption.Scope()
    scope.interrupt("gone")
    with pytest.raises(interruption.Interrupted, match="gone"):
        _cut(Context(sandbox), scope=scope)
    assert sandbox.runs == []


def test_a_cut_outside_any_request_runs_to_its_end():
    assert interruption.current() is None
    assert isinstance(_cut(Context(Sandbox())), section_cuts.Cut)


def test_fresh_copies_the_structure_and_shares_the_bytes():
    payload = b"brep"
    tree = {"name": "a", "brep": payload, "children": [{"brep": payload}]}
    copied = section_cuts.fresh(tree)
    assert copied == tree and copied is not tree and copied["children"][0] is not tree["children"][0]
    assert copied["brep"] is payload
