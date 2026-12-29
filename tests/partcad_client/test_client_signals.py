#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How the client takes SIGTERM, SIGHUP and Ctrl-C ('client._Signals'): never in the middle of a message it writes.

'tests/partcad_client' drives a real 'pc' killed by each signal in a process of
its own; this holds the rules of the handlers themselves in process: a signal
while a request waits is raised, as '_Signalled', with its number; one while a
message is written is noted and raised once it is written - the first of two;
Ctrl-C while a message is written is KeyboardInterrupt after it; a signal
somebody else handles or ignores stays theirs; handlers are set only from the
main thread; and what was replaced is put back.
"""

import signal
import sys
import threading

import pytest

from partcad_client import client

POSIX = sys.platform != "win32"


@pytest.fixture
def signals():
    held = client._Signals()
    try:
        yield held
    finally:
        held.restore()


def test_a_signal_while_a_request_waits_is_raised_with_its_number(signals):
    with pytest.raises(client._Signalled) as raised:
        signals._arrived(signal.SIGTERM, None)
    assert raised.value.signum == signal.SIGTERM


def test_a_signal_while_a_message_is_written_is_raised_once_it_is_written_the_first_of_two(signals):
    second = getattr(signal, "SIGHUP", signal.SIGINT)
    with pytest.raises(client._Signalled) as raised:
        with signals.held():
            signals._arrived(signal.SIGTERM, None)
            signals._arrived(second, None)
            assert signals.pending == signal.SIGTERM
    assert raised.value.signum == signal.SIGTERM
    assert signals.pending is None and signals.writing is False
    # Written with nothing arriving: nothing raised.
    with signals.held():
        pass


def test_ctrl_c_while_a_message_is_written_is_keyboard_interrupt_after_it(signals):
    before = signal.getsignal(signal.SIGINT)
    with pytest.raises(KeyboardInterrupt):
        with signals.held():
            if before is signal.default_int_handler:
                assert signal.getsignal(signal.SIGINT) == signals._interrupted
            signals._interrupted(signal.SIGINT, None)
            signals._interrupted(signal.SIGTERM, None)  # the first is the one taken
    assert signal.getsignal(signal.SIGINT) == before


@pytest.mark.skipif(not POSIX, reason="SIGTERM delivered to itself ends a process on Windows, where it is no signal")
def test_a_real_sigterm_while_a_message_is_written_is_taken_after_it(signals):
    import os

    if signal.SIGTERM not in signals.replaced:
        pytest.skip("SIGTERM is handled by something else in this process")
    with pytest.raises(client._Signalled) as raised:
        with signals.held():
            os.kill(os.getpid(), signal.SIGTERM)
    assert raised.value.signum == signal.SIGTERM


@pytest.mark.skipif(not POSIX, reason="SIGHUP is a POSIX signal")
def test_a_signal_somebody_else_handles_stays_theirs_and_what_was_replaced_is_put_back():
    previous = signal.getsignal(signal.SIGHUP)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        held = client._Signals()
        try:
            assert signal.SIGHUP not in held.replaced
            assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
        finally:
            held.restore()
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, previous)


def test_handlers_are_set_only_from_the_main_thread():
    made = []
    thread = threading.Thread(target=lambda: made.append(client._Signals()))
    thread.start()
    thread.join()
    (held,) = made
    assert held.replaced == {}
    # A message written from another thread holds nothing of Ctrl-C's handler.
    before = signal.getsignal(signal.SIGINT)
    errors = []

    def write():
        try:
            with held.held():
                pass
        except BaseException as e:  # pylint: disable=broad-except
            errors.append(e)

    thread = threading.Thread(target=write)
    thread.start()
    thread.join()
    assert errors == [] and signal.getsignal(signal.SIGINT) == before
