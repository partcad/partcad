#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a PartCAD server and its clients agree on, besides the protocol the daemon already speaks.

A server (``partcad_service_json_rpc.server``) carries the daemon's framed JSON-RPC to a client on
another machine, byte for byte (section 5.3 of ``docs/design/server.md``). What is
new is around it: the upgrade that opens the tunnel, the headers that go with
it, the code a refused call is answered with, and what counts as this machine's
own address. Both ends read them from here, for the reason the rendezvous is in
``partcad_utils.workspace``: a copy on each side is a copy that can disagree.

It imports nothing but the standard library, because ``partcad_client`` reads it.
"""

import ipaddress
from typing import Optional

# Counts the incompatible changes of the *tunnel*: the upgrade, its headers and
# the server's own methods. The methods of the daemon under it are additive, as
# they always were, and are not counted here.
PROTOCOL = 1
# The versions this release speaks, oldest first.
PROTOCOL_MINIMUM = 1
PROTOCOL_MAXIMUM = PROTOCOL

# On the upgrade request and its response.
PROTOCOL_HEADER = "PartCAD-Protocol"
# On its response alone.
WORKSPACE_ROOT_HEADER = "PartCAD-Workspace-Root"
SERVER_VERSION_HEADER = "PartCAD-Server-Version"

# What the methods the server answers itself are called; no method of the
# daemon's registry is, which a test holds.
SERVER_NAMESPACE = "server."

# "Your role does not include this method": the server's answer to a call it did
# not forward. Not -32004, which is taken: it is 'staging.RETRY_LATER', and a
# client that reads it goes and builds sub-assemblies.
FORBIDDEN = -32005

# An administrator's word to a server, or a user's to their own daemon: end well, and be
# started again by whatever keeps it running (section 5.5 of the design).
RESTART_METHOD = "daemon.restart"
# What every client of a server that does so is told, whoever they are: which machine it
# is ('node'), how many 'seconds' it has left, and that what is asked of it now is to be
# asked of another server ('retry').
RESTARTING_EVENT = "server.restarting"
# "This server is restarting, and did not finish that": the answer to what it had no time
# for, and to whatever arrives. Nothing is wrong with the request.
RESTARTING = -32006
# What its tunnels are closed with: WebSocket's own "service restart".
CLOSE_RESTARTING = 1012

# What a tunnel is closed with once the credential it was opened with has
# expired: the client opens another with a fresh one.
CLOSE_CREDENTIAL_EXPIRED = 4401


def host_name(host: Optional[str]) -> str:
    """The name in a ``Host`` header or an address, without its port and an IPv6 address's brackets.

    ``127.0.0.1:8017``, ``[::1]:8017``, ``localhost`` and ``::1`` are all read. Lower
    case, and without the dot a fully qualified name may end in, since both name
    the same host. Empty for what is not one.
    """
    text = (host or "").strip().lower()
    if text.startswith("["):
        name, closed, rest = text[1:].partition("]")
        if not closed or (rest and not rest.startswith(":")):
            return ""
        return name
    if text.count(":") == 1:
        text = text.partition(":")[0]
    return text[:-1] if text.endswith(".") else text


def is_loopback(host: Optional[str]) -> bool:
    """Whether ``host`` - a name or an address, with or without a port - is this machine's own and nobody else's.

    ``localhost`` and the addresses the standards set aside. A name that merely
    *resolves* to one is not: whoever controls the name decides that, which is
    all DNS rebinding is.
    """
    name = host_name(host)
    if name == "localhost":
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    return (mapped or address).is_loopback
