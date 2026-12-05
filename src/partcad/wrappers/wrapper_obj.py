# This script is executed within the python sandbox environment (python runtime)
# to read OBJ files.
"""A Wavefront OBJ file as the bodies it draws: a solid per closed piece, a shell per open one.

OBJ is a polygon mesh, and a part is a body, so the polygons are made into
bodies the way 'mesh_brep' makes a glTF's or an STL's triangles into them, with
what a polygon mesh adds to a triangle one:

1. **Read** ('parse'): the vertices and the faces, each face with the material
   it is drawn in ('usemtl') and the material libraries the file names
   ('mtllib'). A line ending in a backslash goes on on the next one.
2. **Welded.** Vertices at the very same place are made one.
3. **Faced** ('elements'). Each polygon is one face of the B-rep wherever it
   can be:

   - a triangle, and a polygon whose corners lie on one plane, is a planar face
     bounded by the polygon -- concave or not. "On one plane" is within OCCT's
     confusion tolerance, or within a millionth of the polygon's size, which is
     what printing coordinates to six or so significant digits does to a planar
     polygon; the face then states that much tolerance;
   - a quad that is not planar - what 3ds Max, Blender and every subdivision
     modeller write - is one face on the bilinear surface its four corners span
     (a degree 1 x 1 B-spline): ruled, with its four edges straight, and passing
     through all four corners exactly;
   - any other polygon that is not planar has no one surface through it that
     its neighbours would share edges with, and becomes triangles that cover it
     and stay inside it ('triangles') -- as does a quad that folds over itself,
     a dart, whose bilinear surface would too.

   A polygon that crosses itself, and one with no area, is left out and counted.
4. **Split and oriented** ('pieces', 'orient'): faces that share an edge are one
   piece, and a piece whose every edge is shared by exactly two faces is closed:
   its faces are turned to agree, and outward.
5. **Built** ('build'): one vertex per point and one straight edge per pair of
   points, shared by the faces on both sides of it, so a closed piece is a
   solid and an open one a shell. A file of triangles only goes through
   'mesh_brep' itself, in C++, which is what keeps a large scan as fast to read
   as an STL; anything else is built here, face by face.

Groups and objects ('g', 'o') are not carried: a part is one shape, and which
body is which is what its pieces say. Texture coordinates, normals and
smoothing groups are not geometry.

**Colours** ('materials'). A face is in the colour of its material, as the
material library ('.mtl') beside the file states it - its diffuse colour 'Kd',
its opacity 'd' (or 'Tr'), and its PBR roughness 'Pr' and metallic 'Pm' where it
states them - written into the part's CMF section in OBJ's own terms
(convention 'obj': the material's name) for the core to convert, which a
colour, a material or a finish declaration may claim. A library PartCAD wrote
also says PartCAD's own references (MATERIAL_COMMENT), which are read as they
are. What else a material states that changes how it looks - its images, an
emission, the PBR extension's sheen, clearcoat and anisotropy - is not carried,
and is said not to be ('unread_warning').
"""

import json
import math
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
# which a file of triangles is made by. 3: a body per piece, a solid where it
# closes, with the edges between faces shared, rather than loose faces; a quad
# that is not planar one face on its bilinear surface rather than two
# triangles; a line ending in '\' joined to the next; the materials' colours.
# 4: a body with a face in a material that draws nothing is in no colour,
# rather than its commonest ('cmf_capture.note_bodies'); what a material states
# and is not read is said ('unread_warning'); PartCAD's references in a library
# PartCAD wrote are read back (MATERIAL_COMMENT).
CACHE_VERSION = 4

CONVENTION = "obj"

# How far a corner may be from the plane of its polygon, in the file's units,
# for the polygon to be planar as it is: OCCT's confusion tolerance
# (Precision::Confusion), which every vertex and edge here is made with.
PLANAR_TOLERANCE = 1e-7

# How far, as a share of the polygon's size, a corner may be from that plane
# for the polygon still to be meant as planar: a planar polygon whose
# coordinates were printed to six significant digits is off its plane by
# about this much. The face then states the distance as its tolerance.
NEAR_PLANAR = 1e-6

