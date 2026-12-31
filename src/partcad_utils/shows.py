#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A show that is returned to whoever asked for it, instead of being sent to an editor on this machine.

``partcad.viewer`` delivers a show itself: it connects to the Digital Thread on
``127.0.0.1``. For a client on another machine that is the wrong machine, so this
machine's end of a remote (``partcad_client.remote.shows``) says in the request
that it wants the show, with :data:`RETURN`, and the service sends it back as an
event of that request, :data:`EVENT`, before the answer
(``docs/design/server.md``, section 10.6). The two ends agree on both here.

Here and not in ``partcad``, for the reason ``interruption`` is: the daemon reloads
``partcad`` in place, and a context variable kept there would be another one after it.

**The event** is what ``partcad_ide_client.show`` takes: :data:`TREE`, the object's
tree with its glTF as bytes (so attachments), :data:`OPTIONS`, the rest of what the
show says, and :data:`FOR`, whatever the request gave as :data:`RETURN`, which is how
whoever reads it knows whose it is. Whether the camera stays is not among them:
that is about what *that* editor showed last, which is its own machine's to know.

**A mark** is the other thing a request may say about its shows: :data:`MARK`, a
string of the client's own, which goes with every show the request makes
(``partcad_ide_client.protocol.KEY_MARK``) wherever that show is drawn. A show is
not an answer, so an editor that asked for one object and then for another has no
other way to tell which of the two a show arriving is of: a request it cancelled may
be past the last point it could be stopped at, and its show then lands after what
replaced it. The editor drops a show carrying a mark of its own that it has moved on
from. A request that gives none marks nothing, and its shows are drawn as they come.
"""

import contextlib
import contextvars
from typing import Any, Callable, Iterator, Optional

# The parameter of a request that asks for its shows; its value comes back in the event.
RETURN = "returnShows"
EVENT = "show"
FOR = "for"
TREE = "tree"
OPTIONS = "options"
# The parameter of a request that marks its shows; its value goes with each of them.
MARK = "showMark"

# Takes a show: the context it was built in, its tree and its options. Whether it was taken.
Take = Callable[[Any, Any, dict], bool]

_take: "contextvars.ContextVar[Optional[Take]]" = contextvars.ContextVar("partcad_show_taker", default=None)


@contextlib.contextmanager
def taken_by(take: Take) -> Iterator[None]:
    """Hand every show made while this is entered to ``take``, and connect to no editor for it."""
    token = _take.set(take)
    try:
        yield
    finally:
        _take.reset(token)


_mark: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar("partcad_show_mark", default=None)


@contextlib.contextmanager
def marked(value: Optional[str]) -> Iterator[None]:
    """Mark every show made while this is entered with ``value``; None marks none."""
    token = _mark.set(value)
    try:
        yield
    finally:
        _mark.reset(token)


def mark() -> Optional[str]:
    """What the shows of this request are marked with; None for a request that gave no mark."""
    return _mark.get()


def nobody(ctx: Any, tree: Any, options: dict) -> bool:  # pylint: disable=unused-argument
    """Takes the shows of a client on another machine that did not ask for them."""
    return False


def taker() -> Optional[Take]:
    """Who the shows of this request go to; None for the editor on this machine."""
    return _take.get()


def wanted() -> bool:
    """Whether the client of this request takes its shows itself."""
    take = _take.get()
    return take is not None and take is not nobody


def can_show(method: Any) -> bool:
    """Whether a request of ``method`` can show something: no other is given a parameter it does not know."""
    from .staging import INSTANTIATE_METHOD

    return isinstance(method, str) and (method.startswith("inspect.") or method == INSTANTIATE_METHOD)
