#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How heavy each line of a drawing is, carried beside its geometry.

A DXF states a *line weight* for each entity it draws -- the width the line is
plotted at, in hundredths of a millimetre -- or says that the entity's layer
states it ('BYLAYER', which is the default). It is how a drawing tells a cut
from a score, or an outline from a centre line, and BREP has nowhere to keep
it: a sketch read from a DXF is faces and edges, and an edge is a curve.

So the wrapper that reads a drawing writes down, in the metadata of the shape
it hands back (under KEY), which edges of that shape were drawn at which
weight: for each weight, each such edge by its *midpoint, its two ends and the
points a quarter of the way in from each* ('signature'). Those are what an edge
keeps through everything a sketch goes through on its way to a renderer --
encoded, cached, decoded again in another process -- and together they tell one
edge of a flat drawing from every other: the midpoint alone does not, since two
lines that cross where each is halved share one, nor do the midpoint and the
ends of a closed curve, which a circle shares with an ellipse about the same
centre that is as wide. A renderer then splits the shape by weight
before it projects it ('split') and draws each part on a layer of that weight:
'//builtin/render''s DXF as the layer's line weight, its SVG as the stroke
width, marked with MARKER so that reading the SVG back as a sketch reads the
weight back too. That is the whole round trip -- DXF to sketch to SVG to sketch
to DXF -- and nothing on it has to know where the weight came from.

Only edges that were drawn at a stated weight are recorded. One that was not --
a line whose weight is the drawing's default -- has no weight of its own, and
is drawn as every line of a drawing is drawn when nothing says otherwise.

This runs in a sandbox, with OCP, and imports nothing of PartCAD's.
"""

import collections

# The metadata key the weights are recorded under, beside the sections every
# shape's metadata may hold (see 'ocp_serialize.make_metadata'): a list of
# '{"weight": <millimetres>, "edges": [<signature>, ...]}', one per weight,
# lightest first, each edge's signature its midpoint, its two ends and the two
# quarter points as '[[x, y, z], ...]' ('signature'). One of only the first three
# points, which is what an older reader recorded, is found again by those.
KEY = "line_weights"

# The attribute an SVG layer drawn at a stated weight carries, in millimetres --
# what the stroke width also says, but said as a line weight rather than as how
# the line is to be painted: a weight of 0 is a line as thin as the device can
# draw it, and a stroke of 0 is no line at all.
MARKER = "data-partcad-line-weight"

# DXF's line weights, in hundredths of a millimetre: group code 370 takes these
# and no others (AutoCAD's list, which ezdxf checks a value against as well).
DXF_WEIGHTS = (0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90, 100, 106, 120, 140, 158, 200, 211)

# What group code 370 says when an entity does not state a weight of its own:
# its layer's, its block reference's, or the drawing's default.
BYLAYER = -1
BYBLOCK = -2
DEFAULT = -3

# How close two points are to be one, in millimetres: a micron. A signature is
# computed from the same curve on both sides and agrees to the last bit; this is
# for a curve a reader rebuilt -- an SVG's paths are joined and fixed before they
# make a face -- which still passes within a micron of where it was. A recorded
# point is kept as computed, not rounded: a sketch scaled up after it was read
# moves the recorded point with it, and would scale a rounding up out of reach.
TOLERANCE = 1e-3


def millimetres(dxf_weight):
    """A DXF line weight (group code 370) in millimetres, or None for one that defers to something else."""
    if dxf_weight is None or dxf_weight < 0:
        return None
    return dxf_weight / 100.0


def dxf_weight(weight):
    """The DXF line weight nearest 'weight' millimetres: DXF takes only the values in DXF_WEIGHTS."""
    wanted = float(weight) * 100.0
    return min(DXF_WEIGHTS, key=lambda value: (abs(value - wanted), value))


def label(weight):
    """'weight' as it is written in a layer's name and in MARKER: '0.35', '0', '2.11'."""
    text = ("%.3f" % float(weight)).rstrip("0").rstrip(".")
    return text or "0"


def _point_at(curve, fraction):
    first, last = curve.FirstParameter(), curve.LastParameter()
    point = curve.Value(first + (last - first) * fraction)
    # '+ 0.0': -0.0 is written down as 0.0.
    return [point.X() + 0.0, point.Y() + 0.0, point.Z() + 0.0]