# The surfaces a face is made on.
TRIANGLE = "triangle"
PLANE = "plane"
BILINEAR = "bilinear"


class ObjError(ValueError):
    """An OBJ file this reader cannot make sense of, said with the line it is on."""


class Obj:
    """What an OBJ file states: its vertices, its faces, the material of each face, and its material libraries.

    'faces' are lists of 0-based indices into 'vertices'; 'materials[i]' is the
    name of the material face 'i' is drawn in, None for none; 'libraries' the
    material files the file names, as it names them.
    """

    __slots__ = ("vertices", "faces", "materials", "libraries")

    def __init__(self, vertices, faces, materials, libraries):
        self.vertices = vertices
        self.faces = faces
        self.materials = materials
        self.libraries = libraries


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


def logical_lines(lines):
    """'(line number, text)' of each statement of an OBJ file: its comment removed, continued lines joined.

    Anything after a '#' is a comment. A line that ends in a backslash, once
    its comment is gone, goes on on the next line, as the OBJ specification
    has it (a comment's own backslash continues nothing); the statement is
    numbered by the line it starts on.
    """
    pending = None
    start = 0
    for number, line in enumerate(lines, start=1):
        text = line.split("#", 1)[0].rstrip()
        if pending is None:
            start, pending = number, ""
        if text.endswith("\\"):
            pending += text[:-1] + " "
            continue
        yield start, pending + text
        pending = None
    if pending:
        yield start, pending


def _rest(text):
    """What follows a statement's keyword, as one name: a material or a file may have a space in it."""
    parts = text.split(None, 1)
    return parts[1].strip() if len(parts) > 1 else ""


def parse(lines):
    """The 'Obj' an OBJ file's 'lines' state.

    What a face is drawn from is read, and what it is drawn in ('usemtl',
    'mtllib'): texture coordinates, normals, groups ('o', 'g') and smoothing
    groups are not geometry, and a vertex keeps its x, y and z whatever follows
    them (a 'w', or the r, g and b of a vertex colour). A keyword is separated
    from what follows it by any whitespace.
    """
    vertices = []
    faces = []
    materials = []
    libraries = []
    material = None
    for line_number, text in logical_lines(lines):
        fields = text.split()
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
                raise ObjError("line %d: '%s' is not a vertex" % (line_number, text.strip())) from None
        elif keyword in ("f", "fo"):  # 'fo' is what the first OBJ files called a face
            if len(values) < 3:
                raise ObjError(
                    "line %d: a face needs at least 3 vertices, and this one has %d" % (line_number, len(values))
                )
            faces.append((line_number, [_vertex_index(value, len(vertices), line_number) for value in values]))
            materials.append(material)
        elif keyword == "usemtl":
            material = _rest(text) or None
        elif keyword == "mtllib":
            name = _rest(text)
            if name and name not in libraries:
                libraries.append(name)

    for line_number, face in faces:
        for index in face:
            if index >= len(vertices):
                raise ObjError(
                    "line %d: a face refers to vertex %d, and the file defines only %d"
                    % (line_number, index + 1, len(vertices))
                )
    return Obj(vertices, [face for _, face in faces], materials, libraries)


