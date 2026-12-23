#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A request's scope: what of its work can be stopped from outside, and stopping it."""

import asyncio
import threading

import pytest

from partcad_utils import interruption


def test_interrupting_runs_what_was_registered_once_with_the_first_reason():
    scope = interruption.Scope()
    called = []
    scope.register(lambda: called.append("a"))
    removed = scope.register(lambda: called.append("b"))
    removed()
    scope.interrupt("superseded")
    scope.interrupt("again")
    assert called == ["a"]
    assert scope.interrupted and scope.reason == "superseded"
    with pytest.raises(interruption.Interrupted, match="superseded"):
        scope.check()


def test_what_registers_after_the_interrupt_is_stopped_at_once():
    scope = interruption.Scope()
    scope.interrupt()
    called = []
    scope.register(lambda: called.append(True))
    assert called == [True]
    assert scope.reason == interruption.INTERRUPTED


def test_a_callback_that_fails_does_not_stop_the_others():
    scope = interruption.Scope()
    called = []
    scope.register(lambda: 1 / 0)
    scope.register(lambda: called.append(True))
    scope.interrupt()
    assert called == [True]


def test_the_scope_is_seen_by_the_coroutines_a_request_runs_and_not_outside_it():
    scope = interruption.Scope()

    async def look():
        return interruption.current()

    with interruption.serving(scope):
        assert asyncio.run(look()) is scope
        interruption.check()
        scope.interrupt()
        with pytest.raises(interruption.Interrupted):
            interruption.check()
    assert interruption.current() is None
    interruption.check()


def test_it_is_a_base_exception_so_a_handler_of_exceptions_lets_it_through():
    assert not issubclass(interruption.Interrupted, Exception)


def test_a_scope_is_interrupted_from_any_thread():
    scope = interruption.Scope()
    seen = threading.Event()
    scope.register(seen.set)
    thread = threading.Thread(target=scope.interrupt)
    thread.start()
    thread.join(5)
    assert seen.is_set()


def _interrupted_while(coroutine, grace, after=0.1):
    """What 'interruptible(coroutine, grace)' comes to when its scope is interrupted 'after' seconds in."""
    import asyncio
    import time

    scope = interruption.Scope()

    async def run():
        asyncio.get_running_loop().call_later(after, scope.interrupt, "stopped")
        started = time.monotonic()
        try:
            return await interruption.interruptible(coroutine, grace=grace), time.monotonic() - started
        except interruption.Interrupted as e:
            return e, time.monotonic() - started

    with interruption.serving(scope):
        return asyncio.run(run())


def test_a_step_given_grace_that_finishes_within_it_is_answered_as_it_finished():
    """What closes what stopped work made - a video of what ran - is let finish."""
    import asyncio

    async def closing():
        await asyncio.sleep(0.5)
        return "closed"

    answer, took = _interrupted_while(closing(), grace=30)
    assert answer == "closed" and took >= 0.5


def test_a_step_given_grace_that_does_not_finish_is_cancelled_when_it_is_spent():
    import asyncio

    answer, took = _interrupted_while(asyncio.sleep(60), grace=0.4)
    assert isinstance(answer, interruption.Interrupted) and answer.reason == "stopped"
    assert 0.4 <= took < 30


def test_a_step_given_no_grace_is_cancelled_at_once():
    import asyncio

    answer, took = _interrupted_while(asyncio.sleep(60), grace=None)
    assert isinstance(answer, interruption.Interrupted)
    assert took < 10


# ---- abandoned: nobody left to keep what is being closed (review G2 of the D re-check) ----


def test_abandoning_interrupts_and_then_stops_what_is_closing_once():
    scope = interruption.Scope()
    order = []
    scope.register(lambda: order.append(("interrupted", scope.abandoned)))
    scope.on_abandon(lambda: order.append(("abandoned", scope.abandoned)))
    scope.abandon("left")
    scope.abandon("again")
    assert order == [("interrupted", False), ("abandoned", True)]
    assert scope.interrupted and scope.abandoned and scope.reason == "left"


def test_interrupting_abandons_nothing_and_an_abandon_after_it_still_does():
    scope = interruption.Scope()
    abandoned = []
    scope.on_abandon(lambda: abandoned.append(True))
    scope.interrupt("Ctrl-C")
    assert scope.interrupted and not scope.abandoned and abandoned == []
    # The second Ctrl-C: the first one's reason is what the request is answered with.
    scope.abandon("Ctrl-C again")
    assert abandoned == [True] and scope.reason == "Ctrl-C"


def test_what_waits_on_an_abandon_after_it_is_told_at_once_and_a_removed_one_never():
    scope = interruption.Scope()
    removed = []
    unregister = scope.on_abandon(lambda: removed.append(True))
    unregister()
    scope.abandon()
    late = []
    scope.on_abandon(lambda: late.append(True))
    assert removed == [] and late == [True]


def _abandoned_while(coroutine, grace, interrupt_after=0.1, abandon_after=0.5):
    """What 'interruptible(coroutine, grace)' comes to, interrupted and then abandoned: '(answer, seconds)'."""
    import time

    scope = interruption.Scope()

    async def run():
        loop = asyncio.get_running_loop()
        loop.call_later(interrupt_after, scope.interrupt, "stopped")
        loop.call_later(abandon_after, scope.abandon, "left")
        started = time.monotonic()
        try:
            return await interruption.interruptible(coroutine, grace=grace), time.monotonic() - started
        except interruption.Interrupted as e:
            return e, time.monotonic() - started

    with interruption.serving(scope):
        return asyncio.run(run())


def test_a_step_given_grace_is_cancelled_the_moment_its_request_is_abandoned():
    """A second Ctrl-C, or a client gone: the video of what ran is closed for nobody, and stops being."""
    answer, took = _abandoned_while(asyncio.sleep(60), grace=60)
    assert isinstance(answer, interruption.Interrupted) and answer.reason == "stopped"
    assert 0.5 <= took < 10


def test_a_step_abandoned_from_another_thread_is_cancelled_too():
    scope = interruption.Scope()

    async def run():
        threading.Timer(0.2, scope.abandon, args=("left",)).start()
        try:
            await interruption.interruptible(asyncio.sleep(60), grace=60)
        except interruption.Interrupted as e:
            return e

    with interruption.serving(scope):
        answer = asyncio.run(asyncio.wait_for(run(), 30))
    assert isinstance(answer, interruption.Interrupted) and answer.reason == "left"
