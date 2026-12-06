# This script is executed within the python sandbox environment (python runtime)
# to read OBJ files.

import os
import sys

# Pinned before the CAD imports below, which load OCP and with it VTK's
# bundled copy of expat: see the note in ocp_serialize. Without this the
# standard library's pyexpat binds to VTK's older expat and any later
# xml.dom use (build123d 0.11 imports IPython, which does exactly that)
# dies with an undefined-symbol ImportError.
import pyexpat  # noqa: F401

sys.path.append(os.path.dirname(__file__))
import mesh_brep
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again -- and with any change to what 'mesh_brep' builds,
# whose output this is. 3: a solid per closed piece, a shell per open one, a
# face per triangle, rather than a compound of loose faces.
CACHE_VERSION = 3


class ObjError(ValueError):
    """An OBJ file this reader cannot make sense of, said with the line it is on."""


def _vertex_index(token, defined, line_number):
    """The 0-based vertex a face's 'token' ('v', 'v/vt', 'v//vn' or 'v/vt/vn') names.

    A positive index counts from the first vertex of the file, from 1. A
    negative one counts back from the vertex defined last *at this point of the
    file*: -1 is the one just before the face, whatever is defined after it. So
    a negative index is resolved here, as the face is read, and a positive one
    is checked once the whole file has been ('parse').
    """
    text = token.split("/")[0]
    try:
        index = int(text)
    except ValueError:
        raise ObjError("line %d: '%s' is not a vertex index" % (line_number, token)) from None
    if index > 0:
        return index - 1
    if index < 0 and -index <= defined:
        return defined + index
    if index == 0:
        raise ObjError("line %d: a face refers to vertex 0; OBJ vertex indices start at 1" % line_number)
    raise ObjError(
        "line %d: a face refers to vertex %d, and only %d vertices are defined before it"
        % (line_number, index, defined)
    )


def parse(lines):
    """'(vertices, faces)' an OBJ file's 'lines' state: points, and polygons of 0-based indices into them.

    What a face is drawn from is all that is read: texture coordinates,
    normals, groups ('o', 'g'), smoothing groups and materials are not
    geometry, and a vertex keeps its x, y and z whatever follows them (a 'w',
    or the r, g and b of a vertex colour). Anything after a '#' is a comment,
    and a keyword is separated from what follows it by any whitespace.
    """
    vertices = []
    faces = []
    for line_number, line in enumerate(lines, start=1):
        fields = line.split("#", 1)[0].split()
        if not fields:
            continue
        keyword, values = fields[0], fields[1:]
        if keyword == "v":
            if len(values) < 3:
                raise ObjError(
                    "line %d: a vertex needs x, y and z, and this one has %d values" % (line_number, len(values))
                )
            try:
                vertices.append(tuple(float(value) for value in values[:3]))
            except ValueError:
                raise ObjError("line %d: '%s' is not a vertex" % (line_number, line.strip())) from None
        elif keyword == "f":
            if len(values) < 3:
                raise ObjError(
                    "line %d: a face needs at least 3 vertices, and this one has %d" % (line_number, len(values))
                )
            faces.append((line_number, [_vertex_index(value, len(vertices), line_number) for value in values]))

    for line_number, face in faces:
        for index in face:
            if index >= len(vertices):
                raise ObjError(
                    "line %d: a face refers to vertex %d, and the file defines only %d"
                    % (line_number, index + 1, len(vertices))
                )
    return vertices, [face for _, face in faces]


def _projected(points):
    """'points' as 2D points, in the plane they are closest to, turning counter-clockwise; None for no such plane.

    The plane is the one Newell's normal states, which is the best fit for a
    polygon that is not planar and the plane itself for one that is. Its
    dominant axis is dropped, and the other two swapped where that leaves the
    polygon turning clockwise.
    """
    normal = [0.0, 0.0, 0.0]
    for (x0, y0, z0), (x1, y1, z1) in zip(points, points[1:] + points[:1]):
        normal[0] += (y0 - y1) * (z0 + z1)
        normal[1] += (z0 - z1) * (x0 + x1)
        normal[2] += (x0 - x1) * (y0 + y1)
    axis = max(range(3), key=lambda i: abs(normal[i]))
    if normal[axis] == 0.0:
        return None
    # The two other axes in cyclic order - (y, z), (z, x), (x, y) - turn counter-clockwise about a
    # positive normal; ascending order would not for y, where (x, z) turns the other way.
    u, v = ((1, 2), (2, 0), (0, 1))[axis]
    if normal[axis] < 0:
        u, v = v, u
    return [(point[u], point[v]) for point in points]


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _crosses_itself(projected):
    """Whether two edges of the closed polygon through 'projected' that share no corner cross."""
    count = len(projected)
    edges = [(projected[i], projected[(i + 1) % count]) for i in range(count)]
    for i in range(count):
        for j in range(i + 2, count):
            if i == 0 and j == count - 1:
                continue
            (a, b), (c, d) = edges[i], edges[j]
            if _cross(a, b, c) * _cross(a, b, d) < 0 and _cross(c, d, a) * _cross(c, d, b) < 0:
                return True
    return False


