#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How far each face and each edge of a print ends up from where its design has it.

The sandbox half of the 'warpage' analysis ('partcad.warpage'). A solver has
followed the print's program and answered with a *field*: where each point of
what was laid was laid, and how far it had moved once the print was off the bed
and cold. What it knows nothing about is the design. So the comparison is made
here, the same way whichever solver the field came from:

1. **The field is put where the design is.** It is in the program's coordinates:
   the design turned so that the printer comes down on it, and -- by a slicer --
   moved to the middle of a bed. It is turned back and, unless it already lies
   where the design does, moved: centre on centre in the plane of the bed, bottom
   on bottom. One that is not the design's size is refused, because it is then of
   something else.
2. **The design's faces and edges are sampled**, and how far each sample moved is
   read off the nearest points of the field: a plane fitted through them, so that
   a sample half a line outside the last bead is extrapolated to rather than
   given the bead's own value.
3. **The print is laid on the design as well as it lies.** A print that came off
   the bed and is lying a millimetre to the left is not warped. The rigid motion
   that brings the faces closest to the design's, weighing each sample by its
   area, is taken out. It never scales: shrinking is what is being looked for.
4. **Each feature is measured.** A face by how far it is from the design's
   *across* itself, the largest anywhere on it: a point that slid along a face
   is still on the face, a round one as much as a flat one. An edge by how far it
   is from the design's in any direction but along itself.

A feature most of which the field says nothing about -- nothing was laid there --
has no measurement, and says so.

