#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

# This script is executed within the python sandbox environment (python runtime)
# to measure what an object is to a stream and to the ground ('flow_shape'): the
# shadow it has along each direction it is asked about, and the polygon it stands
# on. The shape arrives in the request as BREP - an assembly as each of its
# solids, where it is - and only numbers go back.

import os
import sys

# Pinned before the CAD imports below, which load OCP and with it VTK's bundled
# copy of expat: see the note in ocp_serialize.
import pyexpat  # noqa: F401

sys.path.append(os.path.dirname(__file__))
import flow_shape  # noqa: E402
import ocp_serialize  # noqa: F401,E402
import wrapper_common  # noqa: E402

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again.
CACHE_VERSION = 1


def process(request):
    """The silhouette along each of 'directions', in order, and, on a 'ground', the 'support' polygon.

    And which of 'shapes' stand on it ('touching'), by their place in the list.
    """
    import numpy as np

    each_of = [flow_shape.triangles_of(shape) for shape in request["shapes"]]
    triangles = np.concatenate(each_of)
    up = request["up"]
    answer: dict = {"silhouettes": [flow_shape.silhouette(triangles, each, up) for each in request["directions"]]}
    if request.get("ground") is not None:
        ground = float(request["ground"])
        answer["support"] = flow_shape.support(triangles, up, ground)
        answer["touching"] = [index for index, one in enumerate(each_of) if flow_shape.touches(one, up, ground)]
    return answer


if __name__ == "__main__":
    _, request = wrapper_common.handle_input()
    try:
        model = {"success": True, "exception": None, "result": process(request)}
    except Exception as e:
        wrapper_common.handle_exception(e)
        model = {"success": False, "exception": str(e), "result": None}
    wrapper_common.handle_output(model)