def signature(edge):
    """What tells 'edge' from every other edge of a flat drawing: '[midpoint, end, end, quarter, quarter]'.

    The ends in a fixed order, so that an edge reversed -- which is what a face
    does to the edges of a hole -- is still written down as the edge it was;
    they are compared in either order all the same (see '_same'). Each quarter
    point follows its end: the one a quarter of the way in from the first end,
    then the one a quarter of the way in from the second. For a closed curve,
    whose ends are one point, the quarter points are what tell it from another
    closed curve through that point and the opposite one.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Curve

    curve = BRepAdaptor_Curve(edge)
    ends = [(_point_at(curve, 0.0), _point_at(curve, 0.25)), (_point_at(curve, 1.0), _point_at(curve, 0.75))]
    ends.sort(key=lambda end: end[0])
    (first, first_quarter), (second, second_quarter) = ends
    return [_point_at(curve, 0.5), first, second, first_quarter, second_quarter]


def _along(edge):
    """Five points of 'edge': its ends, and the points a quarter, a half and three quarters of the way along."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve

    curve = BRepAdaptor_Curve(edge)
    return [_point_at(curve, fraction) for fraction in (0.0, 0.25, 0.5, 0.75, 1.0)]


def edges_of(shape):
    """Every edge of 'shape', each once, in the order OCCT explores them."""
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_ShapeEnum.TopAbs_EDGE, found)
    return [
        TopoDS.Edge_s(found.FindKey(index))  # pyright: ignore[reportAttributeAccessIssue]
        for index in range(1, found.Extent() + 1)
    ]


def _near(one, other):
    return sum((a - b) ** 2 for a, b in zip(one, other)) <= TOLERANCE**2


class _Edges:
    """Edges by their signatures, each with a value, found again by a signature within TOLERANCE of one."""

    def __init__(self):
        self._cells = collections.defaultdict(list)

    @staticmethod
    def _cell(point):
        return tuple(int(round(coordinate / TOLERANCE)) for coordinate in point)

    def add(self, signature, value):
        self._cells[self._cell(signature[0])].append((signature, value))

    def find(self, signature):
        x, y, z = self._cell(signature[0])
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for other, value in self._cells.get((x + dx, y + dy, z + dz), ()):
                        if _same(signature, other):
                            return value
        return None


def _same(signature, other):
    """Whether two signatures are of one edge: the same midpoint, and the same two ends in either order.

    In either order because a recorded signature is moved with its sketch (see
    'shape_envelope.moved_annotations'), and a turn can put its ends the other
    way round from how 'signature' would order them now. Each end's quarter
    point goes with it, and is compared too where both say it: a signature of
    three points, recorded before there were quarter points, says none.
    """
    if len(signature) not in (3, 5) or len(other) not in (3, 5) or not _near(signature[0], other[0]):
        return False
    quarters = len(signature) == 5 and len(other) == 5
    a, b = signature[1], signature[2]
    c, d = other[1], other[2]
    if _near(a, c) and _near(b, d):
        if not quarters or (_near(signature[3], other[3]) and _near(signature[4], other[4])):
            return True
    if _near(a, d) and _near(b, c):
        if not quarters or (_near(signature[3], other[4]) and _near(signature[4], other[3])):
            return True
    return False


def _bounds(edge):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(edge, box)
    box.Enlarge(TOLERANCE)
    return box.Get()


