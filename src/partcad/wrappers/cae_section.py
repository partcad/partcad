#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A CAE result cut by a box: what the inside of the part is doing where it was cut.

What the section sliders of the Digital Thread's analysis tabs ask for. A result
is drawn as the outside of the part, coloured by the field the solver worked
out ('cae_support.write_glb()'), and the outside is all it would show cut: a
hollow shell, with the inside of its far walls - coloured by *their* surface
values - where the cut face should be. The answer to "how stressed is the
middle of this bracket" is the colour of the cut face, and that is a value the
surface does not hold.

So a result drawn from a volume mesh keeps the volume beside its surface - the
corners of every cell and the value at every point (see 'cae_support.VOLUME_KEY')
- and a cut is drawn from it, without the solver:

  * the outside, clipped to the box: every triangle of the result's surface,
    each cut by the box's planes, with the value along each cut edge where the
    field takes it;
  * a face on each plane of the box, where the plane runs through the part: the
    section of every cell the plane crosses (each cell cut as the tetrahedra of
    'cae_support.CELL_TETRAHEDRA'), clipped to the rest of the box, with the
    value at each of its corners interpolated along the edge of the cell it lies
    on - which is the field there, for the linear cells this reads.

Both are drawn on the scale the whole result was ('cae_support.FIELD_KEY'), so a
colour means the same value on the cut as it does on the whole, and both share
the points where the field is cut along the same edge at the same plane, so the
cut face meets the outside where the outside ends.

A section is the one the Digital Thread's other tabs send ('partcad.shape_section'):
'{"x": [from, to], ...}' in millimetres, Z up, in the part's own frame - which
is the result's, in metres and Y up as glTF has it, turned back here.