Answers one record per face and edge, and a model of the design with every one of
them a node of its own ('face:3', 'edge:7'), coloured by the share of the
tolerance it takes up. And the same as **values**, a run's record as any other
analysis leaves one ('record'): how far off each point is and which way it went,
and the tolerance they are held to, which is what a picture, a deformed one or a
file for ParaView is made from ('solved').
"""

import io
import math
import os
import struct
import sys
import tempfile

import pyexpat  # noqa: F401

sys.path.append(os.path.dirname(__file__))
import cae_support
import record
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that.
CACHE_VERSION = 3

# What a solver answers with: the arrays of the field (see 'read_field').
POINTS = "points"
DISPLACEMENT = "displacement"
STRESS = "stress"

# How many points of the field a sample is read off. More than the four a plane
# needs, because the nearest of them often lie in one layer or one column.
NEIGHBOURS = 24

# How finely the design is sampled: this many samples along its diagonal, and
# never closer together than half a line of the print. Finer than what a solver
# tells apart, for the picture: a face and the edges around it are sampled each
# on its own, and drawn many times as far bent as they are, gaps open between
# them where there are fewer.
SAMPLES_ALONG = 80

# The most of a feature the field may say nothing about before nothing is said
# about the feature.
UNCOVERED = 0.5

# What a feature that was not measured is drawn in.
GREY = (150, 150, 150, 255)

# What the result's fields are called: how far each point is from the design, as
# its face or its edge is measured, and which way it went.
DEVIATION = "deviation"
MOVED = "displacement"


class FieldError(Exception):
    """The field cannot be compared with the design: it is not one, or it is not of this print."""


# --------------------------------------------------------------------------- #
# The field                                                                   #
# --------------------------------------------------------------------------- #


def read_field(content):
    """(points, displacements, stresses or None) of a field file, each checked to be what it says it is.

    A NumPy '.npz' of 'points' (N, 3) and 'displacement' (N, 3), in millimetres
    and the program's coordinates, and optionally 'stress' (N,) in MPa. Read
    without pickle: it came from an implementation, and is data.
    """
    import numpy as np

    try:
        with np.load(io.BytesIO(bytes(content)), allow_pickle=False) as arrays:
            points = np.asarray(arrays[POINTS], dtype=float)
            moved = np.asarray(arrays[DISPLACEMENT], dtype=float)
            stress = np.asarray(arrays[STRESS], dtype=float) if STRESS in arrays.files else None
    except KeyError as e:
        raise FieldError("the field has no %s" % e) from e
    except Exception as e:
        raise FieldError("the field cannot be read: %s" % e) from e
    if points.ndim != 2 or points.shape[1:] != (3,) or len(points) < 4:
        raise FieldError("the field's '%s' is not a list of at least four points: %r" % (POINTS, points.shape))
    if moved.shape != points.shape:
        raise FieldError(
            "the field has %d points and %r displacements, which is not one each" % (len(points), moved.shape)
        )
    if stress is not None and stress.shape != (len(points),):
        raise FieldError("the field has %d points and %r stresses, which is not one each" % (len(points), stress.shape))
    if not np.isfinite(points).all() or not np.isfinite(moved).all():
        raise FieldError("the field holds values that are not numbers: the solver did not settle on an answer")
    if stress is not None and not np.isfinite(stress).all():
        raise FieldError("the field's '%s' holds values that are not numbers" % STRESS)
    return points, moved, stress


def machine_rotation(axis):
    """The matrix turning the design into the program's frame: what '//builtin/cam' turns it by.

    The six cases of 'cam_gcode._orientation', which takes the axis the tool
    comes down along onto -Z, and as exact as they are there. A test holds the
    two to each other.
    """
    import numpy as np

    x, y, z = (float(c) for c in (axis or (0.0, 0.0, -1.0)))
    if abs(z) >= max(abs(x), abs(y)):
        if z < 0:
            return np.eye(3)
        return np.array([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]])
    if abs(x) > abs(y):
        s = 1.0 if x > 0 else -1.0
        return np.array([[0.0, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, 0.0]])
    s = -1.0 if y > 0 else 1.0
    return np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -s], [0.0, s, 0.0]])


def placed(points, moved, low, high, axis, slack):
    """The field in the design's frame, given the box ('low', 'high') of the design in its own.

    'slack' is how far apart two boxes of one thing may be: the outermost bead
    is laid half a line inside the design, and an element may reach past it.

    Where on the bed the print is and how high are told apart, because a slicer
    changes the first and leaves the second: a height that agrees is left alone,
    or the field would be read off another layer than the one it is of.
    """
    import numpy as np

    rotation = machine_rotation(axis)
    corners = np.array([[(low, high)[(k >> c) & 1][c] for c in range(3)] for k in range(8)]) @ rotation.T
    want_low, want_high = corners.min(axis=0), corners.max(axis=0)
    have_low, have_high = points.min(axis=0), points.max(axis=0)
    shift = np.zeros(3)
    elsewhere = (np.abs(have_low - want_low) > slack) | (np.abs(have_high - want_high) > slack)
    if elsewhere.any():
        sizes, wanted = have_high - have_low, want_high - want_low
        if (np.abs(sizes - wanted) > 2.0 * slack).any():
            raise FieldError(
                "the field is of something %s mm across, and the print is %s mm: it is not in the program's "
                "coordinates, or it holds more than the print (a brim, a support, the bed)"
                % (" x ".join("%.1f" % c for c in sizes), " x ".join("%.1f" % c for c in wanted))
            )
        if elsewhere[:2].any():
            shift[:2] = ((have_low + have_high - want_low - want_high) / 2.0)[:2]
        if elsewhere[2]:
            shift[2] = have_low[2] - want_low[2]
    # Rows are points, so the inverse of a rotation is a product with it.
    return (points - shift) @ rotation, moved @ rotation


class Reader:
    """How far the print moved at any point, read off the field's nearest ones."""

    def __init__(self, points, moved, line_width):
        import numpy as np
        from scipy.spatial import cKDTree  # pyright: ignore[reportAttributeAccessIssue]

        self.moved = moved
        self.points = points
        self.tree = cKDTree(points)
        self.count = min(NEIGHBOURS, len(points))
        # How far apart the field's own points are, by the distance to the
        # eighth nearest: past a few of those from any of them, nothing was
        # laid. The points of one column are closer than those of one layer,
        # which is why it is not the nearest.
        some = points[:: max(1, len(points) // 5000)]
        distances, _ = self.tree.query(some, k=min(9, len(points)))
        self.reach = max(2.0 * line_width, 3.0 * float(np.median(distances[:, -1])))

    def at(self, samples):
        """How far each of 'samples' moved, (S, 3): NaN where the field has nothing near it."""
        import numpy as np

        result = np.full((len(samples), 3), np.nan)
        for start in range(0, len(samples), 20000):
            some = samples[start : start + 20000]
            distances, indices = self.tree.query(some, k=self.count)
            near = distances[:, 0] <= self.reach
            if not near.any():
                continue
            distances, indices, some = distances[near], indices[near], some[near]
            # Nearer points count for more, and none for infinitely more.
            scale = np.maximum(distances[:, :1], 0.05 * self.reach)
            weights = 1.0 / (distances**2 + scale**2)
            weights /= weights.sum(axis=1, keepdims=True)
            here, moved = self.points[indices], self.moved[indices]
            centre = np.einsum("sk,skc->sc", weights, here)
            mean = np.einsum("sk,skc->sc", weights, moved)
            offsets, changes = here - centre[:, None], moved - mean[:, None]
            spread = np.einsum("sk,ska,skb->sab", weights, offsets, offsets)
            slope = np.einsum("sk,ska,skb->sab", weights, offsets, changes)
            # How the field changes, only along what its points spread over: a
            # single layer says nothing about up, and is not extrapolated up.
            values, vectors = np.linalg.eigh(spread)
            floor = np.maximum(values[:, -1:] * 1e-3, 1e-12)
            inverse = np.where(values > floor, 1.0 / np.maximum(values, floor), 0.0)
            gradient = np.einsum("sai,si,sbi,sbc->sac", vectors, inverse, vectors, slope)
            read = mean + np.einsum("sa,sac->sc", some - centre, gradient)
            result[start + np.flatnonzero(near)] = read
        return result


# --------------------------------------------------------------------------- #
# The design                                                                  #
# --------------------------------------------------------------------------- #


class Feature:
    """One face or edge of the design, as samples: where they are, and what each stands for.

    'directions' is what a sample's movement is measured against: the normal of
    a face, the tangent of an edge. 'weights' is the area a sample of a face
    stands for. 'triangles' index a face's samples; an edge's follow each other.
    'nearest' is given for what is curved: a point's nearest one on the feature,
    and the direction there, or None where nothing of it is square to the point.
    """

    def __init__(self, kind, index, geometry, points, directions, weights=None, triangles=None, nearest=None):
        self.kind = kind
        self.index = index
        self.geometry = geometry
        self.points = points
        self.directions = directions
        self.weights = weights
        self.triangles = triangles
        self.nearest = nearest
        self.moved = None
        self.values = None

    @property
    def name(self):
        """What a comment on it is written under: 'face:3', 'edge:7'."""
        return "%s:%d" % (self.kind, self.index)

    def measure(self, moved):
        """How far each sample ended up from the design, in the way that counts for what this is.

        From the face or the edge and not from where the sample was on it: what
        slid along it is still on it. Of a flat face and a straight edge that is
        the movement across it. A curved one falls away from its tangent, so
        there it is taken from the point of it that is nearest now.
        """
        import numpy as np

        directions = self.directions
        if self.nearest is not None:
            moved, directions = np.array(moved), np.array(directions)
            for k in np.flatnonzero(np.isfinite(moved).all(axis=1)):
                ended = self.points[k] + moved[k]
                found = self.nearest(ended)
                # It started on the feature, so it is no further from it than it
                # moved. What is found further away is square to it and not the
                # nearest: a curve that ends before the point does has only such.
                if found is None or np.linalg.norm(ended - found[0]) > np.linalg.norm(moved[k]) + 1e-9:
                    continue
                moved[k], directions[k] = ended - found[0], found[1]
        along = np.einsum("sc,sc->s", moved, directions)
        if self.kind == "face":
            self.values = np.abs(along)
        else:
            self.values = np.linalg.norm(moved - along[:, None] * directions, axis=1)


def _type_of(adaptor):
    """'plane', 'cylinder', 'line', ... of a surface or a curve."""
    name = str(adaptor.GetType()).rsplit(".", 1)[-1].split("_", 1)[-1]
    return {"OtherSurface": "surface", "OtherCurve": "curve"}.get(name, name.lower())


def _unit(vector):
    """'vector' at a length of one, or zeros where it has none."""
    size = vector.Magnitude()
    return (vector.X() / size, vector.Y() / size, vector.Z() / size) if size > 1e-12 else (0.0, 0.0, 0.0)


def _nearest_on_face(face):
    """What finds a point's nearest one on the surface 'face' lies on, and its normal there."""
    from OCP.BRep import BRep_Tool
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.ShapeAnalysis import ShapeAnalysis_Surface

    surface = BRep_Tool.Surface_s(face)
    analysis = ShapeAnalysis_Surface(surface)

    def nearest(point):
        uv = analysis.ValueOfUV(gp_Pnt(*(float(c) for c in point)), 1e-6)
        at, along_u, along_v = gp_Pnt(), gp_Vec(), gp_Vec()
        surface.D1(uv.X(), uv.Y(), at, along_u, along_v)
        normal = _unit(along_u.Crossed(along_v))
        # The tip of a cone has no normal, and neither says how far off it is.
        return ((at.X(), at.Y(), at.Z()), normal) if any(normal) else None

    return nearest


def _nearest_on_edge(edge):
    """What finds a point's nearest one on the curve 'edge' lies on, and its tangent there; None without a curve."""
    from OCP.BRep import BRep_Tool
    from OCP.GeomAPI import GeomAPI_ProjectPointOnCurve
    from OCP.gp import gp_Pnt, gp_Vec

    curve = BRep_Tool.Curve_s(edge, 0.0, 0.0)
    if curve is None:
        return None

    def nearest(point):
        found = GeomAPI_ProjectPointOnCurve(gp_Pnt(*(float(c) for c in point)), curve)
        if found.NbPoints() == 0:
            return None
        at, along = gp_Pnt(), gp_Vec()
        curve.D1(found.LowerDistanceParameter(), at, along)
        return (at.X(), at.Y(), at.Z()), _unit(along)

    return nearest


def _bisected(points, triangles, spacing):
    """The same triangles with no side longer than 'spacing': the longest is halved until none is."""
    points = [tuple(p) for p in points]
    halves = {}

    def half(i, j):
        key = (min(i, j), max(i, j))
        if key not in halves:
            points.append(tuple((a + b) / 2.0 for a, b in zip(points[i], points[j])))
            halves[key] = len(points) - 1
        return halves[key]

    done, todo = [], [tuple(int(k) for k in t) for t in triangles]
    limit = spacing * spacing
    while todo:
        a, b, c = todo.pop()
        sides = [
            (sum((p - q) ** 2 for p, q in zip(points[i], points[j])), i, j, k)
            for i, j, k in ((a, b, c), (b, c, a), (c, a, b))
        ]
        longest, i, j, k = max(sides)
        if longest <= limit:
            done.append((a, b, c))
            continue
        m = half(i, j)
        todo.append((i, m, k))
        todo.append((m, j, k))
    return points, done


def _face(face, index, spacing):
    import numpy as np
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location

    location = TopLoc_Location()
    mesh = BRep_Tool.Triangulation_s(face, location)
    if mesh is None or mesh.NbTriangles() == 0:
        return None
    move = location.Transformation()
    corners = []
    for k in range(1, mesh.NbNodes() + 1):
        p = mesh.Node(k).Transformed(move)
        corners.append((p.X(), p.Y(), p.Z()))
    flip = face.Orientation() == TopAbs_REVERSED
    triangles = []
    for k in range(1, mesh.NbTriangles() + 1):
        a, b, c = (i - 1 for i in mesh.Triangle(k).Get())
        triangles.append((a, c, b) if flip else (a, b, c))
    corners, triangles = _bisected(corners, triangles, spacing)
    points, triangles = np.array(corners), np.array(triangles, dtype=int)
    first, second, third = (points[triangles[:, k]] for k in range(3))
    across = np.cross(second - first, third - first)
    # Each corner's normal is its triangles', by area, and it stands for a third
    # of the area of each.
    normals, weights = np.zeros_like(points), np.zeros(len(points))
    for k in range(3):
        np.add.at(normals, triangles[:, k], across)
        np.add.at(weights, triangles[:, k], np.linalg.norm(across, axis=1) / 6.0)
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = np.divide(normals, lengths, out=np.zeros_like(normals), where=lengths > 0)
    geometry = _type_of(BRepAdaptor_Surface(face))
    nearest = None if geometry == "plane" else _nearest_on_face(face)
    return Feature("face", index, geometry, points, normals, weights, triangles, nearest)


def _edge(edge, index, spacing):
    import numpy as np
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_AbscissaPoint, GCPnts_UniformAbscissa
    from OCP.gp import gp_Pnt, gp_Vec

    curve = BRepAdaptor_Curve(edge)
    length = GCPnts_AbscissaPoint.Length_s(curve)
    if length <= 1e-6:
        return None
    count = min(max(int(math.ceil(length / spacing)) + 1, 5), 2000)
    # By name: OCP 8 takes a number there for the length between two points.
    even = GCPnts_UniformAbscissa(curve, theNbPoints=count)
    if not even.IsDone():
        return None
    points, tangents = [], []
    for k in range(1, even.NbPoints() + 1):
        point, tangent = gp_Pnt(), gp_Vec()
        curve.D1(even.Parameter(k), point, tangent)
        points.append((point.X(), point.Y(), point.Z()))
        tangents.append(_unit(tangent))
    geometry = _type_of(curve)
    nearest = None if geometry == "line" else _nearest_on_edge(edge)
    return Feature("edge", index, geometry, np.array(points), np.array(tangents, dtype=float), nearest=nearest)


def features_of(shape, line_width):
    """Every face and edge of the design, sampled, and the length of its diagonal.

    Numbered as OCCT indexes them ('TopExp.MapShapes', from one), which is how a
    comment names one. A seam, which a closed surface is cut along, and a
    degenerate edge are features of nothing, and are left out.
    """
    from occt_compat import Bnd_Box, TopoDS, TopTools_IndexedDataMapOfShapeListOfShape, TopTools_IndexedMapOfShape
    from OCP.BRep import BRep_Tool
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    if box.IsVoid():
        raise FieldError("the design is empty")
    xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
    diagonal = math.dist((xmin, ymin, zmin), (xmax, ymax, zmax))
    spacing = max(line_width / 2.0, diagonal / SAMPLES_ALONG)
    # Finer than anything a printer lays, so that a curved face's facets are not
    # what is measured.
    BRepMesh_IncrementalMesh(shape, max(diagonal * 5e-4, 0.005), False, 0.2, True)

    features = []
    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_FACE, found)
    for index in range(1, found.Extent() + 1):
        features.append(
            _face(TopoDS.Face_s(found.FindKey(index)), index, spacing)  # pyright: ignore[reportAttributeAccessIssue]
        )

    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, found)
    ancestors = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, ancestors)
    for index in range(1, found.Extent() + 1):
        edge = TopoDS.Edge_s(found.FindKey(index))  # pyright: ignore[reportAttributeAccessIssue]
        if BRep_Tool.Degenerated_s(edge):
            continue
        faces = (
            [TopoDS.Face_s(f) for f in ancestors.FindFromKey(edge)]  # pyright: ignore[reportAttributeAccessIssue]
            if ancestors.Contains(edge)
            else []
        )
        if any(BRep_Tool.IsClosed_s(edge, face) for face in faces):
            continue
        features.append(_edge(edge, index, spacing))
    return [feature for feature in features if feature is not None], diagonal