# --- Polygons, in plain Python --------------------------------------------


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross3(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _length(a):
    return math.sqrt(_dot(a, a))


def newell(points):
    """Newell's normal of the polygon through 'points': twice its area long, where it is planar."""
    normal = [0.0, 0.0, 0.0]
    for (x0, y0, z0), (x1, y1, z1) in zip(points, points[1:] + points[:1]):
        normal[0] += (y0 - y1) * (z0 + z1)
        normal[1] += (z0 - z1) * (x0 + x1)
        normal[2] += (x0 - x1) * (y0 + y1)
    return tuple(normal)


def _projected(points):
    """'points' as 2D points, in the plane they are closest to, turning counter-clockwise; None for no such plane.

    The plane is the one Newell's normal states, which is the best fit for a
    polygon that is not planar and the plane itself for one that is. Its
    dominant axis is dropped, and the other two swapped where that leaves the
    polygon turning clockwise.
    """
    normal = newell(points)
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


def _off_plane(points, normal):
    """How far the farthest of 'points' is from the plane through their centroid square to 'normal'."""
    unit = _length(normal)
    centre = tuple(sum(point[k] for point in points) / len(points) for k in range(3))
    return max(abs(_dot(_sub(point, centre), normal)) / unit for point in points)


def _size(points):
    return _length(tuple(max(point[k] for point in points) - min(point[k] for point in points) for k in range(3)))


def _folds(points, normal):
    """Whether the bilinear surface through the quad 'points' turns over itself, seen along 'normal'.

    Its Jacobian, seen along a fixed direction, is linear in each parameter, so
    it keeps its sign over the whole surface if it has it at the four corners.
    """
    for i in range(4):
        corner = points[i]
        turn = _cross3(_sub(points[(i + 1) % 4], corner), _sub(points[i - 1], corner))
        if _dot(turn, normal) <= 0:
            return True
    return False


# --- Faces -----------------------------------------------------------------


class Element:
    """One face to make: its corners (indices into the welded points), the face of the file it is of, its surface.

    'surface' is TRIANGLE, PLANE or BILINEAR; 'tolerance' what the face, its
    edges and its vertices are made with.
    """

    __slots__ = ("corners", "source", "surface", "tolerance")

    def __init__(self, corners, source, surface, tolerance=PLANAR_TOLERANCE):
        self.corners = corners
        self.source = source
        self.surface = surface
        self.tolerance = tolerance


def weld(vertices):
    """'(points, number of each vertex)': every vertex at one place made one point."""
    index = {}
    points = []
    numbers = []
    for vertex in vertices:
        number = index.get(vertex)
        if number is None:
            number = index[vertex] = len(points)
            points.append(vertex)
        numbers.append(number)
    return points, numbers


def _corners(face, numbers):
    """The welded corners of 'face', a corner the same as the one before it dropped."""
    corners = []
    for index in face:
        number = numbers[index]
        if not corners or corners[-1] != number:
            corners.append(number)
    while len(corners) > 1 and corners[0] == corners[-1]:
        corners.pop()
    return corners


def elements(points, corners, source):
    """The faces to make of the polygon through 'corners' ('Element's), or None if none can be made of it.

    See the module docstring, step 3.
    """
    count = len(corners)
    if count < 3 or len(set(corners)) != count:
        return None  # no area, or a corner visited twice
    polygon = [points[index] for index in corners]
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        if _length(_sub(b, a)) <= PLANAR_TOLERANCE:
            return None  # an edge OCCT cannot tell from a point
    normal = newell(polygon)
    if _length(normal) / 2 <= mesh_brep.DEGENERATE_AREA:
        return None
    if count == 3:
        return [Element(list(corners), source, TRIANGLE)]
    off = _off_plane(polygon, normal)
    if off <= PLANAR_TOLERANCE or off <= NEAR_PLANAR * _size(polygon):
        if _crosses_itself(_projected(polygon)):
            return None
        return [Element(list(corners), source, PLANE, max(PLANAR_TOLERANCE, 2 * off))]
    if count == 4 and not _folds(polygon, normal):
        return [Element(list(corners), source, BILINEAR)]
    cut = triangles(polygon)
    if cut is None:
        return None
    return [Element([corners[i] for i in triangle], source, TRIANGLE) for triangle in cut]


def _edges_of(corners):
    return zip(corners, corners[1:] + corners[:1])


def pieces(made):
    """'(pieces, edges)': the faces 'made' split into pieces that share an edge, and each edge's uses.

    A piece is a list of indices into 'made', in order. 'edges' maps each
    edge, as its two points lowest first, to its uses: '(face, whether the face
    runs it lowest first)'.
    """
    edges = {}
    for number, element in enumerate(made):
        for a, b in _edges_of(element.corners):
            edges.setdefault((a, b) if a < b else (b, a), []).append((number, a < b))
    parent = list(range(len(made)))

    def find(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for uses in edges.values():
        first = find(uses[0][0])
        for other, _forward in uses[1:]:
            other = find(other)
            if other != first:
                parent[other] = first
    found = {}
    for number in range(len(made)):
        found.setdefault(find(number), []).append(number)
    return list(found.values()), edges


def _signed_volume(points, made, piece):
    total = 0.0
    for number in piece:
        corners = made[number].corners
        a = points[corners[0]]
        for b, c in zip(corners[1:-1], corners[2:]):
            total += _dot(a, _cross3(points[b], points[c]))
    return total / 6.0


def orient(points, made, piece, edges):
    """Whether 'piece' is closed, having turned its faces ('made', in place) to agree, and outward if it closes.

    As 'mesh_brep.orient' does a piece of triangles: a piece is closed when
    every edge of it is shared by exactly two faces; faces that cannot all be
    made to agree - a Moebius strip - are left as they are, and are not closed.
    """
    closed = True
    consistent = True
    flipped = {}
    for start in piece:
        if start in flipped:
            continue
        flipped[start] = False
        stack = [start]
        while stack:
            current = stack.pop()
            for a, b in _edges_of(made[current].corners):
                uses = edges[(a, b) if a < b else (b, a)]
                if len(uses) != 2:
                    closed = False
                    continue
                (first, first_forward), (second, second_forward) = uses
                if first == current:
                    mine, other, theirs = first_forward, second, second_forward
                else:
                    mine, other, theirs = second_forward, first, first_forward
                # The two agree when they run the shared edge opposite ways.
                runs = mine ^ flipped[current]
                if other not in flipped:
                    flipped[other] = theirs == runs
                    stack.append(other)
                elif (theirs ^ flipped[other]) == runs:
                    consistent = False
    for number in piece:
        if flipped[number]:
            made[number].corners.reverse()
    if not consistent:
        return False
    if closed and _signed_volume(points, made, piece) < 0:
        for number in piece:
            made[number].corners.reverse()
    return closed


class _Builder:
    """The OCCT vertices, edges and faces of one piece, each vertex and edge made once and shared."""

    def __init__(self, points):
        from OCP.BRep import BRep_Builder

        self.points = points
        self.builder = BRep_Builder()
        self.vertices = {}
        self.edges = {}

    def vertex(self, number):
        found = self.vertices.get(number)
        if found is None:
            from OCP.gp import gp_Pnt
            from OCP.TopoDS import TopoDS_Vertex

            found = TopoDS_Vertex()
            self.builder.MakeVertex(found, gp_Pnt(*self.points[number]), PLANAR_TOLERANCE)
            self.vertices[number] = found
        return found

    def edge(self, low, high):
        """The straight edge from point 'low' to point 'high', its parameters, from 'low' (as 'first') to 'high'."""
        key = (low, high)
        found = self.edges.get(key)
        if found is None:
            from OCP.BRep import BRep_Tool
            from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge

            maker = BRepBuilderAPI_MakeEdge(self.vertex(low), self.vertex(high))
            if not maker.IsDone():
                raise RuntimeError("OCCT made no edge from %s to %s" % (self.points[low], self.points[high]))
            edge = maker.Edge()
            first, last = BRep_Tool.Range_s(edge)
            found = self.edges[key] = (edge, first, last)
        return found

    def face(self, element):
        """The face of 'element', bounded by its corners in their order, its edges given their curves on it."""
        from OCP.Geom import Geom_BSplineSurface, Geom_Plane
        from OCP.Geom2d import Geom2d_BSplineCurve
        from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Pnt2d
        from OCP.TColgp import TColgp_Array1OfPnt2d, TColgp_Array2OfPnt
        from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal
        from OCP.TopAbs import TopAbs_FORWARD, TopAbs_REVERSED
        from OCP.TopoDS import TopoDS_Face, TopoDS_Wire

        corners = element.corners
        polygon = [self.points[index] for index in corners]
        if element.surface == BILINEAR:
            poles = TColgp_Array2OfPnt(1, 2, 1, 2)
            # u runs from the first corner to the second, v from the first to the
            # fourth: the corners in order go round the unit square anticlockwise.
            for (row, column), point in zip(((1, 1), (2, 1), (2, 2), (1, 2)), polygon):
                poles.SetValue(row, column, gp_Pnt(*point))
            knots = TColStd_Array1OfReal(1, 2)
            knots.SetValue(1, 0.0)
            knots.SetValue(2, 1.0)
            multiplicities = TColStd_Array1OfInteger(1, 2)
            multiplicities.SetValue(1, 2)
            multiplicities.SetValue(2, 2)
            surface = Geom_BSplineSurface(poles, knots, knots, multiplicities, multiplicities, 1, 1)
            uv = dict(zip(corners, ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))))
        else:
            normal = newell(polygon)
            # Through the centroid, which no corner of a polygon that is planar
            # only within its tolerance is further from than that tolerance says.
            origin = tuple(sum(point[k] for point in polygon) / len(polygon) for k in range(3))
            along = _sub(polygon[1], polygon[0])
            unit = _length(normal)
            normal = tuple(value / unit for value in normal)
            along = _sub(along, tuple(value * _dot(along, normal) for value in normal))
            length = _length(along)
            x_axis = tuple(value / length for value in along)
            y_axis = _cross3(normal, x_axis)
            surface = Geom_Plane(gp_Ax3(gp_Pnt(*origin), gp_Dir(*normal), gp_Dir(*x_axis)))
            uv = {
                index: (_dot(_sub(point, origin), x_axis), _dot(_sub(point, origin), y_axis))
                for index, point in zip(corners, polygon)
            }

        tolerance = element.tolerance
        face = TopoDS_Face()
        self.builder.MakeFace(face, surface, tolerance)
        wire = TopoDS_Wire()
        self.builder.MakeWire(wire)
        for a, b in _edges_of(corners):
            low, high = (a, b) if a < b else (b, a)
            edge, first, last = self.edge(low, high)
            # The edge's curve on this face, as it runs: the straight line between
            # its ends' parameters on the surface, at the edge's own parameters, so
            # that a point of it is the point of the edge at the same parameter.
            ends = TColgp_Array1OfPnt2d(1, 2)
            ends.SetValue(1, gp_Pnt2d(*uv[low]))
            ends.SetValue(2, gp_Pnt2d(*uv[high]))
            parameters = TColStd_Array1OfReal(1, 2)
            parameters.SetValue(1, first)
            parameters.SetValue(2, last)
            multiplicities = TColStd_Array1OfInteger(1, 2)
            multiplicities.SetValue(1, 2)
            multiplicities.SetValue(2, 2)
            self.builder.UpdateEdge(edge, Geom2d_BSplineCurve(ends, parameters, multiplicities, 1), face, tolerance)
            if tolerance > PLANAR_TOLERANCE:
                self.builder.UpdateVertex(self.vertex(low), tolerance)
                self.builder.UpdateVertex(self.vertex(high), tolerance)
            self.builder.Add(wire, edge.Oriented(TopAbs_FORWARD if a == low else TopAbs_REVERSED))
        wire.Closed(True)
        self.builder.Add(face, wire)
        return face

    def finish(self):
        for edge, _first, _last in self.edges.values():
            self.builder.SameRange(edge, True)
            self.builder.SameParameter(edge, True)


