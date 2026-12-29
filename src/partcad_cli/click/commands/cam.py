#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc design cam`, under the name it had before there was a `pc design`: hidden, and silent (see `shims`)."""

from ..shims import silent_alias
from .design.cam import cli as _cam

cli = silent_alias(_cam, "pc design cam")
