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
body is which is what its pieces say. Normals and smoothing groups are not
geometry.

**Colours** ('materials'). A face is in the colour of its material, as the
material library ('.mtl') beside the file states it - its diffuse colour 'Kd',
its opacity 'd' (or 'Tr'), its PBR roughness 'Pr' and metallic 'Pm', and how
the Phong model it states ('Ks', 'Ns', 'Ni', 'Tf', 'Ke', under its 'illum')
lights it, said in PartCAD's terms ('optics_of') - written into the part's CMF
section in OBJ's own terms (convention 'obj': the material's name) for the core
to convert, which a colour, a material or a finish declaration may claim. A
library PartCAD wrote also says PartCAD's own references (MATERIAL_COMMENT),
which are read as they are. What else a material states that changes how it
looks - its other images, the PBR extension's sheen, clearcoat and anisotropy -
is not carried, and is said not to be ('unread_warning').

**Images.** The image a material's colour is drawn with ('map_Kd', a PNG or a
JPEG beside the file) is carried, and laid on each face as the file lays it:
the face's corners' texture coordinates ('vt', moved and scaled as the
statement's '-o' and '-s' say) are the face's 'cmf_section.UvMap' - a
triangle's three, a quad's four, which lay the image on its bilinear surface
as on a planar one. A larger planar polygon, or a concave quad, the file lays
flat keeps three of them; one it lays otherwise - with a perspective - is cut
into triangles, each laid by its own, which is the one change to the faces an
image makes. A face whose corners have no coordinates, or name ones the file
does not define, is laid by the box, as a colour declaration's image is
('texture_mapping').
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
# PartCAD wrote are read back (MATERIAL_COMMENT). 5: the image a material is
# drawn with ('map_Kd'), laid by the faces' texture coordinates, and the Phong
# model's highlight, index, filter and emission ('optics_of'). 6: the 'Kd' that
# image is multiplied by ('texture_of'). 7: its other maps - normal, emissive,
# metallic-roughness ('_other_maps').
CACHE_VERSION = 7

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
    material files the file names, as it names them. 'texcoords' are its
    texture coordinates ('vt', '(u, v)'), and 'face_texcoords[i]' a 0-based
    index into them per corner of face 'i', or None for a face that gives any
    corner none.
    """

    __slots__ = ("vertices", "faces", "materials", "libraries", "texcoords", "face_texcoords")

    def __init__(self, vertices, faces, materials, libraries, texcoords=None, face_texcoords=None):
        self.vertices = vertices
        self.faces = faces
        self.materials = materials
        self.libraries = libraries
        self.texcoords = texcoords or []
        self.face_texcoords = face_texcoords or [None] * len(faces)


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


def _texcoord_index(token, defined):
    """The 0-based texture coordinate a face's 'token' ('v/vt' or 'v/vt/vn') names, or None where it names none.

    Counted as a vertex index is ('_vertex_index'): from the first 'vt' of the
    file, from 1, or back from the last one defined before the face. One that
    names nothing there is - or is no number - is None too: texture
    coordinates lay an image, and are no reason to refuse the faces.
    """
    parts = token.split("/")
    if len(parts) < 2 or not parts[1]:
        return None
    try:
        index = int(parts[1])
    except ValueError:
        return None
    if index > 0:
        return index - 1
    if index < 0 and -index <= defined:
        return defined + index
    return None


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
    'mtllib') and where each of its corners is on the image its material is
    drawn with ('vt'): normals, groups ('o', 'g') and smoothing groups are not
    geometry, and a vertex keeps its x, y and z whatever follows them (a 'w',
    or the r, g and b of a vertex colour). A keyword is separated from what
    follows it by any whitespace.
    """
    vertices = []
    faces = []
    materials = []
    libraries = []
    texcoords = []
    face_texcoords = []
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
            found = [_texcoord_index(value, len(texcoords)) for value in values]
            face_texcoords.append(found if None not in found else None)
        elif keyword == "vt":
            try:
                numbers = [float(value) for value in values[:2]]
            except ValueError:
                numbers = []
            # 'v' is 0 where the file says only 'u', as the specification has
            # it; one that says no number is kept as none, so that the ones
            # after it keep their numbers, and lays nothing.
            texcoords.append((numbers[0], numbers[1] if len(numbers) > 1 else 0.0) if numbers else None)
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
    for number, found in enumerate(face_texcoords):
        if found is not None and any(index >= len(texcoords) or texcoords[index] is None for index in found):
            # A coordinate the file does not define, or does not say: the face lays nothing.
            face_texcoords[number] = None
    return Obj(vertices, [face for _, face in faces], materials, libraries, texcoords, face_texcoords)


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
    edges and its vertices are made with. 'uvs' is where each corner is on the
    image its material is drawn with, '(u, v)' in the order of 'corners', or
    None where the file says nothing of it; the two are turned round together.
    """

    __slots__ = ("corners", "source", "surface", "tolerance", "uvs")

    def __init__(self, corners, source, surface, tolerance=PLANAR_TOLERANCE, uvs=None):
        self.corners = corners
        self.source = source
        self.surface = surface
        self.tolerance = tolerance
        self.uvs = uvs

    def reverse(self):
        self.corners.reverse()
        if self.uvs is not None:
            self.uvs.reverse()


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


def _corners(face, numbers, uvs=None):
    """The welded corners of 'face', a corner the same as the one before it dropped; and their 'uvs' with them.

    '(corners, uvs)': 'uvs' is a '(u, v)' per corner of 'face', or None.
    """
    corners, kept = [], []
    for position, index in enumerate(face):
        number = numbers[index]
        if not corners or corners[-1] != number:
            corners.append(number)
            kept.append(position)
    while len(corners) > 1 and corners[0] == corners[-1]:
        corners.pop()
        kept.pop()
    return corners, ([uvs[position] for position in kept] if uvs is not None else None)


def _affine_fit(polygon, uvs):
    """How far the polygon's places on the image are from the one affine map of its plane, as a share of their extent.

    0 for corners the file lays as a flat image is laid, which is what a
    planar polygon of a model usually is; much more for one it lays with a
    perspective, which one face laid by three of its corners would not keep.
    """
    import numpy as np

    points = np.asarray(polygon, dtype=np.float64)
    places = np.asarray(uvs, dtype=np.float64)
    centred = points - points.mean(axis=0)
    # The polygon in its own plane, by its two widest directions.
    _u, _s, axes = np.linalg.svd(centred, full_matrices=False)
    flat = np.c_[centred @ axes[:2].T, np.ones(len(points))]
    fitted, _residual, _rank, _values = np.linalg.lstsq(flat, places, rcond=None)
    extent = max(float(np.ptp(places, axis=0).max()), 1e-12)
    return float(np.abs(flat @ fitted - places).max()) / extent


# How far, as a share of the image's extent on a polygon, the polygon's corners
# may be from one affine map of its plane and still be laid by one: what
# printing texture coordinates to six digits does to a flat one.
AFFINE_TOLERANCE = 1e-5


def elements(points, corners, source, uvs=None, textured=False):
    """The faces to make of the polygon through 'corners' ('Element's), or None if none can be made of it.

    See the module docstring, step 3. 'uvs' is where each corner is on its
    material's image, kept with the corners of each face made. A planar
    polygon of more than four corners that the file lays with an image other
    than as a flat image is laid ('_affine_fit'), and is 'textured' - drawn
    with one - is cut into triangles, so that each is laid as the file lays it.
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
        return [Element(list(corners), source, TRIANGLE, uvs=_listed(uvs))]
    off = _off_plane(polygon, normal)
    if off <= PLANAR_TOLERANCE or off <= NEAR_PLANAR * _size(polygon):
        if _crosses_itself(_projected(polygon)):
            return None
        # A convex quad is laid by the bilinear patch through its corners,
        # whatever its file lays on it; a concave one folds that patch over
        # itself, and is laid flat, like a larger polygon, or cut.
        laid_flat = (
            not textured
            or uvs is None
            or (count == 4 and not _folds(polygon, normal))
            or _affine_fit(polygon, uvs) <= AFFINE_TOLERANCE
        )
        if laid_flat:
            return [Element(list(corners), source, PLANE, max(PLANAR_TOLERANCE, 2 * off), _listed(uvs))]
    elif count == 4 and not _folds(polygon, normal):
        return [Element(list(corners), source, BILINEAR, uvs=_listed(uvs))]
    cut = triangles(polygon)
    if cut is None:
        return None
    return [
        Element(
            [corners[i] for i in triangle],
            source,
            TRIANGLE,
            uvs=[uvs[i] for i in triangle] if uvs is not None else None,
        )
        for triangle in cut
    ]


def _listed(uvs):
    return list(uvs) if uvs is not None else None


def uv_map(points, element):
    """The 'cmf_section.UvMap' the face made of 'element' is laid by, or None where the file lays nothing on it.

    A triangle by its three corners, a quad - bilinear, or planar and convex -
    by its four, and a larger planar polygon, or a concave quad, which the file
    lays flat ('elements'), by the three of its corners farthest apart.
    """
    import cmf_section

    if element.uvs is None:
        return None
    corners = [points[index] for index in element.corners]
    if len(corners) == 3 or (len(corners) == 4 and not _folds(corners, newell(corners))):
        return cmf_section.UvMap(corners, element.uvs)
    chosen = _spread(corners)
    return cmf_section.UvMap([corners[i] for i in chosen], [element.uvs[i] for i in chosen])


def _spread(points):
    """Three of 'points' that span the widest triangle: the first, the farthest from it, the farthest from both."""
    first = 0
    second = max(range(len(points)), key=lambda i: _length(_sub(points[i], points[first])))
    along = _sub(points[second], points[first])
    third = max(
        range(len(points)), key=lambda i: _length(_cross3(along, _sub(points[i], points[first]))) if i != second else -1
    )
    return first, second, third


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


def _fan(points, corners):
    """Six times the signed volume of the cone from the origin to a polygon, cut into triangles from its first corner."""
    a = points[corners[0]]
    return sum(_dot(a, _cross3(points[b], points[c])) for b, c in zip(corners[1:-1], corners[2:]))


def _signed_volume(points, made, piece):
    """The volume 'piece' bounds as its faces run - negative when they face in - as its faces are built.

    A polygon that is planar is the same cut into triangles from any corner. A
    quad that is not is built on its bilinear surface, which halves the
    tetrahedron its corners span, and so is the mean of the two ways to cut it
    in two: either one alone can be out by more than a thin piece's volume,
    and turn it inside out.
    """
    total = 0.0
    for number in piece:
        corners = list(made[number].corners)
        if len(corners) == 4:
            total += (_fan(points, corners) + _fan(points, corners[1:] + corners[:1])) / 2.0
        else:
            total += _fan(points, corners)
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
            made[number].reverse()
    if not consistent:
        return False
    if closed and _signed_volume(points, made, piece) < 0:
        for number in piece:
            made[number].reverse()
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
    face of the file face 'i' is of, and its corners index 'points', the
    welded vertices. 'skipped' counts the faces of the file that nothing could
    be made of.
    """

    __slots__ = ("bodies", "made", "skipped", "points")

    def __init__(self, bodies, made, skipped, points=None):
        self.bodies = bodies
        self.made = made
        self.skipped = skipped
        self.points = points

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


def build(vertices, faces, uvs=None, textured=None):
    """The 'Built' bodies of the OBJ mesh 'vertices'/'faces' (see the module docstring, steps 2 to 5).

    'uvs' is, per face, where each of its corners is on its material's image
    ('(u, v)' per corner), or None; 'textured' whether each face's material
    is drawn with one (see 'elements').
    """
    points, numbers = weld(vertices)
    made = []
    skipped = 0
    for source, face in enumerate(faces):
        corners, laid = _corners(face, numbers, uvs[source] if uvs is not None else None)
        found = elements(points, corners, source, laid, bool(textured[source]) if textured is not None else False)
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
        return Built(bodies, made, skipped, points)

    split, edges = pieces(made)
    bodies = []
    for piece in split:
        closed = orient(points, made, piece, edges)
        builder = _Builder(points)
        built = [builder.face(made[number]) for number in piece]
        builder.finish()
        bodies.append(_body(built, made, piece, closed))
    return Built(bodies, made, skipped, points)


# --- Materials -------------------------------------------------------------


class Material:
    """What a material library says of one material: its colour, its opacity, its image, and how it is lit.

    Each None where the library does not say it: 'diffuse' ('Kd'), 'opacity'
    ('d', or 1 - 'Tr'), 'roughness' and 'metallic' ('Pr', 'Pm'), 'specular'
    ('Ks', the mean of its three), 'exponent' ('Ns'), 'emissive' ('Ke'),
    'index' ('Ni'), 'filter' ('Tf', the mean of its three) and 'illum', the
    illumination model, which says which of them its surface is lit with (see
    'optics_of'). 'image' is 'map_Kd' (an 'mtl_map.MapStatement'), and
    'image_data' its bytes, read beside the library ('materials'); 'tints'
    whether its 'Kd' multiplies that image, as the format says it does (see
    'parse_library' for the library where it does not). 'statements' are its
    other map statements PartCAD may read, by keyword, of which 'maps' are those
    it does, by 'cmf_section.MAP_KINDS' (see '_other_maps'), and 'map_data'
    their images' '(bytes, name)', by kind.
    """

    __slots__ = (
        "name",
        "diffuse",
        "opacity",
        "roughness",
        "metallic",
        "specular",
        "exponent",
        "emissive",
        "index",
        "filter",
        "illum",
        "image",
        "image_data",
        "statements",
        "maps",
        "map_data",
        "tints",
        "directory",
        "references",
        "unread",
    )

    def __init__(self, name):
        self.name = name
        self.diffuse = None
        self.opacity = None
        self.roughness = None
        self.metallic = None
        self.specular = None
        self.exponent = None
        self.emissive = None
        self.index = None
        self.filter = None
        self.illum = None
        self.image = None
        self.image_data = None
        self.statements = {}
        self.maps = {}
        self.map_data = {}
        self.tints = True
        # The directory the library is in, which its images are named from.
        self.directory = None
        # PartCAD's references, where PartCAD wrote the library (see
        # MATERIAL_COMMENT): '{"color": ..., "material": ..., "finish": ...}'.
        self.references = None
        # What it states that changes how it looks and is not read, by what it
        # is ('images', 'emission', ...), each with the statements that say it
        # - see UNREAD and 'unread_warning'.
        self.unread = {}


# What a material library may state that changes how a surface looks and that
# PartCAD does not carry, by what it is: the statements are read only to say
# that they were not (see 'unread_warning'). An image is any map but the
# diffuse colour's ('map_Kd', which is read); the PBR extension's sheen,
# clearcoat and anisotropy only where they are something other than none. An
# ambient colour ('Ka') is the Phong model's light from nowhere, which nearly
# every writer states whatever the material and PartCAD's light has a place of
# its own for, and is not said.
IMAGES = ("map_", "bump", "disp", "decal", "refl", "norm")
DIFFUSE_IMAGE = "map_Kd"
# The other map statements an image may be read from, as a texture's other
# maps ('cmf_section.Texture.maps', '_other_maps'); a bump map only where
# Blender wrote the library.
OTHER_IMAGES = ("norm", "map_Ke", "map_Pr", "map_Pm", "map_Bump", "map_bump", "bump")
BUMP_IMAGES = ("map_Bump", "map_bump", "bump")

# The illumination models ('illum') of the specification, by what each lights
# a surface with. 0 and 1 have no highlight ('Ks' and 'Ns' are not used); 5 and
# 7 reflect as Fresnel has it and 6 and 7 refract, which is what uses the index
# ('Ni'); and 6 and 7 filter the light they let through by 'Tf'.
NO_HIGHLIGHT = (0, 1)
USES_INDEX = (5, 6, 7)
REFRACTS = (6, 7)

# The largest image a material may be drawn with: what a colour declaration's
# image may be ('partcad.cmf_texture.MAX_IMAGE_BYTES'), for the same reason -
# it travels inside the payload of the part.
MAX_IMAGE_BYTES = 16 * 1024 * 1024

# The comment PartCAD's OBJ exporter writes after a material's 'newmtl', with its
# references ('# partcad.cmf {"color": "//pkg:signal-red", ...}'): read back as
# PartCAD's own terms, as a glTF's 'extras' are. A comment, so that every other
# reader skips it. The twin of 'export_obj.MATERIAL_COMMENT'.
MATERIAL_COMMENT = "partcad.cmf"
UNREAD = {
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


def _written_by_blender(lines) -> bool:
    """Whether a material library's 'lines' begin with the comment Blender writes at the top of one ("# Blender ...")."""
    for line in lines:
        text = line.strip()
        if not text:
            continue
        if not text.startswith("#"):
            return False
        if text[1:].split()[:1] == ["Blender"]:
            return True
    return False


def parse_library(lines):
    """The materials ('Material', by name) a material library's ('.mtl') 'lines' state.

    What a part's faces are drawn in and with is read: the diffuse colour
    ('Kd', red, green and blue from 0 to 1 - a single value is a grey), the
    opacity ('d', or 'Tr', which is its complement), the image the colour is
    drawn with ('map_Kd'), the roughness ('Pr') and metallic ('Pm') of the PBR
    extension, and the Phong model's specular colour and exponent ('Ks', 'Ns'),
    emission ('Ke'), index ('Ni'), transmission filter ('Tf') and illumination
    model ('illum'), which 'optics_of' makes PartCAD's terms of. A colour
    stated as a spectral curve or a CIE XYZ value ('Kd spectral', 'Kd xyz') is
    not read. What else a material states that changes how it looks is noted
    in its 'unread' (see UNREAD), and the references PartCAD wrote in a comment
    after its 'newmtl' are its 'references' (see MATERIAL_COMMENT).

    'Kd' multiplies 'map_Kd', as the format says, but in a library Blender
    wrote (a comment at its top says so): Blender writes the value of a base
    colour an image is linked over, which it ignores reading it back - a grey
    0.8 whatever the image - so such a library is read as Blender reads it.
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
        elif keyword in ("Kd", "Ks", "Ke", "Tf") and values and values[0] in ("spectral", "xyz"):
            current.unread.setdefault("a colour as %s" % values[0], set()).add("%s %s" % (keyword, values[0]))
        elif keyword in ("Kd", "Ks", "Ke", "Tf") and values:
            found = _numbers(values, 3) or _numbers(values, 1)
            if found is not None:
                found = tuple(found) * (3 // len(found))
                if keyword == "Kd":
                    current.diffuse = found
                elif keyword == "Ke":
                    current.emissive = found
                else:
                    # A specular colour and a filter are said here as how much,
                    # which is what PartCAD's light has a place for.
                    setattr(current, "specular" if keyword == "Ks" else "filter", sum(found) / 3.0)
        elif keyword in ("Ns", "Ni"):
            found = _numbers(values, 1)
            if found is not None:
                setattr(current, "exponent" if keyword == "Ns" else "index", found[0])
        elif keyword == "illum":
            found = _numbers(values, 1)
            if found is not None and found[0] == int(found[0]):
                current.illum = int(found[0])
        elif keyword == DIFFUSE_IMAGE:
            import mtl_map

            current.image = mtl_map.parse(values)
        elif keyword in OTHER_IMAGES:
            import mtl_map

            current.statements[keyword] = mtl_map.parse(values)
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
    blender = _written_by_blender(lines)
    for material in materials.values():
        if blender:
            material.tints = False
        _other_maps(material, blender)
    return materials


def _other_maps(material, blender):
    """Make 'material.maps' of its other map statements ('statements'), noting in its 'unread' what is not read.

    A normal map is 'norm', the PBR extension's - or, in a library Blender
    wrote, 'map_Bump', which is how Blender writes one and reads it back (a
    bump map of heights, which the statement is to any other reader, is not
    read); its strength ('-bm') is not carried, and one other than 1 is said.
    The emission's is 'map_Ke'. A roughness and a metalness map are read as
    the one image glTF has for both ('metallicRoughness'), which is what they
    are where they name one file, the roughness its green channel and the
    metalness its blue ('-imfchan g', '-imfchan b'), and not otherwise. Each
    is laid by its colour image's coordinates, and so is read only where it is
    laid where that is ('-o', '-s').
    """
    said = material.statements
    if not said:
        return
    found, used = {}, set()
    normal = "norm" if "norm" in said else None
    if normal is None and blender:
        normal = next((keyword for keyword in BUMP_IMAGES if keyword in said), None)
    if normal is not None:
        found["normal"] = normal
        if said[normal].strength != 1.0:
            material.unread.setdefault("a normal map's strength", set()).add("%s -bm" % normal)
    if "map_Ke" in said:
        found["emissive"] = "map_Ke"
    roughness, metalness = said.get("map_Pr"), said.get("map_Pm")
    if roughness is not None and metalness is not None:
        if (
            roughness.name == metalness.name
            and (roughness.channel, metalness.channel) == ("g", "b")
            and roughness.laid_alike(metalness)
        ):
            found["metallicRoughness"] = "map_Pr"
            used.add("map_Pm")
    layout = material.image
    for kind in [kind for kind in ("normal", "occlusion", "emissive", "metallicRoughness") if kind in found]:
        keyword = found[kind]
        statement = said[keyword]
        if layout is not None and not statement.laid_alike(layout):
            material.unread.setdefault("an image laid otherwise than its colour image", set()).add(keyword)
            used.add(keyword)
            continue
        if statement.skipped:
            material.unread.setdefault("how the image is laid", set()).update(
                "%s %s" % (keyword, option) for option in statement.skipped
            )
        layout = layout or statement
        material.maps[kind] = statement
        used.add(keyword)
    for keyword in said:
        if keyword not in used:
            material.unread.setdefault("images", set()).add(keyword)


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
    """'(materials by name, warnings)': what the material libraries an OBJ file at 'path' names state.

    And the image each material's colour is drawn with ('read_image'), read
    from beside the library that names it.
    """
    found = {}
    missing = []
    base_dir = os.path.dirname(os.path.abspath(path))
    for name in libraries:
        for library in _library_paths(base_dir, name):
            try:
                with open(library, "r", encoding="utf-8", errors="replace") as file:
                    for material_name, material in parse_library(file).items():
                        material.directory = os.path.dirname(os.path.abspath(library))
                        found.setdefault(material_name, material)
            except OSError:
                missing.append(os.path.relpath(library, base_dir))
    for material in found.values():
        read_image(material, base_dir)
        _note_unread_optics(material)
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


def read_image(material, base_dir):
    """Read the image 'material' names ('map_Kd') into its 'image_data', or note in its 'unread' why it is not.

    And the images of its other maps ('maps') into its 'map_data', alike.

    A PNG or a JPEG - what every drawing and export of PartCAD carries - no
    larger than MAX_IMAGE_BYTES, at or below the OBJ file's own directory 'base_dir':
    an OBJ fetched from a catalog could otherwise name any file this machine
    can read and have it carried, in the part, wherever the part goes. The
    options that change more of how it looks than where it lies ('-clamp',
    '-mm', ...) are noted too.
    """
    statement = material.image
    if statement is not None:
        if statement.skipped:
            material.unread.setdefault("how the image is laid", set()).update(
                "%s %s" % (DIFFUSE_IMAGE, option) for option in statement.skipped
            )
        material.image_data = _image_file(material, statement, DIFFUSE_IMAGE, base_dir)
    # Its other maps, read alike: each image once, however many maps name it.
    for kind, other in material.maps.items():
        keyword = next(key for key, said in material.statements.items() if said is other)
        data = _image_file(material, other, keyword, base_dir)
        if data is not None:
            material.map_data[kind] = (data, other.name)


def _image_file(material, statement, keyword, base_dir):
    """The bytes of the image 'statement' names, or None - noted in 'material.unread' - where it is not read."""
    import cmf_section

    if not statement.name:
        return None
    base = os.path.realpath(base_dir)
    path = os.path.realpath(os.path.join(material.directory or base, statement.name))
    try:
        inside = not os.path.isabs(statement.name) and os.path.commonpath([base, path]) == base
    except ValueError:  # another drive, on Windows
        inside = False
    reason = data = None
    if not inside:
        reason = "an image outside the directory the OBJ file is in"
    else:
        try:
            if os.path.getsize(path) > MAX_IMAGE_BYTES:
                reason = "an image larger than the %d bytes one may be" % MAX_IMAGE_BYTES
            else:
                with open(path, "rb") as file:
                    data = file.read()
                if cmf_section.image_type(data) is None:
                    reason, data = "an image that is neither a PNG nor a JPEG", None
        except OSError:
            reason = "an image that is not there"
    if reason is not None:
        material.unread.setdefault(reason, set()).add("%s %s" % (keyword, statement.name))
    return data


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


# The highest specular exponent a library may state ('Ns'), as the
# specification bounds it.
MAX_EXPONENT = 1000.0


def roughness_of_exponent(exponent):
    """The roughness a highlight of specular exponent 'exponent' ('Ns') is: the inverse of PartCAD's own shininess.

    PartCAD draws a roughness 'r' with a Blinn-Phong highlight of exponent
    '2 / r^4 - 2' ('raster_scene.shininess_of', 'finish.ts'), which is the
    model 'Ns' is the exponent of - the specification's highlight is
    '(H . N)^Ns' - so a face is drawn with the highlight its library states.
    """
    exponent = min(max(float(exponent), 0.0), MAX_EXPONENT)
    return (2.0 / (exponent + 2.0)) ** 0.25


def exponent_of_roughness(roughness):
    """The specular exponent ('Ns') of a roughness: the inverse of 'roughness_of_exponent', at most MAX_EXPONENT."""
    roughness = min(max(float(roughness), 0.0), 1.0)
    if roughness <= 0.0:
        return MAX_EXPONENT
    return min(MAX_EXPONENT, 2.0 / roughness**4 - 2.0)


def head_on(ior):
    """The share of light a surface of no metal and index 'ior' reflects head on: '((n - 1) / (n + 1))^2'."""
    return ((ior - 1.0) / (ior + 1.0)) ** 2


def optics_of(material) -> dict:
    """How a material says its surface is lit beyond its colour, in PartCAD's terms ('cmf_section.CmfSet').

    The Phong model a library states is said as PartCAD's light says it
    (docs/design/cmf.md, section 3.1), and only where the material's
    illumination model ('illum') lights a surface with it - a library states
    'Ks', 'Ni' and 'Tf' whatever the model, and a model that does not use
    them says nothing by them:

    - 'roughness': 'Pr' where it is stated, else the highlight 'Ns' states
      ('roughness_of_exponent'), where the model has one (not 0 or 1);
    - 'specular': the strength 'Ks' states - Phong's 'Ks' is how much of the
      light the highlight reflects, which PartCAD says as a share of what the
      index reflects head on ('head_on'), at most all of it, and said only
      where it is less; 0 where the model has no highlight;
    - 'ior': 'Ni', where the model reflects as Fresnel does or refracts (5,
      6, 7), and only from 1 up: an index below 1 is no substance's;
    - 'transmission': 'Tf', the share of light the filter lets through,
      where the model refracts the light it lets through (6, 7);
    - 'emission': 'Ke', a colour the surface gives off light in, at a
      strength of its brightest channel where that is more than 1.
    """
    said = {"roughness": material.roughness, "metallic": material.metallic}
    illum = material.illum
    lit = illum not in NO_HIGHLIGHT
    if said["roughness"] is None and lit and material.exponent is not None:
        said["roughness"] = round(roughness_of_exponent(material.exponent), 6)
    if illum in USES_INDEX and material.index is not None and material.index >= 1.0:
        said["ior"] = float(material.index)
    if not lit:
        said["specular"] = 0.0
    elif material.specular is not None:
        reflected = head_on(said.get("ior", 1.5))
        strength = min(1.0, max(0.0, material.specular) / reflected) if reflected > 0 else 1.0
        if strength < 1.0:
            said["specular"] = round(strength, 6)
    if illum in REFRACTS and material.filter is not None:
        said["transmission"] = min(1.0, max(0.0, material.filter))
    if material.emissive is not None and max(material.emissive) > 0:
        brightest = max(material.emissive)
        strength = max(1.0, brightest)
        said["emission"] = tuple(_byte(channel / strength) for channel in material.emissive) + (round(strength, 6),)
    return {key: value for key, value in said.items() if value is not None}


def _note_unread_optics(material):
    """Note in 'material.unread' what its library states of its light that 'optics_of' cannot say."""
    if material.illum in USES_INDEX and material.index is not None and material.index < 1.0:
        material.unread.setdefault("an index below 1", set()).add("Ni %g" % material.index)


def _layout(material):
    """The map statement whose image lays a material's images: its colour image's, else its first other map's; or None."""
    if material.image_data is not None:
        return material.image
    import cmf_section

    return next((material.maps[kind] for kind in cmf_section.MAP_KINDS if kind in material.map_data), None)


def texture_of(material):
    """The 'cmf_section.Texture' a material's colour is drawn with ('map_Kd'), laid as the file lays it; or None.

    Tinted by the material's 'Kd', which the format multiplies the image by -
    where the library's 'Kd' does ('Material.tints') - and with its other maps
    ('map_data'). One with other maps and no colour image is laid over white
    ('cmf_section.BLANK_IMAGE'), which its 'Kd' makes its colour, whoever
    wrote the library.
    """
    import cmf_section

    if material is None or (material.image_data is None and not material.map_data):
        return None
    blank = material.image_data is None
    tint = None
    if material.diffuse is not None and (material.tints or blank):
        tint = tuple(_byte(channel) for channel in material.diffuse)
    data, name = (cmf_section.BLANK_IMAGE, None) if blank else (material.image_data, material.image.name)
    return cmf_section.Texture(data, name, laid=cmf_section.UV, tint=tint, maps=material.map_data)


def cmf_set_of(name, material):
    """What a face drawn in the material 'name' is in, as a CMF set in OBJ's terms ('material' may be None)."""
    import cmf_section

    rgba = None
    optics = {}
    texture = None
    if material is not None:
        if material.diffuse is not None:
            # 'Kd' is a colour as it is displayed, 0 to 1 a channel.
            opacity = 1.0 if material.opacity is None else min(max(material.opacity, 0.0), 1.0)
            rgba = tuple(_byte(channel) for channel in material.diffuse) + (round(opacity, 6),)
        optics = optics_of(material)
        texture = texture_of(material)
        if material.references:
            import cmf_capture

            # Written by PartCAD: its own references, whatever the material is
            # called, as a glTF's 'extras' are read.
            return cmf_section.CmfSet(
                **material.references,
                rgba=rgba,
                texture=texture,
                origin=cmf_capture.PARTCAD,
                **optics,
            )
    return cmf_section.CmfSet(
        color=name,
        rgba=rgba,
        texture=texture,
        # The part's 'cmfConvention', if it names one, is applied by the core.
        origin="raw:" + CONVENTION,
        **optics,
    )


def _library(obj, path):
    """'(material names, materials by name, warnings)' of the OBJ 'obj' read from 'path'."""
    names = sorted({name for name in obj.materials if name is not None})
    if not names:
        return names, {}, []
    library, warnings = materials(path, obj.libraries)
    unread = unread_warning(library, names)
    if unread is not None:
        warnings.append(unread)
    return names, library, warnings


def _section(obj, built, shape, names, library, points):
    """The CMF section of 'shape', the bodies 'built': each face in the colour of its material, laid on its image."""
    import cmf_capture
    import numpy as np

    if not names:
        return None
    number_of = {name: number for number, name in enumerate(names)}
    of_source = [-1 if name is None else number_of[name] for name in obj.materials]
    colored = []
    for body in built.bodies:
        made = [built.made[element] for element in body.triangles]
        materials_of = np.array([of_source[element.source] for element in made], dtype=np.int64)
        laid = [uv_map(points, element) for element in made] if any(e.uvs is not None for e in made) else None
        colored.append((body, materials_of, laid))
    cmf_capture.reset()
    cmf_capture.note_bodies(colored, lambda number: cmf_set_of(names[number], library.get(names[number])))
    return cmf_capture.section_for(shape)


def _face_uvs(obj, library):
    """'(uvs, textured)': where each corner of each face is on its material's image, and whether it has one.

    A face's places are None where the file gives a corner of it none, or its
    material draws with no image: then nothing is laid by them, and the face
    is built as it would be without them.
    """
    textured = [
        name is not None and library.get(name) is not None and _layout(library[name]) is not None
        for name in obj.materials
    ]
    if not obj.texcoords or not any(textured):
        return None, textured
    uvs = []
    for number, found in enumerate(obj.face_texcoords):
        if found is None or not textured[number]:
            uvs.append(None)
            continue
        statement = _layout(library[obj.materials[number]])
        uvs.append([statement.laid(obj.texcoords[index]) for index in found])
    return uvs, textured


def read(path):
    """'(shape, CMF section, warnings)' of the OBJ file at 'path'."""
    # The geometry is numbers; a byte UTF-8 cannot decode, in a comment or a
    # group name, is no reason to refuse the file.
    with open(path, "r", encoding="utf-8", errors="replace") as file:
        obj = parse(file)
    names, library, warnings = _library(obj, path)
    uvs, textured = _face_uvs(obj, library)
    built = build(obj.vertices, obj.faces, uvs, textured)
    if not built.bodies:
        raise RuntimeError("The OBJ file draws no faces")
    shape = built.shape
    section = _section(obj, built, shape, names, library, built.points)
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