def _body(faces, made, piece, closed):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Shell, TopoDS_Solid

    builder = BRep_Builder()
    shell = TopoDS_Shell()
    builder.MakeShell(shell)
    for face in faces:
        builder.Add(shell, face)
    if not closed:
        return mesh_brep.Body(shell, faces, piece, False)
    shell.Closed(True)
    solid = TopoDS_Solid()
    builder.MakeSolid(solid)
    builder.Add(solid, shell)
    return mesh_brep.Body(solid, faces, piece, True)


class Built:
    """What 'build' made of a mesh.

    'bodies' are 'mesh_brep.Body's, whose 'triangles' here index 'made', the
    faces of the B-rep in the order they were made; 'made[i].source' is the
    face of the file face 'i' is of. 'skipped' counts the faces of the file
    that nothing could be made of.
    """

    __slots__ = ("bodies", "made", "skipped")

    def __init__(self, bodies, made, skipped):
        self.bodies = bodies
        self.made = made
        self.skipped = skipped

    @property
    def shape(self):
        """The bodies as one shape: the body itself if there is one, a compound of them if there are more."""
        if not self.bodies:
            return None
        if len(self.bodies) == 1:
            return self.bodies[0].shape
        from OCP.BRep import BRep_Builder
        from OCP.TopoDS import TopoDS_Compound

        compound = TopoDS_Compound()
        builder = BRep_Builder()
        builder.MakeCompound(compound)
        for body in self.bodies:
            builder.Add(compound, body.shape)
        return compound

    @property
    def open(self):
        return sum(1 for body in self.bodies if not body.closed)


