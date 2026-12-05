#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The built-in Wavefront OBJ exporter (see '//builtin/export' in partcad.yaml).

A part's CMF is written as OBJ writes appearance: a material per set, in a
material library ('.mtl') beside the file and named after it, which the file
names ('mtllib') and draws each face's triangles in ('usemtl'). A material is
named after its set ('cmf_export.display_name') and states its display - the
diffuse colour 'Kd' and the opacity 'd' - and its finish's look, the roughness
'Pr' and the metalness 'Pm' of the PBR extension. PartCAD's references follow
its 'newmtl' as a comment, '# partcad.cmf {...}' (MATERIAL_COMMENT), which
other readers skip and PartCAD's own reads back as the same references (see
'wrapper_obj.parse_library'). A part with no CMF is written exactly as it was
before, with no library.
"""

import json
import os
import sys

sys.path.append(os.path.dirname(__file__))
import cmf_3mf
import cmf_export
import wrapper_common
from utils_ocp import tessellate

# What this implementation reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again. 2: says that the CMF of what it writes is not in the file.
# 3: writes it, in a material library beside the file.
CACHE_VERSION = 3

# How this implementation meshes what it is handed, so that the files of one
# object written together can share one decoding of it and one mesh (see
# 'wrapper_export.TESSELLATION_NAME'): to an absolute deflection, through
# 'utils_ocp.tessellate()', as the three.js exporter does. Only the mesh is left
# on the shape, and what is written is decided by the geometry and that mesh
# alone.
TESSELLATION = ("absolute", "tolerance", "angularTolerance")

# The comment a material of the library carries PartCAD's references in. Its
# twin is 'wrapper_obj.MATERIAL_COMMENT', spelled out there because a wrapper
# cannot import an export implementation.
MATERIAL_COMMENT = "partcad.cmf"


def _material_name(cmf_set, taken):
    """What a set's material is called in the library: its display name, as a name a '.mtl' can hold, once.

    A '#' would start a comment, so a colour named after its value
    ('#C91A09') is named by the value alone; a name already given to another
    set is numbered.
    """
    name = " ".join(cmf_export.display_name(cmf_set).replace("#", "").split()) or cmf_export.UNSPECIFIED
    found, number = name, 1
    while found in taken:
        number += 1
        found = "%s %d" % (name, number)
    taken.add(found)
    return found


def _library(materials) -> str:
    """The text of the material library of '[(name, set), ...]'."""
    lines = ["# Material library written by PartCAD"]
    for name, cmf_set in materials:
        lines.append("")
        lines.append("newmtl %s" % name)
        references = {key: getattr(cmf_set, key) for key in ("color", "material", "finish") if getattr(cmf_set, key)}
        if references:
            lines.append("# %s %s" % (MATERIAL_COMMENT, json.dumps(references, sort_keys=True, ensure_ascii=False)))
        if cmf_set.rgba is not None:
            red, green, blue, alpha = cmf_set.rgba
            lines.append("Kd %.6f %.6f %.6f" % (red / 255.0, green / 255.0, blue / 255.0))
            if alpha < 1:
                lines.append("d %.6f" % alpha)
        if cmf_set.roughness is not None:
            lines.append("Pr %.6f" % cmf_set.roughness)
        if cmf_set.metallic is not None:
            lines.append("Pm %.6f" % cmf_set.metallic)
    return "\n".join(lines) + "\n"


def _groups(per_triangle):
    """'(plain, [(set, [triangle index, ...]), ...])': the triangles in no set, and those of each set, in order met."""
    plain, groups, index = [], [], {}
    for number, cmf_set in enumerate(per_triangle):
        if cmf_export.is_plain(cmf_set):
            plain.append(number)
            continue
        key = cmf_export.appearance_key(cmf_set)
        if key not in index:
            index[key] = len(groups)
            groups.append((cmf_set, []))
        groups[index[key]][1].append(number)
    return plain, groups


def _write_faces(f, triangles, numbers):
    for number in numbers:
        f.write("f")
        for i in triangles[number]:
            f.write(" %d" % (i + 1))
        f.write("\n")


def process(path, request):
    try:
        obj = request["wrapped"]

        vertices, triangles = tessellate(
            obj,
            request.get("tolerance", 0.1),
            request.get("angularTolerance", 0.1),
        )

        warnings = []
        # Counted the way 'tessellate' writes them: face by face in
        # 'TopExp::MapShapes' order, each face's triangulation in its order.
        per_triangle = cmf_3mf.triangle_sets(obj, request.get("shape_tree"), warnings)
        if per_triangle is not None and len(per_triangle) != len(triangles):
            per_triangle = None
        plain, groups = _groups(per_triangle) if per_triangle is not None else (range(len(triangles)), [])

        files = []
        library = None
        if groups:
            taken = set()
            materials = [(_material_name(cmf_set, taken), cmf_set) for cmf_set, _numbers in groups]
            library = os.path.splitext(path)[0] + ".mtl"
            with open(library, "w", encoding="utf-8") as f:
                f.write(_library(materials))
            files.append(os.path.basename(library))

        with open(path, "w", encoding="utf-8", buffering=256 * 1024) as f:
            f.write("# OBJ file\n")
            if library is not None:
                f.write("mtllib %s\n" % os.path.basename(library))
            for v in vertices:
                f.write(f"v {v[0]:.4f} {v[1]:.4f} {v[2]:.4f}\n")
            # What no set covers first, before any material is in force.
            _write_faces(f, triangles, plain)
            for (name, _cmf_set), (_set, numbers) in zip(materials if library else [], groups):
                f.write("usemtl %s\n" % name)
                _write_faces(f, triangles, numbers)
            f.flush()

        if library is None:
            # A tree that states CMF and gave nothing to write - one this
            # shape is not the decoding of - is said to have been dropped, once
            # (see 'cmf_export.dropped').
            dropped = cmf_export.dropped(request, "OBJ") if per_triangle is None else None
            if dropped:
                warnings.append(dropped)
        return {"success": True, "exception": None, "files": files, "warnings": warnings}
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": wrapper_common.exception_to_str(e)}