Plain Python, as 'cae_support' is: it runs in the daemon, beside the cache the
result came from ('partcad.cae.section_model'), and the daemon has no NumPy. It
visits every cell once per plane that cuts, and does real work only on the
cells a plane crosses - a thin layer of them.
"""

import json
import math
import struct

import cae_support

# The component types a result's accessors are written in, as 'struct' formats.
_FORMATS = {5126: "f", 5125: "I", 5123: "H", 5121: "B"}
_WIDTHS = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}

# What a result with no volume to cut says when it is asked for a section.
NO_VOLUME = (
    "This result is the outside of the part alone: it keeps no volume to cut a section of. "
    "An implementation that draws it with 'cae_support.write_glb()' from 'cae_support.outer_triangles()' keeps one"
)


class CutError(ValueError):
    """A result that cannot be cut, or a section that keeps nothing of it: the sentence says which."""


def split(data):
    """The JSON document and the binary chunk of a '.glb'."""
    data = bytes(data)
    if len(data) < 20 or data[:4] != b"glTF":
        raise CutError("This result is not a binary glTF")
    total = min(struct.unpack_from("<I", data, 8)[0], len(data))
    offset = 12
    document, binary = None, b""
    while offset + 8 <= total:
        length, kind = struct.unpack_from("<I4s", data, offset)
        chunk = data[offset + 8 : offset + 8 + length]
        if kind == b"JSON":
            document = json.loads(chunk)
        elif kind == b"BIN\0":
            binary = chunk
        offset += 8 + length
    if not isinstance(document, dict):
        raise CutError("This result's glTF has no document")
    return document, binary


def _primitive(document):
    """The one primitive a result is drawn as, or None for a glTF that is not one."""
    try:
        primitive = document["meshes"][0]["primitives"][0]
    except (KeyError, IndexError, TypeError):
        return None
    return primitive if isinstance(primitive, dict) else None


def extras_of(document) -> dict:
    """What PartCAD says about a result's colours, under its primitive's 'extras'; empty for any other glTF."""
    primitive = _primitive(document)
    extras = (primitive or {}).get("extras")
    said = extras.get(cae_support.EXTRAS_KEY) if isinstance(extras, dict) else None
    return said if isinstance(said, dict) else {}


def can_cut(data) -> bool:
    """Whether a model is a result that keeps its volume, and so can be cut: never raises."""
    try:
        volume = extras_of(split(data)[0]).get(cae_support.VOLUME_KEY)
    except Exception:
        return False
    return isinstance(volume, dict) and volume.get("corners") in cae_support.CELL_TETRAHEDRA


def strip(data) -> bytes:
    """The model without its volume: what a reader that draws the whole result needs, and no more.

    The volume is the last two accessors and buffer views of a result
    'cae_support.glb_bytes()' wrote, and comes off the end of the binary chunk.
    Any other file - a result with no volume, a glTF written by something else -
    comes back as it was.
    """
    try:
        document, binary = split(data)
    except CutError:
        return data
    said = extras_of(document)
    volume = said.get(cae_support.VOLUME_KEY)
    if not isinstance(volume, dict):
        return data
    accessors = document.get("accessors") or []
    views = document.get("bufferViews") or []
    owned = sorted({volume.get("values"), volume.get("cells")}, key=lambda k: -1 if k is None else k)
    if len(owned) != 2 or owned != [len(accessors) - 2, len(accessors) - 1]:
        return data
    owned_views = sorted(accessors[k].get("bufferView", -1) for k in owned)
    if owned_views != [len(views) - 2, len(views) - 1]:
        return data
    end = views[owned_views[0]].get("byteOffset", 0)
    del accessors[-2:]
    del views[-2:]
    del said[cae_support.VOLUME_KEY]
    document["buffers"][0]["byteLength"] = end
    return cae_support.pack_glb(document, binary[:end])


def _accessor(document, binary, index):
    """An accessor's values, flat, as a tuple: every component of every element, in order."""
    try:
        accessor = document["accessors"][index]
        view = document["bufferViews"][accessor["bufferView"]]
        code = _FORMATS[accessor["componentType"]]
        width = _WIDTHS[accessor["type"]]
    except (KeyError, IndexError, TypeError) as e:
        raise CutError("This result's glTF does not say where its %s is: %s" % (index, e)) from e
    size = struct.calcsize("<" + code)
    stride = view.get("byteStride")
    if stride and stride != size * width:
        raise CutError("This result's glTF interleaves its arrays, which a result PartCAD writes does not")
    count = int(accessor["count"]) * width
    offset = int(view.get("byteOffset", 0)) + int(accessor.get("byteOffset", 0))
    if offset + count * size > len(binary):
        raise CutError("This result's glTF is shorter than it says")
    return struct.unpack_from("<%d%s" % (count, code), binary, offset)


class _Result:
    """A result as a cut needs it: its surface, its volume and its field, in metres and Z up."""

    def __init__(self, data):
        document, binary = split(data)
        said = extras_of(document)
        volume = said.get(cae_support.VOLUME_KEY)
        if not isinstance(volume, dict):
            raise CutError(NO_VOLUME)
        primitive = _primitive(document)
        try:
            position = primitive["attributes"]["POSITION"]
            indices = primitive["indices"]
            corners = int(volume["corners"])
            count = int(volume["points"])
        except (KeyError, TypeError, ValueError) as e:
            raise CutError("This result's volume is not one PartCAD wrote: %s" % e) from e
        if corners not in cae_support.CELL_TETRAHEDRA:
            raise CutError("This result's cells have %d corners, which is no cell PartCAD cuts" % corners)

        flat = _accessor(document, binary, position)
        # glTF's Y up is turned back: (x, y, z) -> (x, z, -y) is how it was written.
        self.points = [(flat[k], -flat[k + 2], flat[k + 1]) for k in range(0, len(flat), 3)]
        order = _accessor(document, binary, indices)
        self.triangles = [order[k : k + 3] for k in range(0, len(order) - 2, 3)]
        self.values = list(_accessor(document, binary, volume.get("values")))
        self.cells = _accessor(document, binary, volume.get("cells"))
        self.corners = corners
        self.count = count
        field = said.get(cae_support.FIELD_KEY) or {}
        self.low = field.get("low")
        self.high = field.get("high")

        if len(self.values) != len(self.points) or count > len(self.points):
            raise CutError("This result's volume does not match its surface")
        if len(self.cells) % corners or (self.cells and max(self.cells) >= count):
            raise CutError("This result's cells name points it does not have")