def build(vertices, faces):
    """The 'Built' bodies of the OBJ mesh 'vertices'/'faces' (see the module docstring, steps 2 to 5)."""
    points, numbers = weld(vertices)
    made = []
    skipped = 0
    for source, face in enumerate(faces):
        found = elements(points, _corners(face, numbers), source)
        if found is None:
            skipped += 1
        else:
            made.extend(found)

    if made and all(element.surface == TRIANGLE for element in made):
        # Triangles only, as a scan or anything exported for drawing is: what
        # 'mesh_brep' makes of a glTF's or an STL's, and as fast.
        import numpy as np

        bodies, _dropped = mesh_brep.bodies(
            np.array(points, dtype=np.float64), np.array([element.corners for element in made], dtype=np.int64)
        )
        return Built(bodies, made, skipped)

    split, edges = pieces(made)
    bodies = []
    for piece in split:
        closed = orient(points, made, piece, edges)
        builder = _Builder(points)
        built = [builder.face(made[number]) for number in piece]
        builder.finish()
        bodies.append(_body(built, made, piece, closed))
    return Built(bodies, made, skipped)


# --- Materials -------------------------------------------------------------


class Material:
    """What a material library says of one material: its colour, its opacity, its roughness and metallic."""

    __slots__ = ("name", "diffuse", "opacity", "roughness", "metallic", "references", "unread")

    def __init__(self, name):
        self.name = name
        self.diffuse = None
        self.opacity = None
        self.roughness = None
        self.metallic = None
        # PartCAD's references, where PartCAD wrote the library (see
        # MATERIAL_COMMENT): '{"color": ..., "material": ..., "finish": ...}'.
        self.references = None
        # What it states that changes how it looks and is not read, by what it
        # is ('images', 'emission', ...), each with the statements that say it
        # - see UNREAD and 'unread_warning'.
        self.unread = {}


