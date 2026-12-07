#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Running a cut: one way for every section PartCAD cuts, of an object or of an analysis result.

The Digital Thread's section sliders cut two kinds of thing - an object's
geometry ('shape_section', and 'shape_visible' for a print) and an analysis
result ('cae') - each in a sandbox, by a wrapper of its own. What happens around
the wrapper is the same for all of them, and is here:

  * **One cut of a part at a time.** Every cut names the part it is of (its
    'owner'), and a part's cuts take turns ('_turn'): a second one waits for the
    first, in the order they came, rather than starting a second sandbox over
    the same geometry. Two that ask the same question are one cut: whoever
    waited reads the answer the first one left.

  * **Remembered in memory, never on disk.** A part keeps its last
    'CUTS_PER_PART' cuts of each kind - the section on screen and the two before
    it, which is what a slider dragged back and forth comes back to - and the
    cuts of the last 'PARTS_KEPT' parts cut. A cut is only ever a view of
    something kept elsewhere, cheap to make again, and every release of a slider
    is a new one, so a cache of them on disk would be one that only grows. What a
    caller makes of a cut - the glTF of its shapes - is kept with it ('Cut.drawn')
    and goes when it goes.

  * **Stopped when nobody wants it.** A cut runs inside the scope of the request
    that asked for it (``partcad_utils.interruption``), and registers there how
    to stop it: the task awaiting its sandbox is cancelled, which kills the
    sandbox's process tree ('runtime') - and, in the 'docker' sandbox, what that
    started in its container, before the next cut of the part may start
    ('runtime_python_docker'). One still waiting for its turn just stops
    waiting. Either raises ``Interrupted``, which is what the request is answered
    with. The daemon interrupts a request that was cancelled, or that a newer one
    of its client asked for the same thing differently
    (``partcad_service_json_rpc.core.lanes``) - which is how releasing a slider
    three times quickly cuts once, at the last place.

  * **One reading of the answer.** Every cut wrapper answers alike
    ('wrappers/section_box.py'): '{"success", "exception", "cut", "errors"}'. A
    process that did not finish, or that wrote to stderr, or answered a failure,
    is raised here; 'errors' - what could not be cut, or why nothing was - is
    the caller's to pass on.
"""

import asyncio
import collections
import contextlib
import threading
from typing import Callable, Optional

from partcad_utils import interruption

from . import sandbox_versions, shape_envelope, wrapper
from .process_crash import describe_exit_code

# How many cuts of each kind a part keeps, and how many parts keep any.
CUTS_PER_PART = 3
PARTS_KEPT = 16


class Cut:
    """What a cut wrapper answered: 'cut', 'errors', and the rest of its 'answer'.

    'drawn' is what a caller derives from the cut and keeps for as long as the
    cut is kept (see 'shape_gltf.convert_async'). 'cut' is shared by everyone the
    cut is handed to: read it, or copy it ('fresh') before changing it.
    """

    __slots__ = ("answer", "cut", "errors", "drawn")

    def __init__(self, answer: dict):
        self.answer = answer
        self.cut = answer.get("cut")
        self.errors = [str(error) for error in answer.get("errors") or []]
        self.drawn: dict = {}


def fresh(value):
    """'value' with every dict and list in it copied: what a cut hands a caller that may change it.

    The bytes of the geometry are shared - nothing changes those in place.
    """
    if isinstance(value, dict):
        return {key: fresh(item) for key, item in value.items()}
    if isinstance(value, list):
        return [fresh(item) for item in value]
    return value


# The cuts kept: owner -> kind (the wrapper) -> question -> Cut, the most
# recently used last at every level.
_kept: "collections.OrderedDict" = collections.OrderedDict()
# The parts being cut: owner -> _Lane.
_lanes: dict = {}
_lock = threading.Lock()


def _remembered(owner, kind, key) -> Optional[Cut]:
    if key is None:
        return None
    with _lock:
        kinds = _kept.get(owner)
        cuts = kinds.get(kind) if kinds is not None else None
        if cuts is None or key not in cuts:
            return None
        _kept.move_to_end(owner)
        cuts.move_to_end(key)
        return cuts[key]


def _remember(owner, kind, key, cut: Cut) -> None:
    if key is None:
        return
    with _lock:
        kinds = _kept.setdefault(owner, {})
        _kept.move_to_end(owner)
        cuts = kinds.setdefault(kind, collections.OrderedDict())
        cuts[key] = cut
        cuts.move_to_end(key)
        while len(cuts) > CUTS_PER_PART:
            cuts.popitem(last=False)
        while len(_kept) > PARTS_KEPT:
            _kept.popitem(last=False)


def forget() -> None:
    """Drop every cut this process keeps."""
    with _lock:
        _kept.clear()


def kept(owner) -> int:
    """How many cuts 'owner' keeps, of every kind."""
    with _lock:
        return sum(len(cuts) for cuts in (_kept.get(owner) or {}).values())


class _Lane:
    """One part's cuts: whether one is running, and who waits for it, in order."""

    __slots__ = ("busy", "waiting")

    def __init__(self):
        self.busy = False
        self.waiting: collections.deque = collections.deque()


class _Waiter:
    __slots__ = ("loop", "future")

    def __init__(self, loop, future):
        self.loop = loop
        self.future = future


