#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Deprecated: `pc adhoc ide open`, under the name it had before there was a `pc ide`.

It opened a file then, which is what `pc adhoc ide open` does now; `pc ide open`
opens an object of a package.
"""

from .adhoc.ide.open import cli as _open
from .ide import deprecated_alias

cli = deprecated_alias(_open, "pc open", "pc adhoc ide open")
