#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Executed within the python sandbox environment (python runtime) to read a three.js JSON file as a part.

Three forms of the format are read, told apart by what the file says it is:

* **The JSON model, format 3** (three.js' 'JSONLoader', and what 'pc export -t
  threejs' writes): 'vertices' and 'faces', each face a type bitmask followed by
  its corners and whatever the bits say it carries (a material, texture
  coordinates, normals, colours), which is skipped. PartCAD writes the vertices
  as '[x, y, z]' lists and each face as a list of its own; three.js writes both
  flat, and a 'scale' that the vertices are divided by. Either is read.
* **A 'BufferGeometry'** ('BufferGeometry.toJSON'): the 'position' attribute,
  and the 'index' where there is one; three in a row where there is not.
* **An 'Object'** (format 4, 'Object3D.toJSON', what the three.js editor saves):
  the object tree, each mesh's geometry - a 'BufferGeometry' from the file's
  'geometries' - placed by the matrices of the objects above it, and an
  instanced mesh once per instance.

A position stored as integers that three.js normalizes ('normalized': a
quantized mesh) is read as three.js reads it, as a fraction of the largest such
integer.

The triangles are then made into bodies by 'mesh_brep' - a solid per piece that
closes, a shell per piece that does not, a planar face per triangle - as an OBJ
or a glTF file's are. As a glTF file's, each mesh where it is placed is split
into pieces first: a piece that closes on its own is a body, so that two meshes
that touch stay two solids, and only the pieces that do not are put together, as
the one body a file may draw as several meshes. The format has no units and no
up axis: a point is read as the millimetres it says, so what PartCAD wrote reads
back where it was.

What is not read - a geometry three.js generates from parameters (a
'BoxGeometry', a 'TorusKnotGeometry') rather than stores, a 'BatchedMesh', whose
instances are placed by a texture, points and lines - is reported as a warning,
once per kind.
"""

import json
import os
import sys

# Pinned before the CAD imports below, which load OCP and with it VTK's
# bundled copy of expat: see the note in ocp_serialize.
import pyexpat  # noqa: F401

sys.path.append(os.path.dirname(__file__))
import mesh_brep
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again -- and with any change to what 'mesh_brep' builds,
# whose output this is.
# 2: a normalized integer position is the fraction three.js reads it as, and
# each placed mesh's closed pieces are bodies of their own.
CACHE_VERSION = 2

# The bits of a format 3 face's type: whether it is a quad, and what follows its corners.
_QUAD = 1
_MATERIAL = 1 << 1
_FACE_UV = 1 << 2
_FACE_VERTEX_UV = 1 << 3
_FACE_NORMAL = 1 << 4
_FACE_VERTEX_NORMAL = 1 << 5
_FACE_COLOR = 1 << 6
_FACE_VERTEX_COLOR = 1 << 7

# The object types whose geometry is drawn as triangles. Not a 'BatchedMesh':
# where each of its instances is, and of which of its geometries, is in its
# 'matricesTexture' and 'instanceInfo', and its geometry where it is not.
_MESHES = ("Mesh", "SkinnedMesh", "InstancedMesh")

# What a normalized integer attribute's values are divided by, by the array
# three.js writes it from ('BufferAttribute.toJSON' names it in 'type'), and the
# least a signed one reads as: three.js' 'denormalize'.
_NORMALIZED = {
    "Uint8Array": (255.0, 0.0),
    "Uint16Array": (65535.0, 0.0),
    "Uint32Array": (4294967295.0, 0.0),
    "Int8Array": (127.0, -1.0),
    "Int16Array": (32767.0, -1.0),
    "Int32Array": (2147483647.0, -1.0),
}

# A column-major 4x4 identity, as three.js writes a matrix.
_IDENTITY = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


class ThreejsError(ValueError):
    """A three.js JSON file this reader cannot make sense of."""


def _uv_layers(document):
    """How many texture coordinate layers a format 3 face carries: 'uvs' is a list of them, or one flat one."""
    uvs = document.get("uvs")
    if not uvs:
        return 0
    return len(uvs) if isinstance(uvs[0], list) else 1


def _format3_triangles(faces, layers):
    """The triangles, as index triples, of format 3 'faces': flat, or a list per face as PartCAD writes them."""
    if faces and isinstance(faces[0], list):
        found = []
        for face in faces:
            found.extend(_format3_triangles(face, layers))
        return found
    found = []
    offset = 0
    while offset < len(faces):
        kind = faces[offset]
        if not isinstance(kind, int) or isinstance(kind, bool):
            raise ThreejsError("face %d: its type is %r, not a number" % (len(found), kind))
        corners = 4 if kind & _QUAD else 3
        offset += 1
        if offset + corners > len(faces):
            raise ThreejsError("the faces end in the middle of one")
        a, b, c, *d = faces[offset : offset + corners]
        found.append((a, b, c))
        if d:
            found.append((a, c, d[0]))
        offset += corners
        offset += 1 if kind & _MATERIAL else 0
        offset += layers if kind & _FACE_UV else 0
        offset += layers * corners if kind & _FACE_VERTEX_UV else 0
        offset += 1 if kind & _FACE_NORMAL else 0
        offset += corners if kind & _FACE_VERTEX_NORMAL else 0
        offset += 1 if kind & _FACE_COLOR else 0
        offset += corners if kind & _FACE_VERTEX_COLOR else 0
    return found


def _format3(document):
    """'(points, triangles)' of a format 3 JSON model."""
    import numpy as np

    vertices = document.get("vertices") or []
    points = np.asarray(vertices, dtype=np.float64).reshape(-1, 3)
    scale = document.get("scale")
    if scale:
        points = points / float(scale)
    triangles = np.asarray(_format3_triangles(document.get("faces") or [], _uv_layers(document)), dtype=np.int64)
    return points, triangles.reshape(-1, 3)


def _buffer_geometry(data):
    """'(points, triangles)' of a 'BufferGeometry''s 'data'."""
    import numpy as np

    attributes = data.get("attributes") or {}
    position = attributes.get("position")
    if not position:
        raise ThreejsError("a BufferGeometry has no 'position' attribute")
    if position.get("isInterleavedBufferAttribute"):
        raise ThreejsError("a BufferGeometry's positions are interleaved with other attributes, which is not read")
    size = int(position.get("itemSize", 3))
    points = np.asarray(position.get("array") or [], dtype=np.float64).reshape(-1, size)
    if position.get("normalized") and position.get("type") in _NORMALIZED:
        largest, least = _NORMALIZED[position["type"]]
        points = np.maximum(points / largest, least)
    if size < 3:
        points = np.hstack([points, np.zeros((len(points), 3 - size))])
    points = points[:, :3]
    index = (data.get("index") or {}).get("array")
    if index is None:
        triangles = np.arange(len(points) - len(points) % 3, dtype=np.int64)
    else:
        triangles = np.asarray(index, dtype=np.int64)
        triangles = triangles[: len(triangles) - len(triangles) % 3]
    triangles = triangles.reshape(-1, 3)
    if len(triangles) and (triangles.min() < 0 or triangles.max() >= len(points)):
        raise ThreejsError("a BufferGeometry's index names a vertex it does not have")
    return points, triangles


def _multiply(a, b):
    """'a' times 'b', both column-major 4x4 matrices as three.js writes them."""
    return [sum(a[row + 4 * k] * b[k + 4 * column] for k in range(4)) for column in range(4) for row in range(4)]


def _moved(points, matrix):
    """'points' moved by the column-major 4x4 'matrix'."""
    import numpy as np

    m = np.asarray(matrix, dtype=np.float64).reshape(4, 4).T
    return points @ m[:3, :3].T + m[:3, 3]


def _objects(document, unread):
    """'[(points, triangles), ...]': every mesh the object tree of a format 4 'document' draws, where it draws it."""
    geometries = {}
    for geometry in document.get("geometries") or []:
        geometries[geometry.get("uuid")] = geometry
    found = []

    def visit(node, parent):
        matrix = _multiply(parent, node.get("matrix") or _IDENTITY)
        kind = node.get("type")
        if kind in _MESHES:
            geometry = geometries.get(node.get("geometry"))
            if geometry is None:
                unread.add("Meshes whose geometry the file does not hold")
            elif geometry.get("type") != "BufferGeometry" or "data" not in geometry:
                unread.add("'%s' geometries, which three.js makes from parameters," % geometry.get("type"))
            else:
                points, triangles = _buffer_geometry(geometry["data"])
                instances = (node.get("instanceMatrix") or {}).get("array") if kind == "InstancedMesh" else None
                if instances is None:
                    found.append((_moved(points, matrix), triangles))
                else:
                    count = int(node.get("count", len(instances) // 16))
                    for i in range(count):
                        placed = _multiply(matrix, instances[16 * i : 16 * i + 16])
                        found.append((_moved(points, placed), triangles))
        elif kind == "BatchedMesh":
            unread.add("Batched meshes")
        elif kind in ("Points", "Line", "LineSegments", "LineLoop"):
            unread.add("Points and lines")
        for child in node.get("children") or []:
            visit(child, matrix)

    root = document.get("object")
    if not isinstance(root, dict):
        raise ThreejsError("an Object file has no 'object'")
    visit(root, _IDENTITY)
    return found


def meshes(document):
    """'(meshes, unread)': each mesh 'document' - a parsed three.js JSON file - draws, as '(points, triangles)'.

    Each where it is drawn, once per placement. 'unread' names what the file
    has that is not read, once each.
    """
    if not isinstance(document, dict):
        raise ThreejsError("the file is not a JSON object")
    unread = set()
    metadata = document.get("metadata") or {}
    kind = metadata.get("type")
    if kind == "BufferGeometry" or ("data" in document and "attributes" in (document.get("data") or {})):
        found = [_buffer_geometry(document["data"])]
    elif kind in ("Object", "Scene") or "object" in document:
        found = _objects(document, unread)
    elif "vertices" in document or "faces" in document:
        found = [_format3(document)]
    else:
        raise ThreejsError("the file is not a three.js geometry, model or object (type %r)" % kind)
    for points, triangles in found:
        if len(triangles) and (triangles.min() < 0 or triangles.max() >= len(points)):
            raise ThreejsError("a face names a vertex the file does not have")
    return found, sorted(unread)


def mesh(document):
    """'(points, triangles, unread)': the triangles 'document' draws, every mesh's in one list ('meshes')."""
    import numpy as np

    found, unread = meshes(document)
    if not found:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64), unread
    points, triangles, count = [], [], 0
    for placed, of in found:
        points.append(placed)
        triangles.append(of + count)
        count += len(placed)
    return np.vstack(points), np.vstack(triangles), unread


def _bodies(found):
    """'(bodies, dropped)': the bodies of the meshes 'found', each closed piece of each mesh a body of its own.

    The pieces that do not close are put together and split again, as a glTF
    file's are ('wrapper_import_gltf.read'): a body drawn as several meshes is
    one again, while two closed ones that touch -- which welded together would
    be one shell, its shared edges each between four triangles -- stay two.
    """
    import numpy as np

    bodies = []
    dropped = 0
    loose_points, loose_triangles, count = [], [], 0
    for points, triangles in found:
        if not len(triangles):
            continue
        welded, pieces, lost = mesh_brep.split(points, triangles)
        dropped += lost
        for piece in pieces:
            if piece.closed:
                bodies.append(mesh_brep.build(welded, piece))
            else:
                used, local = np.unique(piece.oriented, return_inverse=True)
                loose_points.append(welded[used])
                loose_triangles.append(local.reshape(-1, 3) + count)
                count += len(used)
    if loose_points:
        more, lost = mesh_brep.bodies(np.vstack(loose_points), np.vstack(loose_triangles))
        bodies.extend(more)
        dropped += lost
    return bodies, dropped


def read(path):
    """'(shape, warnings)': the three.js JSON file at 'path' as a part, and what of it the part does not hold."""
    with open(path, "r", encoding="utf-8", errors="replace") as file:
        try:
            document = json.load(file)
        except json.JSONDecodeError as e:
            raise ThreejsError("the file is not JSON: %s" % e) from None
    found, unread = meshes(document)
    if not any(len(triangles) for _points, triangles in found):
        raise ThreejsError("%s draws no triangles" % os.path.basename(path))
    bodies, dropped = _bodies(found)
    if not bodies:
        raise ThreejsError("%s has no triangle that bounds anything" % os.path.basename(path))
    warnings = ["%s are not read" % what for what in unread]
    if dropped:
        warnings.append(
            "%d triangle(s) bound nothing - corners at one place or on one line - and are left out" % dropped
        )
    open_pieces = sum(not body.closed for body in bodies)
    if open_pieces:
        warnings.append(
            "%d piece(s) of the mesh are open - an edge with no triangle on its other side - and are read as"
            " surfaces, not solids" % open_pieces
        )
    if len(bodies) == 1:
        return bodies[0].shape, warnings
    from OCP.TopoDS import TopoDS_Builder, TopoDS_Compound

    compound = TopoDS_Compound()
    builder = TopoDS_Builder()
    builder.MakeCompound(compound)
    for body in bodies:
        builder.Add(compound, body.shape)
    return compound, warnings


if __name__ == "__main__":
    # Called for what it sets up as well: 'finished' reads the request it was handed.
    path, _request = wrapper_common.handle_input()
    try:
        shape, warnings = read(path)
    except Exception as e:
        wrapper_common.handle_exception(e)
        model = {"success": False, "exception": str(e), "shape": None}
    else:
        # Validated and moved here, while it is live (see wrapper_common.finished).
        model = {"success": True, "exception": None, "shape": wrapper_common.finished(shape), "warnings": warnings}
    wrapper_common.handle_output(model)