def planes_of(section):
    """The half-spaces a section keeps, each as (axis, bound in metres, +1 to keep above it or -1 below)."""
    planes = []
    for axis, name in enumerate(("x", "y", "z")):
        bounds = (section or {}).get(name)
        if bounds is None:
            continue
        low, high = sorted(float(bound) / cae_support.MM_PER_M for bound in bounds)
        planes.append((axis, low, 1.0))
        planes.append((axis, high, -1.0))
    return planes


def cut(data, section) -> bytes:
    """A result cut to 'section', as the bytes of a binary glTF on the whole result's colour scale.

    'section' is a normalized section ('partcad.shape_section.normalize'), in
    millimetres; the file says what it was cut to ('cae_support.SECTION_KEY').
    One that names no axis keeps the whole result, which comes back without its
    volume ('strip').

    Raises:
        CutError: the result keeps no volume, its volume is not one this reads,
            or nothing of it lies inside the section.
    """
    planes = planes_of(section)
    if not planes:
        return strip(data)
    result = _Result(data)
    surface = _Cutter(result, planes)
    for triangle in result.triangles:
        surface.clip_triangle(triangle)
    for index in range(len(planes)):
        surface.cap(index)
    if not surface.triangles:
        raise CutError("Nothing of the result lies inside this section")
    points, triangles, values = surface.compacted()
    return cae_support.glb_bytes(points, triangles, values, low=result.low, high=result.high, section=section)


