#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Make PartCAD's sandbox helpers importable, as they are when PartCAD runs the script.

The part type's script imports `mesh_brep` and `css_color`, which live beside
PartCAD's own wrappers and are on `sys.path` whenever PartCAD runs a part type.
Under pytest nothing put them there, so this does: from the `partcad` that is
installed, or on `PYTHONPATH`.
"""

import importlib.util
import os
import sys

found = importlib.util.find_spec("partcad")
if found is not None:
    sys.path.append(os.path.join(os.path.dirname(found.origin), "wrappers"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