def busy(owner) -> bool:
    """Whether a cut of 'owner' is running."""
    with _lock:
        lane = _lanes.get(owner)
        return lane is not None and lane.busy


def _release(owner) -> None:
    """End a turn: hand it to whoever waited longest, on their own loop, or leave the part idle."""
    while True:
        with _lock:
            lane = _lanes.get(owner)
            if lane is None:
                return
            if not lane.waiting:
                del _lanes[owner]
                return
            waiter = lane.waiting.popleft()
        try:
            waiter.loop.call_soon_threadsafe(_grant, owner, waiter)
            return
        except RuntimeError:
            # Its loop has closed: nobody is waiting there any more.
            continue


def _grant(owner, waiter) -> None:
    if waiter.future.done():
        # It stopped waiting before its turn came: the next one's.
        _release(owner)
    else:
        waiter.future.set_result(True)


@contextlib.asynccontextmanager
async def _turn(owner, scope):
    """Wait for 'owner''s turn, and hold it for the block. Interrupting 'scope' stops the wait."""
    loop = asyncio.get_running_loop()
    with _lock:
        lane = _lanes.get(owner)
        if lane is None:
            lane = _lanes[owner] = _Lane()
        waiter = None
        if lane.busy:
            waiter = _Waiter(loop, loop.create_future())
            lane.waiting.append(waiter)
        lane.busy = True
    if waiter is not None:
        unregister = None
        if scope is not None:
            unregister = scope.register(lambda: loop.call_soon_threadsafe(waiter.future.cancel))
        try:
            await waiter.future
        except BaseException:
            with _lock:
                waiting = waiter in lane.waiting
                if waiting:
                    lane.waiting.remove(waiter)
            if not waiting and waiter.future.done() and not waiter.future.cancelled():
                # The turn came, and is given up unused.
                _release(owner)
            if scope is not None:
                scope.check()
            raise
        finally:
            if unregister is not None:
                unregister()
    try:
        yield
    finally:
        _release(owner)


async def _interruptible(scope, coroutine):
    """Await 'coroutine' as a task 'scope' cancels when it is interrupted; that raises ``Interrupted``."""
    if scope is None:
        return await coroutine
    loop = asyncio.get_running_loop()
    task = loop.create_task(coroutine)
    unregister = scope.register(lambda: loop.call_soon_threadsafe(task.cancel))
    try:
        return await task
    except asyncio.CancelledError:
        if scope.interrupted:
            raise interruption.Interrupted(scope.reason) from None
        raise
    finally:
        unregister()


async def run_async(
    ctx,
    owner,
    wrapper_name: str,
    request: dict,
    *,
    key=None,
    dependencies=(),
    failed: str = "The cut failed",
    check: Optional[Callable[[Cut], None]] = None,
) -> Cut:
    """Cut what 'request' carries by its 'section', with PartCAD's wrapper 'wrapper_name', as a cut of 'owner'.

    'key' names the question for remembering the answer; None (a subject with
    `cache: false`) cuts every time. 'dependencies' are installed into the
    sandbox first. 'failed' is the sentence a failure that says nothing of its
    own is reported with. 'check' raises for an answer that is not one - what
    a caller cannot use is not remembered either.

    Raises ``Interrupted`` when the request this runs for is interrupted, and
    an Exception when the sandbox could not be run, did not finish, or answered
    a failure.
    """
    scope = interruption.current()
    interruption.check()
    remembered = _remembered(owner, wrapper_name, key)
    if remembered is not None:
        return remembered
    if ctx is None:
        raise ValueError("A context is required to cut")

    async with _turn(owner, scope):
        interruption.check()
        # Made while this one waited, by whoever was in front of it.
        remembered = _remembered(owner, wrapper_name, key)
        if remembered is not None:
            return remembered
        runtime = ctx.get_python_runtime(version=sandbox_versions.DEFAULT_PYTHON_VERSION)
        for dependency in dependencies:
            await runtime.ensure_async(dependency)
        interruption.check()
        # argv[1] is required of every wrapper and unused by a cut, which
        # answers over the pipe: it carries the operation name. Repeated
        # payloads travel once each, and bytes as bytes, attached to the frame
        # (see 'shape_envelope.serialize'), serialized when the process starts.
        exitcode, response, errors = await _interruptible(
            scope,
            runtime.run_async(
                [wrapper.get(wrapper_name), wrapper_name.rsplit(".", 1)[0]],
                lambda: shape_envelope.serialize(request),
            ),
        )
        # Read and remembered before the turn is handed on: whoever waited for
        # it with the same question looks for the answer as soon as it has the
        # turn, and finding none would cut it again.
        return _read(exitcode, response, errors, failed, check, owner, wrapper_name, key)


def _read(exitcode, response, errors, failed, check, owner, wrapper_name, key) -> Cut:
    """What a cut wrapper's process answered, as a Cut, remembered under 'key'; raises for a failure."""
    if exitcode != 0 and not errors:
        errors = "%s (%s)" % (failed, describe_exit_code(exitcode))
    if errors:
        raise Exception(errors)
    answer = shape_envelope.deserialize(response)
    if not isinstance(answer, dict) or not answer.get("success", False):
        raise Exception((answer.get("exception") if isinstance(answer, dict) else None) or failed)
    cut = Cut(answer)
    if check is not None:
        check(cut)
    _remember(owner, wrapper_name, key, cut)
    return cut