# What a material library may state that changes how a surface looks and that
# PartCAD does not carry, by what it is: the statements are read only to say
# that they were not (see 'unread_warning'). An image is any map; the PBR
# extension's sheen, clearcoat and anisotropy, and an emission, only where they
# are something other than none. A specular colour and exponent ('Ks', 'Ns'),
# an ambient colour ('Ka'), a refractive index ('Ni'), a transmission filter
# ('Tf') and an illumination model ('illum') are the Phong model PBR replaces,
# which nearly every writer states whatever the material, and are not said.
IMAGES = ("map_", "bump", "disp", "decal", "refl", "norm")

# The comment PartCAD's OBJ exporter writes after a material's 'newmtl', with its
# references ('# partcad.cmf {"color": "//pkg:signal-red", ...}'): read back as
# PartCAD's own terms, as a glTF's 'extras' are. A comment, so that every other
# reader skips it. The twin of 'export_obj.MATERIAL_COMMENT'.
MATERIAL_COMMENT = "partcad.cmf"
UNREAD = {
    "Ke": "emission",
    "Ps": "sheen",
    "Pc": "clearcoat",
    "Pcr": "clearcoat",
    "aniso": "anisotropy",
    "anisor": "anisotropy",
}


def _numbers(values, count):
    try:
        found = [float(value) for value in values[:count]]
    except ValueError:
        return None
    return found if len(found) == count else None


