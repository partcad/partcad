#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""``peer``: the user at the other end of a unix socket, asked of the kernel."""

import os
import socket
from typing import Iterable, Optional

from partcad_utils.workspace import peer_uid

from . import Principal, Request


def user_name(uid: int) -> str:
    """The name of a user of this machine, or its number where it has none."""
    try:
        import pwd

        return pwd.getpwuid(uid).pw_name
    except (ImportError, KeyError):
        return str(uid)


def own_principal() -> Optional[str]:
    """The user this server runs as, as a principal: None on Windows, where no caller is recognised as one."""
    if not hasattr(os, "geteuid"):
        return None
    return "user:%s" % user_name(os.geteuid())


class PeerAuthenticator:
    """Admits the server's own user, and those ``auth.peer.users`` lists; recognises nobody else."""

    name = "peer"

    def __init__(self, users: Iterable[str] = ()):
        self._users = frozenset(users)

    def authenticate(self, request: Request) -> Optional[Principal]:
        connection = request.transport.get_extra_info("socket") if request.transport is not None else None
        if connection is None or connection.family != getattr(socket, "AF_UNIX", None):
            return None
        uid = peer_uid(connection)
        if uid is None:
            return None
        name = user_name(uid)
        if uid != os.geteuid() and name not in self._users:
            # Not refused: the listener may accept a token as well, and they may
            # have one.
            return None
        return Principal(id="user:%s" % name, name=name, auth=self.name)
