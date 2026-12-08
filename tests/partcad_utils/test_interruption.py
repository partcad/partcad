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
