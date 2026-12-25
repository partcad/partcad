#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Reaching a PartCAD server on another machine: section 10 of ``docs/design/server.md``.

A **remote** is a named server and how to log in to it, in the user's
configuration (:mod:`.config`). A **link** (:mod:`.link`) is a connection to one: it
reads and writes the daemon's framed messages, which is all a ``DaemonClient``
needs, so everything that talks to a daemon talks to a server. On the way it maps
the workspace's directory here to the one there and back (:mod:`.paths`), and
keeps what a server would not take of this machine's configuration at home.

``partcad_client.client.connect`` asks whether the workspace it is for is served
by a remote, and only then imports any of this: most machines have no remote, and
an HTTP client is not a cheap import.

Nothing here falls back to the local daemon. A command that quietly ran here
instead of there answered from other files.
"""

from partcad_client.client import RemoteError

from .config import LOCAL, Remote, load_remotes, selected

__all__ = ["LOCAL", "Remote", "RemoteError", "connect", "load_remotes", "selected"]


def connect(remote: Remote, root: str, state_dir: str):
    """A client of the server ``remote`` names, for the workspace at ``root`` on this machine."""
    from .link import connect as link

    return link(remote, root, state_dir)