def triangles(points):
    """The triangles, as index triples into 'points', that cover the polygon through them; None where none do.

    By ear clipping, in the plane the polygon is closest to ('_projected'): a
    corner is cut off only where it turns the polygon's way and no other corner
    lies in the triangle it cuts, so every triangle is inside the polygon,
    concave ones included. Corners are tried from the second one on, so a
    convex polygon is cut into the fan from its first corner. A polygon that
    crosses itself has no such cover, and is None.
    """
    projected = _projected(points)
    if projected is None or _crosses_itself(projected):
        return None
    remaining = list(range(len(points)))
    result = []
    while len(remaining) > 3:
        count = len(remaining)
        for k in list(range(1, count)) + [0]:
            a, b, c = remaining[k - 1], remaining[k], remaining[(k + 1) % count]
            pa, pb, pc = projected[a], projected[b], projected[c]
            if _cross(pa, pb, pc) <= 0:
                continue
            if any(
                _cross(pa, pb, projected[i]) >= 0
                and _cross(pb, pc, projected[i]) >= 0
                and _cross(pc, pa, projected[i]) >= 0
                for i in remaining
                if i not in (a, b, c)
            ):
                continue
            result.append((a, b, c))
            del remaining[k]
            break
        else:
            return None
    a, b, c = remaining
    if _cross(projected[a], projected[b], projected[c]) <= 0:
        return None
    result.append((a, b, c))
    return result


def _corners(face, vertices):
    """The corners of the polygon 'face', with a corner at the same place as the one before it left out.

    Exporters write a triangle as a quad with a corner repeated; the polygon
    is the triangle. Fewer than three corners left means it bounds nothing.
    """
    kept = []
    for index in face:
        if not kept or vertices[kept[-1]] != vertices[index]:
            kept.append(index)
    while len(kept) > 1 and vertices[kept[0]] == vertices[kept[-1]]:
        kept.pop()
    return kept


def mesh(vertices, faces):
    """'(points, triangles, skipped)': the polygons of an OBJ file as a triangle mesh.

    A triangle is itself. A polygon with more corners is cut into triangles
    that stay inside it ('triangles'), planar or not, convex or not: the fan
    from its first corner where it is convex. One that bounds nothing - fewer
    than three corners at distinct places - or crosses itself, and so has no
    such cover, is left out and counted in 'skipped'.
    """
    import numpy as np

    found = []
    skipped = 0
    for face in faces:
        corners = _corners(face, vertices)
        if len(corners) < 3:
            skipped += 1
            continue
        if len(corners) == 3:
            found.append(corners)
            continue
        cut = triangles([vertices[index] for index in corners])
        if cut is None:
            skipped += 1
            continue
        found.extend([corners[a], corners[b], corners[c]] for a, b, c in cut)
    points = np.asarray(vertices, dtype=np.float64).reshape(-1, 3)
    return points, np.asarray(found, dtype=np.int64).reshape(-1, 3), skipped


def build(vertices, faces):
    """'(bodies, skipped, dropped)': an OBJ mesh as the bodies it is ('mesh_brep.bodies').

    A solid per piece that closes - every edge shared by exactly two
    triangles - and a shell per piece that does not, with a planar face per
    triangle; so a closed OBJ mesh is a solid, as an STL or a glTF one is,
    whatever polygons it was written with. 'skipped' counts the polygons left
    out ('mesh'), and 'dropped' the triangles they were cut into that bound
    nothing (all three corners on one line).
    """
    points, found, skipped = mesh(vertices, faces)
    if not len(found):
        return [], skipped, 0
    bodies, dropped = mesh_brep.bodies(points, found)
    return bodies, skipped, dropped


def shape_of(bodies):
    """The part 'bodies' make: the body itself where there is one, a compound of them otherwise."""
    if len(bodies) == 1:
        return bodies[0].shape
    from OCP.TopoDS import TopoDS_Builder, TopoDS_Compound

    compound = TopoDS_Compound()
    builder = TopoDS_Builder()
    builder.MakeCompound(compound)
    for body in bodies:
        builder.Add(compound, body.shape)
    return compound


def process(path):
    """'(shape, warnings)': the OBJ file at 'path' as a part, and what of it the part does not hold."""
    # The geometry is numbers; a byte UTF-8 cannot decode, in a comment or a
    # group name, is no reason to refuse the file.
    with open(path, "r", encoding="utf-8", errors="replace") as file:
        vertices, faces = parse(file)
    bodies, skipped, dropped = build(vertices, faces)
    if not bodies:
        raise ObjError("%s has no face that bounds anything" % os.path.basename(path))
    warnings = []
    if skipped:
        warnings.append(
            "%d polygon(s) bound nothing or cross themselves, and are left out" % skipped,
        )
    if dropped:
        warnings.append(
            "%d triangle(s) bound nothing - corners on one line - and are left out" % dropped,
        )
    open_pieces = sum(not body.closed for body in bodies)
    if open_pieces:
        warnings.append(
            "%d piece(s) of the mesh are open - an edge with no face on its other side - and are read as"
            " surfaces, not solids" % open_pieces
        )
    return shape_of(bodies), warnings


if __name__ == "__main__":
    # Called for what it sets up as well: 'finished' reads the request it was handed.
    path, _request = wrapper_common.handle_input()
    try:
        shape, warnings = process(path)
    except Exception as e:
        wrapper_common.handle_exception(e)
        model = {"success": False, "exception": str(e), "shape": None}
    else:
        # Validated and moved here, while it is live (see wrapper_common.finished).
        model = {"success": True, "exception": None, "shape": wrapper_common.finished(shape), "warnings": warnings}
    wrapper_common.handle_output(model)
