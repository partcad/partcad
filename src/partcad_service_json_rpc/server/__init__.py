#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The PartCAD server: this daemon, for clients of other machines (``partcad-json-rpc --http``).

It listens, asks who is calling, decides which workspace a connection is for and
whether its caller may have it, and then serves the connection as it serves any
other: the same session, the same turns, the same protocol, in the same process.
What makes a client of it a client of a server is its connection's policy
(``partcad_utils.server_policy.ServerPolicy``): the one workspace it is held to, and
what it may set there.

Nothing here imports ``partcad``, which a daemon loads when it is first needed; nor
``partcad_client``, since there is nothing here to find or start. Tests hold both.

The design, and what was decided and why, is ``docs/design/server.md``.
"""
