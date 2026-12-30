#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Waiting so that a signal ends the wait, whenever it comes.

Python runs a signal's handler between two of its own instructions, and a blocked
system call is interrupted so that it can. A signal that lands after the last
instruction and before the call has begun interrupts nothing: it is noted, and its
handler waits for the call to return -- on a service that is silent for minutes, for
minutes. A Ctrl-C of ``pc`` was lost so about once in a hundred on a busy machine, and
so were SIGTERM and SIGHUP while a request was waited for.

Looking for a signal before each read only makes that instant shorter. What closes it
is that the signal itself writes a byte (``signal.set_wakeup_fd``) to a descriptor that
the wait is for as well: written before the wait begins, it is there when it does. So
nothing on the main thread blocks in a read here. It waits in :func:`wait` until there is
something to read, and then reads what is there.

There is one such descriptor for the process, and an event loop of whoever uses this
client may have its own there: it is put back as the wait ends, and given what was
written meanwhile, so that a signal the loop handles is not lost to it.

The main thread's alone: it is the one a handler runs on. Anywhere else -- `pc mcp` asks
its daemon on a worker thread -- a wait is only a wait.
"""

import contextlib
import io
import os
import select
import signal
import socket
import threading
import time
from typing import Any, Callable, Iterator, Optional

# How often a cancelled read of a Windows pipe is cancelled again, until it is over.
_AGAIN_SECONDS = 0.01

# The longest that is asked of the system at a time, whose bound is an int of
# milliseconds; a wait that is longer asks again.
_AT_MOST_SECONDS = 86400.0

# Where a signal writes, and where that is read from. One pair for the process, made
# when something first waits.
_pair: Optional[tuple] = None
# What was read from there while something waited. The main thread's, as the pair is.
_taken = bytearray()


def _ends() -> tuple:
    global _pair
    if _pair is None:
        reading, writing = socket.socketpair()
        # A handler does not wait, and neither does whoever empties it.
        reading.setblocking(False)
        writing.setblocking(False)
        _pair = (reading, writing)
    return _pair


def _empty(end: socket.socket) -> bytes:
    """Take what was written to ``end``. That it was is what mattered, to whoever waits here."""
    taken = b""
    with contextlib.suppress(BlockingIOError, InterruptedError):
        while piece := end.recv(4096):
            taken += piece
    return taken


@contextlib.contextmanager
def _woken() -> Iterator[Optional[socket.socket]]:
    """What becomes readable as a signal arrives, for as long as this is open; None on another thread."""
    if threading.current_thread() is not threading.main_thread():
        yield None
        return
    reading, writing = _ends()
    before = signal.set_wakeup_fd(writing.fileno(), warn_on_full_buffer=False)
    try:
        yield reading
    finally:
        signal.set_wakeup_fd(before)
        _taken.extend(_empty(reading))
        said = bytes(_taken)
        _taken.clear()
        if said and before != -1 and os.name != "nt":
            # The numbers of the signals, as they would have been written there.
            with contextlib.suppress(OSError):
                os.write(before, said)


def _readable(descriptors: list, seconds: Optional[float]) -> list:
    """Which of ``descriptors`` can be read from without waiting; none where ``seconds`` ran out first."""
    seconds = None if seconds is None else min(max(seconds, 0.0), _AT_MOST_SECONDS)
    if hasattr(select, "poll"):
        # 'select' takes no descriptor past 1023.
        poller = select.poll()
        for descriptor in descriptors:
            poller.register(descriptor, select.POLLIN)
        # Whatever is said of one, an end or an error included, is found by reading it.
        return [found for found, _ in poller.poll(None if seconds is None else seconds * 1000)]
    return select.select(descriptors, [], [], seconds)[0]


def _left(until: Optional[float]) -> Optional[float]:
    return None if until is None else max(until - time.monotonic(), 0.0)


def wait(descriptor: int, seconds: Optional[float] = None) -> bool:
    """Wait until ``descriptor`` can be read from; False where ``seconds`` ran out first.

    A signal ends the wait at any instant. Its handler runs here, and where that raises,
    this does; where it does not -- it took a note, while a message was written -- the
    wait goes on.
    """
    until = None if seconds is None else time.monotonic() + seconds
    with _woken() as woken:
        watched = [descriptor] if woken is None else [descriptor, woken.fileno()]
        while True:
            # A signal from before a signal wrote anywhere has its handler run by the
            # call of '_left', which is Python's.
            ready = _readable(watched, _left(until))
            if descriptor in ready:
                return True
            if woken is not None and woken.fileno() in ready:
                _taken.extend(_empty(woken))
            elif until is not None and time.monotonic() >= until:
                return False


class Bell:
    """What one thread rings and another waits for: a condition whose wait a signal ends."""

    def __init__(self) -> None:
        self._heard, self._rung = socket.socketpair()
        self._heard.setblocking(False)
        self._rung.setblocking(False)
        # That it is not closed while it is rung, whose descriptor something else may
        # have been given by then.
        self._ringing = threading.Lock()

    def ring(self) -> None:
        # Full of rings nobody heard is rung.
        with self._ringing, contextlib.suppress(OSError):
            self._rung.send(b"\0")

    def wait(self, seconds: Optional[float] = None) -> bool:
        """Wait until it was rung since the last time; False where ``seconds`` ran out first."""
        if not wait(self._heard.fileno(), seconds):
            return False
        _empty(self._heard)
        return True

    def before(self, other: socket.socket) -> bool:
        """Wait for a ring or for something in ``other``, on a thread no signal ends the wait of; whether it was a ring."""
        return self._heard.fileno() in _readable([self._heard.fileno(), other.fileno()], None)

    def close(self) -> None:
        with self._ringing:
            self._heard.close()
            self._rung.close()


class Reader(io.RawIOBase):
    """``raw``, read once there is something to read: under the buffer of a client that waits for a service.

    ``seconds`` says how long to wait for it, asked at every read; None for no bound.
    ``keep`` is what else ``raw`` is under: a buffered stream nobody holds closes it.
    """

    def __init__(self, raw: Any, seconds: Callable[[], Optional[float]] = lambda: None, keep: Any = None):
        super().__init__()
        self._raw = raw
        self._keep = keep
        self._seconds = seconds

    def readable(self) -> bool:
        return True

    def fileno(self) -> int:
        return self._raw.fileno()

    def readinto(self, buffer: Any) -> Optional[int]:
        if not wait(self._raw.fileno(), self._seconds()):
            raise TimeoutError("timed out")
        return self._raw.readinto(buffer)

    def close(self) -> None:
        if not self.closed:
            try:
                self._raw.close()
            finally:
                super().close()


class PipeReader(io.RawIOBase):
    """The same for a Windows pipe, which nothing can wait for beside something else.

    There a signal interrupts no read at all, whenever it comes: Ctrl-C is told to the
    process on a thread of its own. So a thread waits for the signal, and has ``cancel``
    end the read (``CancelIoEx``) -- over and over until it is over, since one that has
    not begun is not there to be cancelled. *Unverified* on Windows; the tests drive it
    over a stand-in.
    """

    def __init__(self, raw: Any, cancel: Callable[[], None]):
        super().__init__()
        self._raw = raw
        self._cancel = cancel
        # Which read this is in: what is cancelled is that one, and never the next.
        self._reading: Optional[Bell] = None

    def readable(self) -> bool:
        return True

    def fileno(self) -> int:
        return self._raw.fileno()

    def readinto(self, buffer: Any) -> Optional[int]:
        while True:
            with _woken() as woken:
                if woken is None:
                    return self._raw.readinto(buffer)
                self._reading = over = Bell()
                cancelled = threading.Event()
                waking = threading.Thread(target=self._wake, args=(woken, over, cancelled), daemon=True)
                waking.start()
                try:
                    return self._raw.readinto(buffer)
                except OSError:
                    if not cancelled.is_set():
                        raise
                finally:
                    over.ring()
                    waking.join()
                    over.close()
                    _taken.extend(_empty(woken))

    def _wake(self, woken: socket.socket, over: Bell, cancelled: threading.Event) -> None:
        if over.before(woken):
            return
        cancelled.set()
        while self._reading is over and not self.closed:
            with contextlib.suppress(OSError):
                self._cancel()
            if over.wait(_AGAIN_SECONDS):
                return

    def close(self) -> None:
        if not self.closed:
            try:
                self._raw.close()
            finally:
                super().close()


def run(coroutine: Any) -> Any:
    """``asyncio.run``, whose loop a Ctrl-C wakes at any instant as well.

    asyncio's own does where it handles a signal itself (``add_signal_handler``) and on
    Windows, and Ctrl-C is neither: it is noticed once something happens on the loop.
    """
    import asyncio

    if os.name == "nt" or threading.current_thread() is not threading.main_thread():
        return asyncio.run(coroutine)

    async def awake(woken: socket.socket) -> Any:
        loop = asyncio.get_running_loop()
        loop.add_reader(woken, lambda: _taken.extend(_empty(woken)))
        try:
            return await coroutine
        finally:
            loop.remove_reader(woken)

    with _woken() as woken:
        assert woken is not None
        return asyncio.run(awake(woken))
