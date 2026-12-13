#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The built-in BREP exporter (see '//builtin/export' in partcad.yaml)."""

import os
import sys

# Pinned before the CAD imports below, which load OCP and with it VTK's
# bundled copy of expat: see the note in ocp_serialize. Without this the
# standard library's pyexpat binds to VTK's older expat and any later
# xml.dom use (build123d 0.11 imports IPython, which does exactly that)
# dies with an undefined-symbol ImportError.
import pyexpat  # noqa: F401

from OCP.BRepTools import BRepTools
from OCP.TopoDS import TopoDS_Shape

sys.path.append(os.path.dirname(__file__))
import cmf_export
import wrapper_common

# What this implementation reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again. 2: says that the CMF of what it writes is not in the file.
# 3: a node's location composes onto its geometry's root location rather
# than replacing it ('ocp_serialize.placed').
CACHE_VERSION = 3


def process(path, request):
    try:
        obj = request.get("wrapped")
        if obj is None:
            raise Exception("No wrapped object provided for BREP export")

        if not isinstance(obj, TopoDS_Shape):
            raise TypeError(f"Object type is incorrect: {type(obj)}")

        if not os.path.isabs(path):
            path = os.path.abspath(path)

        out_dir = os.path.dirname(path)
        os.makedirs(out_dir, exist_ok=True)

        brep_writer = BRepTools()
        brep_writer.Write_s(obj, path)

        # Check that the file was successfully created.
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            raise Exception(f"Failed to create BREP file: {path}")

        # The format has no colour, material or finish to write, and whoever
        # exported a part that states them is told so, once (see
        # 'cmf_export.dropped').
        dropped = cmf_export.dropped(request, "BREP")
        return {"success": True, "exception": None, "files": [], "warnings": [dropped] if dropped else []}
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": wrapper_common.exception_to_str(e)}
