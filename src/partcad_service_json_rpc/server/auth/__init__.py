#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Who is calling: the authenticators a listener names, and what they answer.

Section 8 of ``docs/design/server.md``. Each authenticator either does not
recognise a request (None: the next is asked), admits it as a :class:`Principal`,
or refuses it (:class:`Refused`) -- and a credential that is recognised and wrong
is refused at once, never passed on to a weaker authenticator.

PartCAD keeps no user database and issues no passwords: a principal is what the
kernel, a token file or an identity provider says, and what it may do is
``partcad_service_json_rpc.server.roles``.
"""

import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, FrozenSet, Optional, Protocol, Union


@dataclass(frozen=True)
class Principal:
    """Somebody a request was admitted as.

    ``id`` is what roles name and the audit log records ('token:ci', 'user:alice'),
    ``name`` what a person reads, and ``auth`` the authenticator that said so.
    ``expires`` is when the credential does (seconds since the epoch), and
    ``still_valid`` asks whether it was taken back meanwhile.
    """

    id: str
    name: str
    auth: str
    groups: FrozenSet[str] = frozenset()
    expires: Optional[float] = None
    still_valid: Callable[[], bool] = field(default=lambda: True, repr=False, compare=False)

    def valid(self, now: Optional[float] = None) -> bool:
        """Whether the credential this was admitted with would be admitted now: asked between requests."""
        if self.expires is not None and (time.time() if now is None else now) >= self.expires:
            return False
        return self.still_valid()


class Refused(Exception):
    """A credential was recognised and is wrong. The message is for the server's log, and names no secret.

    What the caller is told is no more than that: why a token is not good is what
    whoever is guessing them would like to know.
    """


class Request(Protocol):
    """What an authenticator reads of a request: its headers, and the connection it came on."""

    @property
    def headers(self) -> Any: ...

    @property
    def transport(self) -> Any: ...


class Authenticator(Protocol):
    name: str

    def authenticate(self, request: Request) -> Union[Optional[Principal], Awaitable[Optional[Principal]]]:
        """The principal of ``request``, None where it carries nothing this recognises, or :class:`Refused`."""


def bearer(request: Request) -> Optional[str]:
    """The credential of an ``Authorization: Bearer`` header, or None.

    The only place one is read from: never the query string, which is written
    down in the log of everything on the way. Two such headers are none, since
    whatever is in front of this server may have read the other one.
    """
    values = request.headers.getall("Authorization", [])
    if len(values) != 1:
        return None
    scheme, _, credential = values[0].partition(" ")
    credential = credential.strip()
    return credential if scheme.lower() == "bearer" and credential and credential.isascii() else None
