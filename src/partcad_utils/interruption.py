#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Stopping work a request started, from outside the thread doing it.

A daemon request that is cancelled - by its client's ``$/cancelRequest``, or by a
newer request of the same client that asks for the same thing differently (see
``partcad_service_json_rpc.core.lanes``) - used to be told so by a flag that its
handler looked at between steps. A step that is a sandbox cutting a large part
does not look at anything: it runs to its end, and every request behind it waits
for an answer nobody wants.

So a request is served inside a :class:`Scope`, and a step that can be stopped
registers how to stop it with the scope it runs in - PartCAD's cuts register a
cancel of the task awaiting their sandbox, which kills its process tree
(``partcad.section_cuts``). Interrupting the scope runs every such callback,
from whichever thread interrupts it, and the step that was stopped raises
:class:`Interrupted` - which is what the daemon answers the request with.

Here, rather than in either end, because both ends hold it: the daemon creates
and interrupts the scope, and PartCAD - which the daemon reloads in place
(``Session.load_partcad``), modules and all - finds it. A copy in ``partcad``
would be a new context variable after every reload, and nothing would ever be
found in it.
"""

import contextlib
import contextvars
import threading
from typing import Callable, Optional

INTERRUPTED = "Request cancelled"


class Interrupted(BaseException):
    """The request this ran for was interrupted: nobody wants what it was making.

    A BaseException, as ``asyncio.CancelledError`` is: whatever an ``except
    Exception`` between the step and the request would make of it - a part
    drawn without its section, an error logged - is not what happened.
    """

    def __init__(self, reason: Optional[str] = None):
        super().__init__(reason or INTERRUPTED)

    @property
    def reason(self) -> str:
        return str(self.args[0]) if self.args else INTERRUPTED


class Scope:
    """One request's work, and how to stop what of it can be stopped.

    In two stages. Interrupted ('interrupt'), what runs is stopped, and what
    closes what it made - the video of a run drawn as it lands - is given its
    'grace' to do so, for whoever stopped it to keep. Abandoned ('abandon'), that
    closing is stopped too: nobody is left to keep it - a second Ctrl-C
    (``$/cancelRequest`` with ``now``), or a client that has gone (review G2 of
    the D re-check: the daemon closed a video for 31 s for a ``pc`` that had
    left, and the next request waited behind it).
    """

    # '__weakref__': what is said once per request is kept by its scope, and goes with it.
    __slots__ = ("_lock", "_callbacks", "_reason", "_abandoned", "_abandon_callbacks", "__weakref__")

    def __init__(self):
        self._lock = threading.Lock()
        self._callbacks: dict = {}
        self._reason: Optional[str] = None
        self._abandoned = False
        self._abandon_callbacks: dict = {}

    @property
    def interrupted(self) -> bool:
        return self._reason is not None

    @property
    def abandoned(self) -> bool:
        return self._abandoned

    def abandon(self, reason: Optional[str] = None) -> None:
        """Interrupt it, and stop what is closing what it made too: nobody is left to keep that."""
        self.interrupt(reason)
        with self._lock:
            if self._abandoned:
                return
            self._abandoned = True
            callbacks = list(self._abandon_callbacks.values())
            self._abandon_callbacks.clear()
        for callback in callbacks:
            with contextlib.suppress(Exception):
                callback()

    def on_abandon(self, callback: Callable[[], object]) -> Callable[[], None]:
        """Have 'callback' called when this is abandoned - at once, if it has been. Returns its removal.

        As 'register', 'callback' runs on whichever thread abandons it.
        """
        token = object()
        with self._lock:
            now = self._abandoned
            if not now:
                self._abandon_callbacks[token] = callback
        if now:
            with contextlib.suppress(Exception):
                callback()

        def unregister():
            with self._lock:
                self._abandon_callbacks.pop(token, None)

        return unregister

    @property
    def reason(self) -> str:
        return self._reason or INTERRUPTED

    def interrupt(self, reason: Optional[str] = None) -> None:
        """Stop everything registered, now and from now on. Only the first reason is kept."""
        with self._lock:
            if self._reason is None:
                self._reason = reason or INTERRUPTED
            callbacks = list(self._callbacks.values())
            self._callbacks.clear()
        for callback in callbacks:
            with contextlib.suppress(Exception):
                callback()

    def register(self, callback: Callable[[], object]) -> Callable[[], None]:
        """Have 'callback' called when this is interrupted - at once, if it has been. Returns its removal.

        'callback' runs on whichever thread interrupts, so it may only hand the
        stopping over to where the work is (``loop.call_soon_threadsafe``).
        """
        token = object()
        with self._lock:
            now = self._reason is not None
            if not now:
                self._callbacks[token] = callback
        if now:
            with contextlib.suppress(Exception):
                callback()

        def unregister():
            with self._lock:
                self._callbacks.pop(token, None)

        return unregister

    def check(self) -> None:
        """Raise :class:`Interrupted` if this has been interrupted."""
        if self._reason is not None:
            raise Interrupted(self._reason)


_current: contextvars.ContextVar = contextvars.ContextVar("partcad_interruption_scope", default=None)


@contextlib.contextmanager
def serving(scope: Optional[Scope]):
    """Make 'scope' the one work started here registers with, for as long as it runs.

    Context-local, so ``asyncio.run`` and the tasks it starts see it, and so does
    a thread PartCAD's pools run the work on, which is handed the context of
    whoever asked (``partcad.sync_threads``).
    """
    reset = _current.set(scope)
    try:
        yield scope
    finally:
        _current.reset(reset)


def current() -> Optional[Scope]:
    """The scope the work running here belongs to, or None outside any."""
    return _current.get()


def check() -> None:
    """Raise :class:`Interrupted` if the work running here has been interrupted."""
    scope = _current.get()
    if scope is not None:
        scope.check()


async def interruptible(coroutine, grace: Optional[float] = None):
    """Await 'coroutine' as a task the work's scope cancels when it is interrupted; that raises :class:`Interrupted`.

    What a step that cannot look at anything registers: a sandbox run awaited
    this way is cancelled where it waits, and a sandbox run cancelled kills its
    process tree (see 'partcad.runtime'). Outside any scope it is awaited as
    it is.

    'grace' is how many seconds a step is given to finish once the scope is
    interrupted, before it is cancelled: what is closing what the stopped work
    made - the video of a run drawn as it lands, which is told the run is over
    and closes the file of what ran ('partcad_utils.feed.CLOSE_SECONDS'). A
    step that finishes within it is answered as it finished. Abandoned
    ('Scope.abandon'), it is cancelled then and there, grace or none.
    """
    import asyncio

    scope = current()
    if scope is None:
        return await coroutine
    scope.check()
    loop = asyncio.get_running_loop()
    task = loop.create_task(coroutine)

    def cancel():
        if grace:
            loop.call_later(grace, task.cancel)
        else:
            task.cancel()

    unregister = scope.register(lambda: loop.call_soon_threadsafe(cancel))
    unregister_abandon = scope.on_abandon(lambda: loop.call_soon_threadsafe(task.cancel))
    try:
        return await task
    except asyncio.CancelledError:
        if scope.interrupted:
            raise Interrupted(scope.reason) from None
        raise
    finally:
        unregister()
        unregister_abandon()