class _Cutter:
    """The surface of a result cut by planes, built triangle by triangle.

    'side[p][i]' is how far point 'i' is inside plane 'p' - negative outside -
    worked out once for every point there is, and for every point a cut makes
    as it is made. A point where an edge crosses a plane is made once for that
    edge and that plane ('point'), whoever asks, so the outside and the faces
    on the planes share it.
    """

    def __init__(self, result, planes):
        self.result = result
        self.planes = planes
        self.points = list(result.points)
        self.values = list(result.values)
        self.side = [[(point[axis] - bound) * sign for point in self.points] for axis, bound, sign in planes]
        self.made = {}
        self.triangles = []

    def point(self, i, j, plane):
        """Where the edge from 'i' to 'j' crosses 'plane', as a point index: made once per edge and plane."""
        a, b = (i, j) if i < j else (j, i)
        key = (a, b, plane)
        made = self.made.get(key)
        if made is None:
            side = self.side[plane]
            t = side[a] / (side[a] - side[b])
            pa, pb = self.points[a], self.points[b]
            point = tuple(ca + (cb - ca) * t for ca, cb in zip(pa, pb))
            self.points.append(point)
            self.values.append(self.values[a] + (self.values[b] - self.values[a]) * t)
            for p, (axis, bound, sign) in enumerate(self.planes):
                # On its own plane exactly, whatever the arithmetic says.
                self.side[p].append(0.0 if p == plane else (point[axis] - bound) * sign)
            made = len(self.points) - 1
            self.made[key] = made
        return made

    def clip(self, polygon, plane):
        """The part of a convex polygon inside 'plane', in the same turn (Sutherland-Hodgman)."""
        side = self.side[plane]
        kept = []
        for k, i in enumerate(polygon):
            j = polygon[(k + 1) % len(polygon)]
            if side[i] >= 0:
                kept.append(i)
            if (side[i] > 0 and side[j] < 0) or (side[i] < 0 and side[j] > 0):
                kept.append(self.point(i, j, plane))
        return kept

    def emit(self, polygon):
        """A convex polygon, fanned into triangles in the turn it is given in."""
        distinct = [k for n, k in enumerate(polygon) if k != polygon[n - 1]]
        for n in range(1, len(distinct) - 1):
            self.triangles.append((distinct[0], distinct[n], distinct[n + 1]))

    def clip_triangle(self, triangle):
        """A triangle of the result's outside, as much of it as the box keeps."""
        polygon = [int(k) for k in triangle]
        for plane, side in enumerate(self.side):
            inside = [side[k] >= 0 for k in polygon]
            if all(inside):
                continue
            if not any(side[k] > 0 for k in polygon):
                return
            polygon = self.clip(polygon, plane)
            if len(polygon) < 3:
                return
        self.emit(polygon)

    def cap(self, plane):
        """The face of the cut on one plane: the section of every cell it crosses, clipped to the rest of the box."""
        result = self.result
        side = self.side[plane]
        others = [p for p in range(len(self.planes)) if p != plane]
        corners = result.corners
        tetrahedra = cae_support.CELL_TETRAHEDRA[corners]
        cells = result.cells
        for start in range(0, len(cells), corners):
            cell = cells[start : start + corners]
            distances = [side[i] for i in cell]
            # A cell the plane does not run through, or one that lies wholly on
            # the side cut away, has nothing on it; one with only a face on it
            # does if what is kept lies behind that face, which is found below.
            if max(distances) <= 0 or min(distances) > 0:
                continue
            if any(max(self.side[p][i] for i in cell) < 0 for p in others):
                continue
            for tetrahedron in tetrahedra:
                polygon = self._section(plane, [cell[k] for k in tetrahedron])
                for other in others:
                    if len(polygon) < 3:
                        break
                    polygon = self.clip(polygon, other)
                if len(polygon) >= 3:
                    self.emit(self._outward(plane, polygon))

    def _section(self, plane, tetrahedron):
        """Where 'plane' runs through a tetrahedron, as the corners of a convex polygon in turn; empty for nowhere."""
        side = self.side[plane]
        above = [i for i in tetrahedron if side[i] > 0]
        below = [i for i in tetrahedron if side[i] < 0]
        on = [i for i in tetrahedron if side[i] == 0]
        if not above:
            return []
        if not below:
            # A face on the plane, with the rest of the cell kept behind it:
            # where the cut runs along the mesh's own faces, this is the cut face.
            return on if len(on) == 3 else []
        polygon = on + [self.point(a, b, plane) for a in above for b in below]
        if len(polygon) < 3:
            return []
        axis = self.planes[plane][0]
        u, v = [k for k in range(3) if k != axis]
        points = [self.points[k] for k in polygon]
        cu = sum(p[u] for p in points) / len(points)
        cv = sum(p[v] for p in points) / len(points)
        return sorted(polygon, key=lambda k: math.atan2(self.points[k][v] - cv, self.points[k][u] - cu))

    def _outward(self, plane, polygon):
        """The polygon turned to face out of the box, which is away from what the plane keeps."""
        axis, _, sign = self.planes[plane]
        u, v = [k for k in range(3) if k != axis]
        # Twice its signed area seen along the axis, in the (u, v) order.
        p = [self.points[k] for k in polygon]
        area = sum(p[n][u] * p[(n + 1) % len(p)][v] - p[(n + 1) % len(p)][u] * p[n][v] for n in range(len(p)))
        # Positive when it turns counter-clockwise looking down the axis, which
        # needs (u, v, axis) right-handed: (y, z, x) and (x, y, z) are, (x, z, y)
        # is not, so for y the sign is turned.
        if axis == 1:
            area = -area
        return polygon if area * -sign >= 0 else polygon[::-1]

    def compacted(self):
        """The points the triangles use, their values, and the triangles renumbered to them."""
        used = sorted({k for triangle in self.triangles for k in triangle})
        number = {old: new for new, old in enumerate(used)}
        points = [self.points[k] for k in used]
        values = [self.values[k] for k in used]
        triangles = [(number[a], number[b], number[c]) for a, b, c in self.triangles]
        return points, triangles, values
