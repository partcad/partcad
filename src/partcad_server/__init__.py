#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The PartCAD server: a gateway in front of the per-workspace daemons of the machine it runs on.

``partcad-server`` listens, authenticates, decides which workspace a connection
is for and whether its caller may have it, and then carries the connection, byte
for byte, to a *worker*: the ordinary PartCAD daemon of that workspace. It loads
no package and runs no CAD, and **never imports** ``partcad``: a gateway is a
client of the daemons on its own machine, which it finds and starts through
``partcad_client.client`` as every client does. A test holds that.

The design, and what was decided and why, is ``docs/design/server.md``.
"""

__version__ = "0.10.142"