def parse_library(lines):
    """The materials ('Material', by name) a material library's ('.mtl') 'lines' state.

    What a part's faces are drawn in is read and nothing else: the diffuse
    colour ('Kd', red, green and blue from 0 to 1 - a single value is a grey),
    the opacity ('d', or 'Tr', which is its complement), and the roughness
    ('Pr') and metallic ('Pm') of the PBR extension. A colour stated as a
    spectral curve or a CIE XYZ value ('Kd spectral', 'Kd xyz') is not read.
    What else a material states that changes how it looks is noted in its
    'unread' (see UNREAD), and the references PartCAD wrote in a comment after
    its 'newmtl' are its 'references' (see MATERIAL_COMMENT).
    """
    lines = list(lines)
    comments = _material_comments(lines)
    materials = {}
    current = None
    started = []
    for line_number, text in logical_lines(lines):
        fields = text.split()
        if not fields:
            continue
        keyword, values = fields[0], fields[1:]
        if keyword == "newmtl":
            name = _rest(text)
            current = materials[name] = Material(name)
            started.append((line_number, current))
        elif current is None:
            continue
        elif keyword == "Kd" and values and values[0] in ("spectral", "xyz"):
            current.unread.setdefault("a colour as %s" % values[0], set()).add("Kd " + values[0])
        elif keyword == "Kd" and values:
            found = _numbers(values, 3) or _numbers(values, 1)
            if found is not None:
                current.diffuse = tuple(found) * (3 // len(found))
        elif keyword.startswith(IMAGES):
            current.unread.setdefault("images", set()).add(keyword)
        elif keyword in UNREAD:
            found = [value for value in values if value not in ("spectral", "xyz")]
            amounts = _numbers(found, len(found)) if found else None
            if amounts is None or any(amount != 0.0 for amount in amounts):
                current.unread.setdefault(UNREAD[keyword], set()).add(keyword)
        elif keyword == "d":
            found = _numbers([value for value in values if value != "-halo"], 1)
            if found is not None:
                current.opacity = found[0]
        elif keyword == "Tr" and current.opacity is None:
            found = _numbers(values, 1)
            if found is not None:
                current.opacity = 1.0 - found[0]
        elif keyword in ("Pr", "Pm"):
            found = _numbers(values, 1)
            if found is not None:
                setattr(current, "roughness" if keyword == "Pr" else "metallic", min(1.0, max(0.0, found[0])))
    for line_number, references in comments:
        # The material whose 'newmtl' the comment follows.
        owner = None
        for start, material in started:
            if start >= line_number:
                break
            owner = material
        if owner is not None and owner.references is None:
            owner.references = references
    return materials


def _material_comments(lines):
    """'[(line number, references), ...]': every MATERIAL_COMMENT in 'lines' whose references can be read."""
    found = []
    for number, line in enumerate(lines, start=1):
        text = line.strip()
        if not text.startswith("#"):
            continue
        text = text[1:].strip()
        if not text.startswith(MATERIAL_COMMENT + " "):
            continue
        try:
            data = json.loads(text[len(MATERIAL_COMMENT) :])
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        said = {key: data.get(key) for key in ("color", "material", "finish")}
        said = {key: value for key, value in said.items() if isinstance(value, str) and value}
        if said:
            found.append((number, said))
    return found


def _library_paths(base_dir, name):
    """The files 'mtllib <name>' names: the whole of it if that is a file, as most writers mean it, or each word."""
    whole = os.path.join(base_dir, name)
    if os.path.isfile(whole):
        return [whole]
    return [os.path.join(base_dir, word) for word in name.split()]


def materials(path, libraries):
    """'(materials by name, warnings)': what the material libraries an OBJ file at 'path' names state."""
    found = {}
    missing = []
    base_dir = os.path.dirname(os.path.abspath(path))
    for name in libraries:
        for library in _library_paths(base_dir, name):
            try:
                with open(library, "r", encoding="utf-8", errors="replace") as file:
                    for material_name, material in parse_library(file).items():
                        found.setdefault(material_name, material)
            except OSError:
                missing.append(os.path.relpath(library, base_dir))
    warnings = []
    if missing:
        warnings.append(
            "the material librar%s %s the file names %s not there, so the faces drawn in %s have no colour"
            % (
                "y" if len(missing) == 1 else "ies",
                ", ".join("'%s'" % name for name in missing),
                "is" if len(missing) == 1 else "are",
                "its materials" if len(missing) == 1 else "their materials",
            )
        )
    return found, warnings


def unread_warning(library, names):
    """The one warning of what the materials 'names' state that PartCAD does not carry, or None if there is none.

    'library' is the materials by name, as 'materials' answers. The faces are
    drawn in what is read - the colour, the opacity, the roughness and the
    metalness - and whoever reads the part is told what that leaves out
    rather than finding it missing.
    """
    found = {}
    for name in names:
        material = library.get(name)
        for what, statements in (material.unread if material is not None else {}).items():
            entry = found.setdefault(what, [set(), []])
            entry[0].update(statements)
            entry[1].append(name)
    if not found:
        return None
    said = [
        "%s (%s) in %s" % (what, ", ".join(sorted(statements)), ", ".join("'%s'" % name for name in sorted(materials)))
        for what, (statements, materials) in sorted(found.items())
    ]
    return (
        "the material library states what PartCAD does not carry, and the faces are drawn without it: %s"
        % "; ".join(said)
    )


def _byte(channel):
    return int(round(min(max(float(channel), 0.0), 1.0) * 255))


def cmf_set_of(name, material):
    """What a face drawn in the material 'name' is in, as a CMF set in OBJ's terms ('material' may be None)."""
    import cmf_section

    rgba = None
    roughness = metallic = None
    if material is not None:
        if material.diffuse is not None:
            # 'Kd' is a colour as it is displayed, 0 to 1 a channel.
            opacity = 1.0 if material.opacity is None else min(max(material.opacity, 0.0), 1.0)
            rgba = tuple(_byte(channel) for channel in material.diffuse) + (round(opacity, 6),)
        roughness, metallic = material.roughness, material.metallic
        if material.references:
            import cmf_capture

            # Written by PartCAD: its own references, whatever the material is
            # called, as a glTF's 'extras' are read.
            return cmf_section.CmfSet(
                **material.references,
                rgba=rgba,
                roughness=roughness,
                metallic=metallic,
                origin=cmf_capture.PARTCAD,
            )
    return cmf_section.CmfSet(
        color=name,
        rgba=rgba,
        roughness=roughness,
        metallic=metallic,
        # The part's 'cmfConvention', if it names one, is applied by the core.
        origin="raw:" + CONVENTION,
    )


def _section(obj, built, shape, path):
    """'(the CMF section of 'shape', the bodies 'built', warnings)': each face in the colour of its material."""
    import cmf_capture
    import numpy as np

    names = sorted({name for name in obj.materials if name is not None})
    if not names:
        return None, []
    library, warnings = materials(path, obj.libraries)
    unread = unread_warning(library, names)
    if unread is not None:
        warnings.append(unread)
    number_of = {name: number for number, name in enumerate(names)}
    of_source = [-1 if name is None else number_of[name] for name in obj.materials]
    colored = []
    for body in built.bodies:
        colored.append(
            (body, np.array([of_source[built.made[element].source] for element in body.triangles], dtype=np.int64))
        )
    cmf_capture.reset()
    cmf_capture.note_bodies(colored, lambda number: cmf_set_of(names[number], library.get(names[number])))
    return cmf_capture.section_for(shape), warnings


def read(path):
    """'(shape, CMF section, warnings)' of the OBJ file at 'path'."""
    # The geometry is numbers; a byte UTF-8 cannot decode, in a comment or a
    # group name, is no reason to refuse the file.
    with open(path, "r", encoding="utf-8", errors="replace") as file:
        obj = parse(file)
    built = build(obj.vertices, obj.faces)
    if not built.bodies:
        raise RuntimeError("The OBJ file draws no faces")
    shape = built.shape
    section, warnings = _section(obj, built, shape, path)
    if built.skipped:
        warnings.append(
            "%d of the %d faces cross themselves or bound nothing, and are left out" % (built.skipped, len(obj.faces))
        )
    if built.open:
        warnings.append(
            "%d piece(s) of the mesh are open - an edge with no face on its other side - and are read as"
            " surfaces, not solids" % built.open
        )
    return shape, section, warnings


def process(path, request=None):
    try:
        shape, section, warnings = read(path)
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": str(e), "shape": None}
    return {
        "success": True,
        "exception": None,
        # Validated and moved here, while it is live (see wrapper_common.finished).
        "shape": wrapper_common.finished(shape, cmf=section),
        "warnings": warnings,
    }


if __name__ == "__main__":
    # Called for what it sets up as well: 'finished' reads the request it was handed.
    path, request = wrapper_common.handle_input()
    wrapper_common.handle_output(process(path, request))
