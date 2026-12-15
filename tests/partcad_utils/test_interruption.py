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
