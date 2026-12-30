#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""One process at a time: of a program, or of a request where there are several (specification 42 of docs/design/server.md)."""

import contextvars
import threading

from partcad_utils import logging as pc_logging

TIMEOUT = 30


def _process(entered, leave):
    with pc_logging.Process("Test", "this"):
        entered.set()
        assert leave.wait(TIMEOUT)


def _start(context, entered, leave):
    thread = threading.Thread(target=context.run, args=(_process, entered, leave))
    thread.start()
    return thread


def _started_here(serve):
    """Start a process where another one of the same work is open, and one of somebody else's; say which got in."""
    leave = threading.Event()
    first, second = threading.Event(), threading.Event()
    threads = []
    try:
        with serve():
            threads.append(_start(contextvars.copy_context(), first, leave))
            assert first.wait(TIMEOUT)
            threads.append(_start(contextvars.copy_context(), second, leave))
            assert not second.wait(0.2)
        elsewhere = threading.Event()
        with pc_logging.processes_of_its_own():
            threads.append(_start(contextvars.copy_context(), elsewhere, leave))
            # Another request's, which waits for neither.
            assert elsewhere.wait(TIMEOUT)
    finally:
        leave.set()
        for thread in threads:
            thread.join(TIMEOUT)
    assert second.is_set()


def test_a_request_s_processes_wait_for_each_other_and_for_nobody_else_s():
    _started_here(pc_logging.processes_of_its_own)


def test_a_program_that_says_nothing_has_one_process_at_a_time():
    import contextlib

    _started_here(contextlib.nullcontext)
