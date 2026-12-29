#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The tools of whoever asks: what a request says of the shop its user makes things in.

A shop is the client's, kept on its own machine ('partcad_utils.shops'), and the
default tool of each type in it is sent with the requests about how something is
made. It is known here for as long as that request runs and no longer: a daemon
that kept one would answer the next client with it.
"""

import contextlib
import contextvars
import typing


class Workshop:
    """What a request says of how things are made: the shop's default tools, and what it has been told since."""

    def __init__(self, tools: typing.Optional[dict]) -> None:
        self.tools = {str(kind): str(name) for kind, name in (tools or {}).items() if name}
        # What was logged of this request already, and what was worked out in it ('partcad.printers').
        self.said: set = set()
        self.chosen: dict = {}
        # The assemblies looked at, as they are printed: one of each, for every check of it to share.
        self.views: dict = {}


_workshop: contextvars.ContextVar = contextvars.ContextVar("partcad_workshop", default=None)


@contextlib.contextmanager
def using_tools(tools: typing.Optional[dict]):
    """Work with these tools, '{type: object}', for what runs in here; None is a caller that said nothing of any.

    For one request, as the Build vs Buy choices are ('build_plan.use_choices').
    A caller that says nothing is one that does not know of shops, and has every
    part as it is declared.
    """
    token = _workshop.set(None if tools is None else Workshop(tools))
    try:
        yield
    finally:
        _workshop.reset(token)


def current() -> typing.Optional[Workshop]:
    """The shop of the request being answered, or None where it said nothing of one."""
    return _workshop.get()


def default_tool(kind: str) -> typing.Optional[str]:
    """The full name of the default tool of a type in the shop of the request being answered, or None."""
    shop = current()
    return None if shop is None else shop.tools.get(kind)
