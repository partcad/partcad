#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which role a principal holds, on the server and on one workspace (section 9.1 of ``docs/design/server.md``).

What each role may *call* is ``partcad_utils.server_policy``, which the daemon
reads too. Here is only who holds one, from the server's configuration.
"""

from typing import Iterable, Mapping, Optional, Tuple

from partcad_utils.server_policy import ADMINISTRATOR, ROLES

from .auth import Principal
from .auth.peer import own_principal
from .auth.token import DEFAULT_NAME

Roles = Mapping[str, Tuple[str, ...]]


def default_roles() -> Roles:
    """Who holds a role when the configuration says nothing of any.

    The user the server runs as, who can do all of it without asking, and the token
    'default', which only that user has seen: the smallest deployment works, and
    whoever else is let in holds nothing until somebody says so. On Windows it is the
    token alone: nobody is told apart by a unix socket there.
    """
    own = own_principal()
    token = "token:%s" % DEFAULT_NAME
    return {ADMINISTRATOR: (token,) if own is None else (own, token)}


def _named(principal: Principal, subjects: Iterable[str]) -> bool:
    return any(
        subject == "*" or subject == principal.id or (subject.startswith("group:") and subject[6:] in principal.groups)
        for subject in subjects
    )


def role_in(principal: Principal, roles: Roles) -> Optional[str]:
    """The highest role ``roles`` gives ``principal``, or None."""
    held = None
    for role in ROLES:
        if _named(principal, roles.get(role, ())):
            held = role
    return held


def role_on(principal: Principal, roles: Roles, access: Optional[Roles]) -> Optional[str]:
    """The role ``principal`` holds on a workspace: the server's, narrowed by the workspace's own ``access``.

    The lesser of the two, so that a workspace can take away and never give. An
    administrator of the server is no exception: one who is to reach a narrowed
    workspace is named there.
    """
    held = role_in(principal, roles)
    if access is None or held is None:
        return held
    here = role_in(principal, access)
    return None if here is None else ROLES[min(ROLES.index(held), ROLES.index(here))]
