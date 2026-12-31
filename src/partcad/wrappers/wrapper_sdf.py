import os
import re
import sys
from typing import Iterable
import numpy as np

import sdf  # pyright: ignore[reportMissingImports]
from OCP.gp import gp_Pnt
from OCP.Poly import Poly_Triangle, Poly_Triangulation
from OCP.TopoDS import TopoDS_Face
from OCP.BRep import BRep_Builder

sys.path.append(os.path.dirname(__file__))
from occt_compat import TColgp_Array1OfPnt, Poly_Array1OfTriangle
import wrapper_common
import custom_cqgi
import py_stubs.ocp_vscode  # Make 'sys.modules["py_stubs.ocp_vscode"]' available
from ocp_tessellate.ocp_utils import is_vector, vertex  # pyright: ignore[reportMissingImports]

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again.
CACHE_VERSION = 1


def sdf_triangles_to_topods(triangles: np.ndarray):
    """Build a triangulation-backed TopoDS_Face from a flat list of vertices.

    'triangles' is a flat sequence of points, three consecutive points per
    triangle, so its length must be a positive multiple of three. The resulting
    face carries only a Poly_Triangulation; the 2D renderers normalize it (see
    the 'normalize_mesh' path in builtin/render/render_svg.py) before projecting it.
    The triangles are the face's only geometry, so they are what its payload
    carries, where a face with a surface travels without its mesh (see
    'ocp_serialize.shape_to_brep').
    """
    arr = np.asarray(triangles)
    if arr.size == 0:
        return None
    if arr.ndim != 2 or arr.shape[1] != 3 or arr.shape[0] % 3 != 0:
        raise ValueError(
            "SDF tessellation produced %s vertices; expected an Nx3 array with N a multiple of 3" % (arr.shape,)
        )

    pts = TColgp_Array1OfPnt(1, len(arr))
    for i, (x, y, z) in enumerate(arr):
        pts.SetValue(i + 1, gp_Pnt(float(x), float(y), float(z)))

    n_tris = len(arr) // 3
    tris = Poly_Array1OfTriangle(1, n_tris)
    for i in range(n_tris):
        tris.SetValue(i + 1, Poly_Triangle(i * 3 + 1, i * 3 + 2, i * 3 + 3))

    poly = Poly_Triangulation(pts, tris)

    face = TopoDS_Face()
    builder = BRep_Builder()
    builder.MakeFace(face, poly)
    return face


def _sdf_to_shape(obj, step, samples, batch_size, sparse):
    """Tessellate a single SDF3 object into a triangulation-backed TopoDS_Face."""
    points = obj.generate(
        step=step,
        samples=samples,
        batch_size=batch_size,
        sparse=sparse,
        verbose=False,
    )
    tri_points = np.array(points).reshape(-1, 3)
    return sdf_triangles_to_topods(tri_points)


def process(path, request):
    try:
        build_parameters = request.get("build_parameters", {})
        patch = request.get("patch", {})

        with open(path, "r", encoding="utf-8") as fobj:
            script = fobj.read()

        for old, new in patch.items():
            script = re.sub(old, new, script, flags=re.MULTILINE)

        if "import partcad" in script:
            script = "import logging\nlogging.basicConfig(level=60)\n" + script

        sys.modules["ocp_vscode"] = sys.modules["py_stubs.ocp_vscode"]
        if "from ocp_vscode import " in script:
            script = re.sub(
                r"(from ocp_vscode import .*)\n",
                "saved_show_object_early=show_object\n\\1\nimport ocp_vscode\nocp_vscode.saved_show_object=saved_show_object_early\n",
                script,
            )
        if "import ocp_vscode" in script:
            script = script.replace(
                "import ocp_vscode",
                "import ocp_vscode\nocp_vscode.saved_show_object=show_object\n#",
            )

        for param in build_parameters:
            pattern = r"^\s*" + re.escape(param) + r"\s*=.*$"
            script = re.sub(pattern, "", script, flags=re.MULTILINE)

        injected_params = "\n".join(f"{k} = {repr(v)}" for k, v in build_parameters.items())
        script = injected_params + "\n" + script

        script_object = custom_cqgi.parse(script)
        build_result = script_object.build(build_parameters=build_parameters)

        if not build_result.success:
            wrapper_common.handle_exception(build_result.exception, path)

        step = build_parameters.get("step")
        samples = build_parameters.get("samples", 2**16)
        batch_size = build_parameters.get("batch_size", 32)
        sparse = build_parameters.get("sparse", True)

        results = []
        for result in build_result.results:
            shape = result.shape

            if isinstance(shape, sdf.d3.SDF3):
                shape_3d = _sdf_to_shape(shape, step, samples, batch_size, sparse)
                if shape_3d is not None:
                    results.append(shape_3d)

            elif isinstance(shape, Iterable):

                def unpack(objs):
                    for obj in objs:
                        if isinstance(obj, sdf.d3.SDF3):
                            shape_3d = _sdf_to_shape(obj, step, samples, batch_size, sparse)
                            if shape_3d is not None:
                                yield shape_3d
                        elif is_vector(obj):
                            yield vertex(obj.wrapped)
                        else:
                            yield obj

                results.extend(unpack(shape))

            else:
                results.append(shape)

        return {
            "success": build_result.success,
            "exception": build_result.exception,
            "shapes": results,
        }

    except Exception as e:
        wrapper_common.handle_exception(e, path)
        return {
            "success": False,
            "exception": str(e),
        }


if __name__ == "__main__":
    path, request = wrapper_common.handle_input()
    result = process(path, request)
    if result.get("success") and "shapes" in result:
        # The shapes a script makes are one part, compounded, validated and
        # moved here while they are live (see wrapper_common.finished_shapes).
        result["shapes"] = wrapper_common.finished_shapes(result["shapes"])
    wrapper_common.handle_output(result)
