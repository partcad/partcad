#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

# This script is executed within the python sandbox environment (python runtime)
# to measure geometry the core did not build, so the core process never has to
# touch a live OCP object to do it. The shape arrives in the request as BREP (see
# ocp_serialize), already placed at whatever location the envelope carried, and
# only numbers go back.
#
# A shape's own size does NOT come through here: it is measured as the shape is
# encoded, in the process that built it, and travels in the envelope's metadata
# (see 'ocp_serialize.encode_shape'). What is left for this wrapper is the one
# question that cannot be answered then - how large a shape is in *another*
# object's frame, which is what 'measure.bbox(frame=...)' asks for a port.

import os
import sys

# Pinned before the CAD imports below, which load OCP and with it VTK's bundled
# copy of expat: see the note in ocp_serialize.
import pyexpat  # noqa: F401

sys.path.append(os.path.dirname(__file__))
import element_refs  # noqa: E402
import ocp_serialize  # noqa: F401,E402
import shape_measure  # noqa: E402
import wrapper_common  # noqa: E402

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again.
# 2: a node's location composes onto its geometry's root location rather
# than replacing it ('ocp_serialize.placed').
CACHE_VERSION = 2

# One implementation of each, in the module the *encoder* also calls, so that a
# size measured here and a size measured as a shape was built cannot disagree.
# Re-exported under the names this module has always used: they are what the
# unit tests exercise, and what 'process()' below dispatches to.
_bbox = shape_measure.bbox
_volumes = shape_measure.volumes
_measurements = shape_measure.measurements
_displacement = shape_measure.displacement


def process(request):
    """Answer one request: 'bbox', 'measurements', 'displacement', 'anchors', 'inward' or 'locate' of the shape it carries."""
    operation = request.get("operation")
    if operation == "bbox":
        return _bbox(request["shape"])
    if operation == "measurements":
        return _measurements(request["shape"])
    if operation == "displacement":
        # Not in the measurements every shape carries: what 'pc compare' and a
        # 'match:' requirement ask of the few shapes they are about, and only
        # when they are asked to compare displacements.
        return _displacement(request["shape"])
    if operation == "anchors":
        # Where the faces and edges comments name are -- by number, or by a
        # CadQuery or build123d selection -- a point on each, which the 3D view
        # pins a thread's callout to (see 'element_refs').
        return element_refs.anchors(request["shape"], request.get("refs") or [])
    if operation == "inward":
        # The inward normal of the part's surface at each port of an analysis:
        # what a condition pushing into the part is drawn along (review D7).
        return element_refs.inward(request["shape"], request.get("points") or [])
    if operation == "locate":
        # Which face or edge a point clicked in the 3D view is on, as a comment
        # names it.
        return element_refs.locate(
            request["shape"], request["point"], request.get("tolerance") or 0.0, style=request.get("style")
        )
    raise ValueError("Unknown measure operation: %r" % (operation,))


if __name__ == "__main__":
    # argv[1] carries the operation name for readability in process listings and
    # logs; the authoritative copy travels in the request.
    _, request = wrapper_common.handle_input()
    try:
        result = process(request)
        model = {"success": True, "exception": None, "result": result}
    except Exception as e:
        wrapper_common.handle_exception(e)
        model = {"success": False, "exception": str(e), "result": None}
    wrapper_common.handle_output(model)