def _on(points, edge):
    """Whether every one of 'points' lies on 'edge', within TOLERANCE."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt

    for point in points:
        vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*point)).Vertex()
        distance = BRepExtrema_DistShapeShape(vertex, edge)
        if not distance.IsDone() or distance.Value() > TOLERANCE:
            return False
    return True


def section(shape, sources):
    """The KEY section of 'shape': each weight, and the signatures of the edges of 'shape' drawn at it.

    'sources' is '[(weight, [edge, ...]), ...]': the edges as the drawing
    stated them, each with the weight it stated, in millimetres. An edge of
    'shape' is drawn at a source's weight when it is that source edge -- its
    signature is the source's -- or a piece of it, which is what a reader that
    joins and splits curves makes of one: its ends and three points between
    them then lie on the source. Its ends too, or a longer edge would take the
    weight of a shorter one lying along it. An edge on no source is left out,
    and so is a shape no source weighs: an empty list.
    """
    weighed = assign(shape, sources)
    return [{"weight": weight, "edges": weighed[weight]} for weight in sorted(weighed)]


def assign(shape, sources):
    """Which edges of 'shape' each of 'sources' drew: '{value: [signature, ...]}'.

    'sources' is '[(value, [edge, ...]), ...]', each value what the drawing
    stated of those edges - a line weight here, the layer they are on in
    'edge_layers'. An edge of 'shape' takes a source's value when it is that
    source edge, or a piece of it (see 'section'); one on no source is left out.
    """
    known = _Edges()
    candidates = []
    for value, edges in sources:
        for edge in edges:
            known.add(signature(edge), value)
            candidates.append((_bounds(edge), edge, value))
    assigned = collections.defaultdict(list)
    if not candidates:
        return assigned

    for edge in edges_of(shape):
        mark = signature(edge)
        value = known.find(mark)
        if value is None:
            along = _along(edge)
            for (x0, y0, z0, x1, y1, z1), source, source_value in candidates:
                if all(x0 <= x <= x1 and y0 <= y <= y1 and z0 <= z <= z1 for x, y, z in along) and _on(along, source):
                    value = source_value
                    break
        if value is not None:
            assigned[value].append(mark)
    return assigned


def of_metadata(metadata):
    """The weights 'metadata' records, as 'weight_of(edge)'; None when it records none."""
    return lookup(metadata, KEY, "weight", float)


def lookup(metadata, key, field, convert=lambda value: value):
    """What 'metadata[key]' records of each edge, as 'value_of(edge)'; None when it records nothing.

    The section is '[{field: <value>, "edges": [signature, ...]}, ...]', as
    'section' writes it for weights and 'edge_layers.section' for layers.
    """
    recorded = metadata.get(key) if isinstance(metadata, dict) else None
    if not recorded:
        return None
    known = _Edges()
    for entry in recorded:
        for mark in entry.get("edges") or ():
            known.add(mark, convert(entry[field]))

    def value_of(edge):
        return known.find(signature(edge))

    return value_of


def _compound(shapes):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    compound = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(compound)
    for shape in shapes:
        builder.Add(compound, shape)
    return compound


def split(shape, weight_of, by_edge=True):
    """'shape' split by the weight its edges are drawn at, as '[(weight, shape), ...]'.

    The weight is None for the part of it no weight was stated for. A shape
    drawn at one weight is handed back whole.

    'by_edge' splits it edge by edge, which is what the exact hidden-line
    projection draws faithfully: it draws a free edge as it draws the edge of a
    face. The polygonal one draws an edge from the triangulation of a face it
    bounds, so for it the shape is split face by face -- each face at the weight
    most of its edges are drawn at -- and the edges no face has, edge by edge.
    """
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    groups = {}
    if by_edge:
        for edge in edges_of(shape):
            groups.setdefault(weight_of(edge), []).append(edge)
    else:
        faces = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, TopAbs_ShapeEnum.TopAbs_FACE, faces)
        bounding = TopTools_IndexedMapOfShape()
        for index in range(1, faces.Extent() + 1):
            face = TopoDS.Face_s(faces.FindKey(index))  # pyright: ignore[reportAttributeAccessIssue]
            TopExp.MapShapes_s(face, TopAbs_ShapeEnum.TopAbs_EDGE, bounding)
            weights = collections.Counter(weight_of(edge) for edge in edges_of(face))
            # The most common, and of two as common the heavier: a face is one
            # outline, and the weight it is drawn at is the one it mostly is.
            weight = max(weights.items(), key=lambda item: (item[1], -1 if item[0] is None else item[0]))[0]
            groups.setdefault(weight, []).append(face)
        for edge in edges_of(shape):
            if not bounding.Contains(edge):
                groups.setdefault(weight_of(edge), []).append(edge)
    if len(groups) <= 1:
        return [(next(iter(groups), None), shape)]
    # The unweighted first, then lightest to heaviest: the order the layers are
    # written in, so it is the same however the edges were explored.
    ordered = sorted(groups.items(), key=lambda item: (item[0] is not None, item[0] or 0.0))
    return [(weight, _compound(shapes)) for weight, shapes in ordered]