# --------------------------------------------------------------------------- #
# The comparison                                                              #
# --------------------------------------------------------------------------- #


def laid_on(points, moved, weights):
    """The rigid motion that lays the moved points on where they started, as well as it can: (rotation, translation).

    Kabsch's: the least of the weighted sum of squares, with a mirror image
    never taken for a rotation. No scale: a print that shrank is a print that is
    too small.
    """
    import numpy as np

    weights = weights / weights.sum()
    ended = points + moved
    from_centre, to_centre = weights @ ended, weights @ points
    spread = (ended - from_centre).T @ ((points - to_centre) * weights[:, None])
    u, _, vt = np.linalg.svd(spread)
    turn = np.diag([1.0, 1.0, np.sign(np.linalg.det(vt.T @ u.T)) or 1.0])
    rotation = vt.T @ turn @ u.T
    return rotation, to_centre - rotation @ from_centre


def compare(request):
    """The whole of it: a record per feature, the peaks and the model (see the module's docstring)."""
    import numpy as np

    line_width = float(request.get("lineWidth") or 0.4)
    tolerance = request.get("tolerance")
    points, moved, stress = read_field(request["field"])
    features, diagonal = features_of(request["shape"], line_width)
    faces = [feature for feature in features if feature.kind == "face"]
    if not faces:
        raise FieldError("the design has no faces to compare the print with")

    reader = Reader(points, moved, line_width)
    everything = np.concatenate([feature.points for feature in faces])
    points, moved = placed(
        points, moved, everything.min(axis=0), everything.max(axis=0), request.get("toolAxis"), reader.reach
    )
    reader = Reader(points, moved, line_width)

    read = [reader.at(feature.points) for feature in features]
    over = np.concatenate([m for f, m in zip(features, read) if f.kind == "face"])
    weights = np.concatenate([f.weights for f in faces])
    known = np.isfinite(over).all(axis=1) & (weights > 0)
    if known.sum() < 3:
        raise FieldError("the field is nowhere near the design's faces, so there is nothing to compare")
    rotation, translation = laid_on(everything[known], over[known], weights[known])

    records = []
    for feature, moves in zip(features, read):
        residual = (feature.points + moves) @ rotation.T + translation - feature.points
        feature.measure(residual)
        feature.moved = residual
        covered = np.isfinite(feature.values)
        found = {
            "feature": feature.name,
            "kind": feature.kind,
            "index": feature.index,
            "geometry": feature.geometry,
            "deviation": None,
        }
        if covered.mean() >= 1.0 - UNCOVERED:
            worst = int(np.nanargmax(feature.values))
            found["deviation"] = float(feature.values[worst])
            found["at"] = [float(c) for c in feature.points[worst]]
        else:
            feature.values = np.full(len(feature.points), np.nan)
            at = feature.points[len(feature.points) // 2]
            found["at"] = [float(c) for c in at]
        records.append(found)

    worst = max((one for one in records if one["deviation"] is not None), key=lambda one: one["deviation"], default={})
    peak = worst.get("deviation")
    return {
        "features": records,
        "peak_deviation": peak,
        "peak_residual_stress": None if stress is None else float(np.nanmax(np.abs(stress))),
        "model": model(features, diagonal, tolerance, peak or 0.0),
        "record": solved(features, diagonal, tolerance, peak, worst.get("at"), request.get(record.MAX_BYTES_KEY)),
    }


# --------------------------------------------------------------------------- #
# The model                                                                   #
# --------------------------------------------------------------------------- #


def _tube_radius(diagonal):
    """How thick an edge is drawn, for a design this large."""
    return max(diagonal * 0.003, 0.05)


def _tube(feature, radius):
    """An edge as a thin hexagonal tube: points, triangles, and which sample each point is of."""
    import numpy as np

    sides = 6
    points, triangles, owners = [], [], []
    normal = None
    for k, (point, tangent) in enumerate(zip(feature.points, feature.directions)):
        # Carried along from the last ring, so that the tube does not twist.
        if normal is None or not np.any(tangent):
            normal = normal if normal is not None else np.eye(3)[int(np.argmin(np.abs(tangent)))]
        normal = normal - np.dot(normal, tangent) * tangent
        size = np.linalg.norm(normal)
        if size < 1e-9:
            normal = np.eye(3)[int(np.argmin(np.abs(tangent)))]
            normal = normal - np.dot(normal, tangent) * tangent
            size = np.linalg.norm(normal)
        normal = normal / size
        side = np.cross(tangent, normal)
        for s in range(sides):
            angle = 2.0 * math.pi * s / sides
            points.append(point + radius * (math.cos(angle) * normal + math.sin(angle) * side))
            owners.append(k)
        if k:
            a, b = (k - 1) * sides, k * sides
            for s in range(sides):
                t = (s + 1) % sides
                triangles.append((a + s, b + t, b + s))
                triangles.append((a + s, a + t, b + t))
    return np.array(points), triangles, owners


def _drawn(points, triangles, values, high):
    """One feature as (positions, colours, indices), glTF's way up and in metres, cut where the colour changes."""
    known = [t for t in triangles if all(math.isfinite(values[k]) for k in t)]
    unknown = [t for t in triangles if not all(math.isfinite(values[k]) for k in t)]
    points = [tuple(float(c) / cae_support.MM_PER_M for c in p) for p in points]
    positions, colours, indices = [], [], []
    if known:
        filled = [v if math.isfinite(v) else 0.0 for v in values]
        stops = len(cae_support._RAMP) - 1
        levels = [high * k / stops for k in range(stops + 1)]
        positions, indices, filled = cae_support.split_at_levels(points, known, filled, levels)
        colours = cae_support.colours_for(filled, 0.0, high)
    if unknown:
        base = len(positions)
        positions = list(positions) + points
        colours = list(colours) + [GREY] * len(points)
        indices = list(indices) + [tuple(base + k for k in t) for t in unknown]
    # Only the points a triangle uses: cutting leaves the ones it started from.
    used = sorted({k for t in indices for k in t})
    renumbered = {k: n for n, k in enumerate(used)}
    return (
        [(positions[k][0], positions[k][2], -positions[k][1]) for k in used],
        [colours[k] for k in used],
        [renumbered[k] for t in indices for k in t],
    )


def model(features, diagonal, tolerance, peak):
    """The design as a '.glb', a node per feature under the feature's name, coloured by how far off it is.

    By the share of the tolerance it takes up, so that the top colour is "at or
    past it" whatever the tolerance is; and where there is none, by how far off
    it is, up to the furthest.
    """
    high = 1.0 if tolerance else max(peak, 1e-9)
    radius = _tube_radius(diagonal)
    document = {
        "asset": {"version": "2.0", "generator": "PartCAD"},
        "scene": 0,
        "scenes": [{"nodes": []}],
        "nodes": [],
        "meshes": [],
        "bufferViews": [],
        "accessors": [],
    }
    binary = bytearray()

    def accessor(blob, target, **fields):
        document["bufferViews"].append(
            {"buffer": 0, "byteOffset": len(binary), "byteLength": len(blob), "target": target}
        )
        binary.extend(blob)
        binary.extend(b"\0" * (-len(binary) % 4))
        document["accessors"].append({"bufferView": len(document["bufferViews"]) - 1, **fields})
        return len(document["accessors"]) - 1

    for feature in features:
        values = feature.values / tolerance if tolerance else feature.values
        points, triangles = feature.points, feature.triangles
        if feature.kind == "edge":
            points, triangles, owners = _tube(feature, radius)
            values = values[owners]
        positions, colours, indices = _drawn(points, [tuple(t) for t in triangles], [float(v) for v in values], high)
        if not indices:
            continue
        attributes = {
            "POSITION": accessor(
                b"".join(struct.pack("<3f", *p) for p in positions),
                34962,
                componentType=5126,
                count=len(positions),
                type="VEC3",
                min=[min(p[c] for p in positions) for c in range(3)],
                max=[max(p[c] for p in positions) for c in range(3)],
            ),
            "COLOR_0": accessor(
                b"".join(struct.pack("<4B", *c) for c in colours),
                34962,
                componentType=5121,
                normalized=True,
                count=len(colours),
                type="VEC4",
            ),
        }
        primitive = {
            "attributes": attributes,
            "indices": accessor(
                struct.pack("<%dI" % len(indices), *indices),
                34963,
                componentType=5125,
                count=len(indices),
                type="SCALAR",
            ),
            "mode": 4,
            "extras": {cae_support.EXTRAS_KEY: {cae_support.FIELD_KEY: {"low": 0.0, "high": high}}},
        }
        document["scenes"][0]["nodes"].append(len(document["nodes"]))
        document["nodes"].append({"name": feature.name, "mesh": len(document["meshes"])})
        document["meshes"].append({"name": feature.name, "primitives": [primitive]})
    document["buffers"] = [{"byteLength": len(binary)}]
    return cae_support.pack_glb(document, bytes(binary))


# --------------------------------------------------------------------------- #
# The record                                                                  #
# --------------------------------------------------------------------------- #


def solved(features, diagonal, tolerance, peak, at, max_bytes=None):
    """The comparison as values: a run's record, as its files' names and what is in them.

    The design's faces, and its edges as the thin tubes the model has them as,
    so that a picture of it shows what is out where the list says it is. What
    was not measured is in neither field and is left out: a result holds
    numbers, and it has none. The tolerance is the limit on the deviation, whose
    peak is the furthest face or edge.

    Written in a directory of this process's own and handed back as bytes, as
    the model is: a sandbox may share no directory with whoever asked.
    """
    import numpy as np

    points, triangles, deviations, moves = [], [], [], []
    radius = _tube_radius(diagonal)
    for feature in features:
        placed_at, of, owners = feature.points, feature.triangles, None
        if feature.kind == "edge":
            placed_at, of, owners = _tube(feature, radius)
        values = feature.values if owners is None else feature.values[owners]
        moved = feature.moved if owners is None else feature.moved[owners]
        known = np.isfinite(values) & np.isfinite(moved).all(axis=1)
        kept = [tuple(int(k) for k in t) for t in of if all(known[k] for k in t)]
        used = sorted({k for t in kept for k in t})
        renumbered = {k: len(points) + n for n, k in enumerate(used)}
        points.extend(placed_at[k] / cae_support.MM_PER_M for k in used)
        deviations.extend(values[k] for k in used)
        moves.extend(moved[k] for k in used)
        triangles.extend(tuple(renumbered[k] for k in t) for t in kept)

    with tempfile.TemporaryDirectory(prefix="partcad-warpage-") as directory:
        kept = record.Record({record.MAX_BYTES_KEY: max_bytes}, directory=directory)
        if triangles:
            result = kept.result(points, triangles)
            result.field(DEVIATION, deviations, unit="mm", quantity="deviation from the design")
            result.field(MOVED, moves, unit="mm", kind="vector")
            if tolerance:
                result.limit(DEVIATION, threshold=tolerance, peak=peak, unit="mm", name="general tolerance", at=at)
            # Up to the tolerance, where there is one, as the model is coloured.
            result.default(DEVIATION, "allowable" if tolerance else "auto")
        kept.write()
        written = {}
        for name in sorted(os.listdir(directory)):
            with open(os.path.join(directory, name), "rb") as f:
                written[name] = f.read()
        return written


if __name__ == "__main__":
    _, request = wrapper_common.handle_input()
    try:
        result = {"success": True, "exception": None}
        result.update(compare(request))
    except FieldError as e:
        # An answer about the field, for the reader: no traceback.
        result = {"success": False, "exception": str(e)}
    except Exception as e:
        wrapper_common.handle_exception(e)
        result = {"success": False, "exception": str(e)}
    wrapper_common.handle_output(result)
