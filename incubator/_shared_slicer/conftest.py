#
# PartCAD slicer route packages, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Puts the package's own directory first on the path, where PartCAD's sandbox has it.

PartCAD runs a route implementation with its package's directory on the path, so
the script imports 'slicer' beside it; the tests import both the same way.
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
