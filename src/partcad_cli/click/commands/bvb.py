#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc manuf bvb`, under the name it had before there was a `pc manuf`: hidden, and silent (see `shims`)."""

from ..shims import silent_alias
from .manuf.bvb import cli as _bvb

cli = silent_alias(_bvb, "pc manuf bvb")
