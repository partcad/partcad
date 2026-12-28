#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which request the code running here works for, and what is its connection's.

A daemon serves several requests at once - one for each context (``rpc.turns``) -
so nothing of one of them may be the process's. Two things used to be: where
events and log records go, which was one sink bound to whichever connection was
being served; and the current context, which every ``context.create`` of anybody
moved. Both are found here now, through a context variable set for as long as a
request is served.

A context variable and not a thread's local, because a request is not a thread:
it runs coroutines, and it hands work to threads PartCAD keeps for that. All of
them are given the context of whoever asked (``partcad.sync_threads``,
``asyncio.to_thread``), so a line logged by a pool's thread half way through a
build is still a line of the request that asked for the build. What runs for
nobody - the thread that writes to a remote cache, one waiting for a process to
end - has no request, and what it logs goes to the daemon's own log.
"""

import contextlib
import contextvars
from typing import Any, Callable, Optional


class Client:
    """What is one connection's, and not the daemon's: which context it means when it names none, and what confines it.

    A request says which context it is about by the id ``context.create``
    answered with. The editor extension and the FreeCAD addon name none: they
    load a package once (``package.load``) and go on asking about it. That
    package is what *they* loaded, whoever loaded another one since.

    ``policy`` is a client of a server's (``partcad_utils.server_policy.ServerPolicy``):
    the workspace it was admitted to, and what it may set there. Everything it asks
    is held to it, and everything it asks waits for that workspace's one turn. None
    for a client that is this daemon's own user.
    """

    __slots__ = ("turn", "contexts", "ids", "policy", "config", "__weakref__")

    def __init__(self, policy: Any = None):
        self.policy = policy
        # The configuration it brought as its session began ('userConfig'), which
        # holds for whatever it asks after that; None for one that brought none.
        self.config: Any = None
        # Whose turn a request that names no context waits for: the context this
        # connection asked last to have made. Moved as requests are read, in the
        # order they were sent, and each request is given the one it was then.
        self.turn: Optional[str] = None
        # The contexts it had made, by that name. More than the last one only
        # while a request about an earlier one is still to be served.
        self.contexts: dict = {}
        # The id each has among the daemon's, by the same name: what it is made
        # from again, once it was dropped.
        self.ids: dict = {}

    def forget(self, turn: Optional[str]) -> None:
        """Let go of an earlier context, which no request of this connection is about any more."""
        if turn != self.turn:
            self.contexts.pop(turn, None)
            self.ids.pop(turn, None)


class Serving:
    """One request, while it is served."""

    __slots__ = ("named", "request_id", "client", "turn", "_sink")

    def __init__(
        self,
        sink: Optional[Callable[[str, Any], None]] = None,
        client: Optional[Client] = None,
        turn: Optional[str] = None,
        named: bool = False,
        request_id: Any = None,
    ):
        self._sink = sink
        self.client = client
        self.turn = turn
        # Whether it has an id at all: a notification has none, and 'null' is one.
        self.named = named
        self.request_id = request_id

    @property
    def sink(self) -> Optional[Callable[[str, Any], None]]:
        return self._sink

    def close(self) -> None:
        """It is answered: whatever still runs in its context runs for nobody."""
        self._sink = None
        self.named = False


_current: "contextvars.ContextVar[Optional[Serving]]" = contextvars.ContextVar("partcad_request_served", default=None)


def current() -> Optional[Serving]:
    """The request the code running here works for, or None."""
    return _current.get()


@contextlib.contextmanager
def serving(request: Serving):
    """Work for ``request`` in here, and in everything started from here."""
    reset = _current.set(request)
    try:
        yield request
    finally:
        _current.reset(reset)
        request.close()


def notification(event: str, payload: Any) -> dict:
    """The JSON-RPC notification of an event, which says as ``request`` whose it is.

    Beside ``params`` and not in them: an event's parameters are what it always
    carried - a string, for some. A client with one request at a time needs none
    of it; one that asks two contexts over one connection can tell the logs of
    the two apart. An event of no request says nothing.
    """
    message = {"jsonrpc": "2.0", "method": event, "params": payload}
    request = _current.get()
    if request is not None and request.named:
        message["request"] = request.request_id
    return message
