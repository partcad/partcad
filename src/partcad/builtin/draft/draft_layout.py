#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Where everything on '//builtin/draft''s drawing sheet goes, and what it says.

Which views a drawing has and how they are arranged (third angle, or first),
the largest ISO 5455 scale they fit the sheet at, where the holes are, where
each dimension goes and what it reads, and what the title block says. It
answers with a 'draft_sheet.Sheet' - lines, circles, arcs, filled arrowheads
and stroked text in millimetres of paper - which 'render_draft' writes as an
SVG, a PDF, a PNG or a DXF.

The layout is the half of the CADCraft package's 'render_sheet.py' that was
PartCAD's own (partcad/partcad-cadcraft, Apache License 2.0, as this file is):
the views, the arrangement, the scale, the holes, the dimensions and the title
block were worked out there in Python and handed to CADCraft's command line to
draw. Here they are drawn by PartCAD, with what '//builtin/render' draws with:
the views by its hidden-line projection ('projection', in the wrappers - the
exact algorithm where 'reproducible' asks for it, the polygonal one otherwise),
and every letter in 'stroke_text', so that the sheet is the same bytes on every
machine that draws the same lines and needs no font. See
docs/design/export-and-render.md, 6.1.

What is dimensioned is what CADCraft dimensioned: the overall width and height
of the front view and the depth across the side view, and the diameter of each
size of whole circle seen end on - holes, shafts and bosses - once per drawing.
The numbers are the model's, measured on its exact surfaces, not read off the
picture: a curved silhouette drawn by the polygonal projection is a chain of
chords, and a dimension is not.
"""

import math
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import draft_sheet
import projection
import stroke_text

# ISO 216 A-series, as (long side, short side) in millimetres.
PAGES = {
    "a0": (1189.0, 841.0),
    "a1": (841.0, 594.0),
    "a2": (594.0, 420.0),
    "a3": (420.0, 297.0),
    "a4": (297.0, 210.0),
}
# A part and a sketch on A3 and an assembly on A2 unless 'page' says otherwise;
# landscape, except A4, which ISO 5457 holds upright.
DEFAULT_PAGES = {"part": "a3", "assembly": "a2", "sketch": "a3"}

# ISO 5457: the frame is 20 mm in from the edge the sheet is filed by and 10 mm
# from the others. The title block sits in its bottom right corner.
FILING_MARGIN = 20.0
MARGIN = 10.0
TITLE_BLOCK = (180.0, 40.0)
# The height of the title block's labels, its smallest lettering: the smallest
# letters on the sheet, and the height of the credit line under the frame.
LABEL_HEIGHT = 1.8

# ISO 5455's scales, largest first: the first the views fit the sheet at is the
# one used.
SCALES = (50, 20, 10, 5, 2, 1, 1 / 2, 1 / 5, 1 / 10, 1 / 20, 1 / 50, 1 / 100, 1 / 200, 1 / 500, 1 / 1000)

# Paper millimetres: between neighbouring views, around the whole of them, and
# from an edge to the dimension line measuring it - whose text, above the line,
# needs about as much again.
GAP = 25.0
CLEARANCE = 8.0
DIMENSION_OFFSET = 10.0
DIMENSION_TEXT = 6.0

# How a dimension is drawn, in paper millimetres (ISO 129-1, ISO 3098): the
# figures' cap height, the closed arrowhead's length and its half angle, how
# far an extension line stops short of the object and runs past the dimension
# line, how far a figure stands off its line, and how long a hole's leader is
# before it turns.
TEXT_HEIGHT = 3.5
ARROW_LENGTH = 2.5
ARROW_HALF_ANGLE = 15.0
EXTENSION_GAP = 1.0
EXTENSION_BEYOND = 2.0
TEXT_GAP = 1.0
LEADER = 7.0
# How far a centre mark runs past its circle.
CENTRE_OVERSHOOT = 2.0

# The views of a solid: (looking towards, up) for each, and the isometric one.
VIEWS = {
    "front": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "top": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    "right": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "iso": ((1.0, -1.0, 1.0), (0.0, 0.0, 1.0)),
}
# Where the camera stands, along each view's direction. Only the direction
# matters to a parallel projection; this is how far away it is said to be.
CAMERA_DISTANCE = 1000.0
LOOK_AT = (0.0, 0.0, 0.0)
ANGLES = ("first", "third")

# Holes are dimensioned once per size; this many diameters at most, so that a
# perforated plate is not buried under its own dimensions.
MAX_HOLE_DIMENSIONS = 12

# The sign a diameter is written with (ISO 129-1).
DIAMETER = "⌀"

# Two lengths closer than this, in millimetres, are one length: what makes two
# circles one size, two rims one hole, and one circle's arcs one circle. A
# nanometre, far under anything a drawing shows and far over what the kernel's
# arithmetic leaves in the last digits.
SAME = 1e-6
# Two directions whose cosine is this close to one are one direction.
PARALLEL = 1e-9


def _quantum(value):
    """A length as a key: the same key for two lengths 'SAME' apart, near enough."""
    return round(value / SAME)


# --------------------------------------------------------------------------- #
# Parameters                                                                  #
# --------------------------------------------------------------------------- #


YES = ("true", "yes", "on", "1")
NO = ("false", "no", "off", "0", "")


def flag(value, default, name="the parameter"):
    """A yes-or-no parameter, read as PartCAD reads its own: "false" from a caller that is not YAML is false.

    What is neither - 'iso: nonsense', a list - is refused, by name: it used
    to be read as false, and the isometric view left out without a word.
    """
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in YES + NO:
        return value.strip().lower() in YES
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    raise ValueError("%s is %r; it is true or false" % (name, value))


def kind_of(request):
    """What is drawn: a part, an assembly (a scene is drawn as one) or a sketch."""
    kind = request.get("shape_kind") or "part"
    return {"scene": "assembly"}.get(kind, kind)


def page_of(request):
    """The page as (name, width, height, landscape), width and height as the sheet is laid out."""
    page = request.get("page")
    page = DEFAULT_PAGES.get(kind_of(request), "a3") if page in (None, "") else str(page).strip().lower()
    if page not in PAGES:
        raise ValueError(
            "'page' is %r; the sheets are ISO %s" % (request.get("page"), ", ".join(p.upper() for p in PAGES))
        )
    orientation = request.get("orientation")
    if orientation in (None, ""):
        landscape = page != "a4"
    else:
        orientation = str(orientation).strip().lower()
        if orientation not in ("landscape", "portrait"):
            raise ValueError("'orientation' is %r; it is landscape or portrait" % request.get("orientation"))
        landscape = orientation == "landscape"
    long_side, short_side = PAGES[page]
    width, height = (long_side, short_side) if landscape else (short_side, long_side)
    return page, width, height, landscape


def scale_of(value):
    """A scale as a factor, paper over model: 2, 0.5, "1:2", "2:1"; None to fit the sheet."""
    if value in (None, ""):
        return None
    if isinstance(value, str) and ":" in value:
        paper, model = value.split(":", 1)
        try:
            factor = float(paper) / float(model)
        except (ValueError, ZeroDivisionError):
            raise ValueError("'scale' is %r; give a number (2 for 2:1) or 'paper:model' text" % (value,))
    else:
        try:
            factor = float(value)
        except (TypeError, ValueError):
            raise ValueError("'scale' is %r; give a number (2 for 2:1) or 'paper:model' text" % (value,))
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError("'scale' is %r; a scale is a finite number above nought" % (value,))
    return factor


def scale_text(factor):
    """'2:1', '1:5': a factor as a drawing writes it."""
    if factor >= 1:
        return "%g:1" % round(factor, 6)
    return "1:%g" % round(1 / factor, 6)


def angle_of(request):
    """Third angle or first: where the top and side views go.

    'angle' says it. 'projection' says it too when it says 'first' or 'third',
    which is the word draftwright, SolidCraft and CADCraft read it under, so
    that a package that configures its drawings once gets the same layout from
    any of them; here 'projection' is otherwise what it is in '//builtin/render',
    the hidden-line algorithm ('exact_of').
    """
    value = request.get("angle")
    if value in (None, ""):
        said = request.get(projection.PROJECTION_KEY)
        value = said if isinstance(said, str) and said.strip().lower() in ANGLES else "third"
    value = str(value).strip().lower()
    if value not in ANGLES:
        raise ValueError("'angle' is %r; it is one of %s" % (request.get("angle"), ", ".join(ANGLES)))
    return value


def exact_of(request):
    """Whether the views go through the exact hidden-line algorithm rather than the polygonal one.

    As '//builtin/render' decides it ('render_svg.exact_projection'): what
    'projection' says - 'exact' or 'polygonal' - and where it says neither,
    'reproducible': a sheet that has to be the same bytes on every machine is
    projected from the surfaces, and one that does not, from a triangulation of
    them, which is seconds rather than minutes on an assembly.
    """
    said = request.get(projection.PROJECTION_KEY)
    if isinstance(said, str) and said.strip().lower() in projection.PROJECTIONS:
        return said.strip().lower() == "exact"
    if said not in (None, "") and not (isinstance(said, str) and said.strip().lower() in ANGLES):
        raise ValueError(
            "'projection' is %r; it is %s - the hidden-line algorithm - or %s - the angle the views are laid out in"
            % (said, " or ".join(projection.PROJECTIONS), " or ".join(ANGLES))
        )
    return flag(request.get("reproducible"), False, "'reproducible'")


def number_text(value):
    """A length as a drawing writes it: millimetres, to a thousandth at most, no trailing zeros.

    A thousandth, the precision every number of the sheet is written to: to two
    places, a 12.125 mm part was dimensioned "12.12".
    """
    text = ("%.3f" % float(value)).rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


# --------------------------------------------------------------------------- #
# The views                                                                   #
# --------------------------------------------------------------------------- #


class View:
    """One view: its lines in its own plane's coordinates, the whole circles it sees end on, and where it goes.

    'visible' and 'hidden' are 'draft_sheet' primitives; 'circles' are
    '((x, y), radius)', in the same coordinates. 'dx' and 'dy' move the view
    to where the arrangement puts it, in model millimetres.
    """

    def __init__(self, name, visible, hidden, circles):
        self.name = name
        self.visible = list(visible)
        self.hidden = list(hidden)
        self.circles = list(circles)
        self.dx = 0.0
        self.dy = 0.0
        self._box = draft_sheet.bounds(self.visible + self.hidden)

    def box(self):
        """(x0, y0, x1, y1) of the view where it is drawn."""
        x0, y0, x1, y1 = self._box
        return x0 + self.dx, y0 + self.dy, x1 + self.dx, y1 + self.dy

    @property
    def width(self):
        x0, _, x1, _ = self.box()
        return x1 - x0

    @property
    def height(self):
        _, y0, _, y1 = self.box()
        return y1 - y0

    def move_to(self, x, y):
        """Put the view's lower left corner at (x, y)."""
        x0, y0, _, _ = self.box()
        self.dx += x - x0
        self.dy += y - y0


def whole_circles(shape):
    """Every whole circle of 'shape', as '(centre, axis, radius)': centre and axis 3D tuples, the axis's sign settled.

    A circle is whole when its edges go all the way round it: one edge, or the
    two halves a STEP file often splits a hole's rim into. An arc that does not
    close - a fillet, half a hole cut by the edge of the part - is no circle to
    dimension. Each edge is counted once, however many faces share it.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    edges = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, edges)
    found = {}
    order = []
    for index in range(1, edges.Extent() + 1):
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edges.FindKey(index)))  # pyright: ignore[reportAttributeAccessIssue]
        if curve.GetType() != GeomAbs_Circle:
            continue
        circle = curve.Circle()
        location, direction, radius = circle.Location(), circle.Axis().Direction(), circle.Radius()
        axis = (direction.X(), direction.Y(), direction.Z())
        # One axis for a circle whichever way its edge runs round it.
        for component in axis:
            if abs(component) > 1e-12:
                if component < 0:
                    axis = tuple(-c for c in axis)
                break
        centre = (location.X(), location.Y(), location.Z())
        key = tuple(_quantum(value) for value in centre + axis) + (_quantum(radius),)
        if key not in found:
            found[key] = [centre, axis, radius, 0.0]
            order.append(key)
        found[key][3] += abs(curve.LastParameter() - curve.FirstParameter())
    return [tuple(found[key][:3]) for key in order if found[key][3] >= 2 * math.pi * (1 - 1e-9)]


def cylinders(shape):
    """The whole cylinders of 'shape' - its holes, shafts and bosses - as '(point, axis, radius, line)'.

    A size is a cylindrical surface that goes all the way round, and not every
    circle that closes: a fillet's tangent ring on a filleted cylinder's top
    is no size (a filleted R10 cylinder was dimensioned "⌀16", for its fillet),
    nor is a fillet along a box's edge, a quarter of a cylinder, nor half a
    hole cut by the part's edge. The faces of one cylinder - the halves a STEP
    file splits a hole into - count together, and a hole whose rims are
    ellipses, bored at an angle, is a hole all the same. 'point' is where its
    axis passes nearest the origin, and 'line' says which cylinder it is - its
    axis and its radius - so that holes are counted and not faces.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    faces = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_FACE, faces)
    found = {}
    order = []
    for index in range(1, faces.Extent() + 1):
        face = TopoDS.Face_s(faces.FindKey(index))  # pyright: ignore[reportAttributeAccessIssue]
        surface = BRepAdaptor_Surface(face)
        if surface.GetType() != GeomAbs_Cylinder:
            continue
        cylinder = surface.Cylinder()
        location, direction, radius = cylinder.Location(), cylinder.Axis().Direction(), cylinder.Radius()
        axis = _settled((direction.X(), direction.Y(), direction.Z()))
        p = (location.X(), location.Y(), location.Z())
        foot = tuple(p[i] - _dot(p, axis) * axis[i] for i in range(3))
        line = tuple(_quantum(value) for value in foot + axis) + (_quantum(radius),)
        umin, umax, _vmin, _vmax = BRepTools.UVBounds_s(face)
        if line not in found:
            found[line] = [foot, axis, radius, line, 0.0]
            order.append(line)
        found[line][4] += abs(umax - umin)
    return [tuple(found[line][:4]) for line in order if found[line][4] >= 2 * math.pi * (1 - 1e-9)]


def _settled(axis):
    """One direction for an axis whichever way its edge runs round it: its first component that is not nought, positive."""
    for component in axis:
        if abs(component) > 1e-12:
            return tuple(-c for c in axis) if component < 0 else tuple(axis)
    return tuple(axis)


def _dot(a, b):
    return sum(a[axis] * b[axis] for axis in range(3))


def project_view(shape, name, exact, hidden_lines, circles):
    """The view 'name' of 'shape' (an OCCT shape), and the circles of 'circles' it sees end on, where it sees them.

    'circles' are 'cylinders': a view keeps those whose axis is its own
    direction, as '((x, y), radius, line)', where their axis meets the paper.
    """
    direction, up = VIEWS[name]
    origin = tuple(CAMERA_DISTANCE * d for d in direction)
    hidden_too = hidden_lines and name != "iso"
    visible, hidden = projection.visible_and_hidden(shape, origin, up, LOOK_AT, exact, hidden=hidden_too)
    seen = []
    if name != "iso":
        # The model's circles, where the projection puts them: along the view's
        # own right and up, from where it puts the point looked at.
        right, upward = projection.camera_axes(origin, up, LOOK_AT)
        offset = projection.picture_offset(origin, up, LOOK_AT, exact)
        norm = math.sqrt(_dot(direction, direction))
        along = tuple(d / norm for d in direction)
        keys = set()
        for centre, axis, radius, line in circles:
            if abs(abs(_dot(axis, along)) - 1.0) > PARALLEL:
                continue
            x = _dot(centre, right) + offset[0]
            y = _dot(centre, upward) + offset[1]
            key = (_quantum(x), _quantum(y), _quantum(radius))
            if key in keys:
                # The rim at the other end of the same hole.
                continue
            keys.add(key)
            seen.append(((x, y), radius, line))
    shown = draft_sheet.primitives(visible)
    return View(name, shown, without_coincident(draft_sheet.primitives(hidden), shown), seen)


# The planes a sketch drawn in one of the world's own is laid on the sheet by:
# its normal's axis, and the sheet's right and up in it - XY seen from above,
# XZ from the front, YZ from the right, as the views of a solid see them.
WORLD_PLANES = {
    2: ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    1: ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    0: ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
}


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(v):
    length = math.sqrt(_dot(v, v))
    return tuple(c / length for c in v) if length > 0 else v


def _signed(v):
    """'v' turned, if need be, so that its largest component is positive: one answer for a line either way round."""
    largest = max(range(3), key=lambda i: (abs(v[i]), -i))
    return tuple(-c for c in v) if v[largest] < 0 else tuple(v)


def _edge_points(shape):
    """Points along every edge of 'shape', where they are, and its straight edges as '(length, direction)'."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    edges = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, edges)
    points, straight = [], []
    for index in range(1, edges.Extent() + 1):
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edges.FindKey(index)))  # pyright: ignore[reportAttributeAccessIssue]
        first, last = curve.FirstParameter(), curve.LastParameter()
        ends = []
        for step in range(9):
            p = curve.Value(first + (last - first) * step / 8)
            ends.append((p.X(), p.Y(), p.Z()))
        points += ends
        if curve.GetType() == GeomAbs_Line:
            vector = tuple(ends[-1][i] - ends[0][i] for i in range(3))
            straight.append((math.sqrt(_dot(vector, vector)), vector))
    return points, straight


def sketch_frame(shape):
    """How a sketch is laid on the sheet: '(transformation, line)' - the OCCT transformation, None for as it is.

    Drawn looking along the normal of the plane it lies in, whatever plane, at
    its true size, and along its own axes: a sketch in one of the world's planes
    that has a straight edge along one of that plane's axes, or none at all, on
    that plane's axes (WORLD_PLANES); any other with its longest straight edge
    running across the sheet, left to right - with no straight edge, the
    world's X as it lies in the plane - and the side of it that is more nearly
    up, up. 'line' is a sketch that is one straight line, or several
    on one: laid along the sheet's X from its one end, and drawn as the one view
    of its length. A sketch in no plane is no sketch to draw.
    """
    import numpy
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf

    points, straight = _edge_points(shape)
    if not points:
        raise ValueError("there is nothing to draw: the sketch has no edges")
    array = numpy.array(points, dtype=float)
    centroid = array.mean(axis=0)
    _, _, axes = numpy.linalg.svd(array - centroid, full_matrices=False)
    size = max(float(numpy.ptp(array, axis=0).max()), 1.0)
    tolerance = max(SAME, 1e-7 * size)
    along = tuple(float(c) for c in axes[0])
    off_line = array - centroid - numpy.outer((array - centroid) @ numpy.array(along), numpy.array(along))
    if float(numpy.linalg.norm(off_line, axis=1).max()) <= tolerance:
        x = _signed(along)
        up = (0.0, 0.0, 1.0) if abs(x[2]) < 0.9 else (0.0, 1.0, 0.0)
        y = _unit(tuple(up[i] - _dot(up, x) * x[i] for i in range(3)))
        start = min(points, key=lambda p: _dot(p, x))
        system = gp_Ax3(gp_Pnt(*start), gp_Dir(*_cross(x, y)), gp_Dir(*x))
        transformation = gp_Trsf()
        transformation.SetTransformation(system)
        return transformation, True
    normal = tuple(float(c) for c in axes[2])
    if float(numpy.abs((array - centroid) @ numpy.array(normal)).max()) > tolerance:
        raise ValueError("this sketch does not lie in one plane, so it cannot be drawn as one view")
    world = max(range(3), key=lambda i: abs(normal[i]))
    square = abs(abs(normal[world]) - 1.0) <= 1e-9 and (
        not straight
        or any(
            abs(abs(_dot(_unit(vector), axis)) - 1.0) <= 1e-9
            for _length, vector in straight
            for axis in WORLD_PLANES[world]
        )
    )
    if square:
        # In one of the world's planes, and square to its axes - an edge along
        # one of them, or no straight edge at all: on those axes.
        x, y = WORLD_PLANES[world]
        if world == 2:
            # In XY already, or under it: drawn as it is, as it was drawn.
            return None, False
    else:
        if straight:
            longest = max(straight, key=lambda item: item[0])[1]
        else:
            longest = (1.0, 0.0, 0.0) if abs(normal[0]) < 0.9 else (0.0, 1.0, 0.0)
        x = _signed(_unit(tuple(longest[i] - _dot(longest, normal) * normal[i] for i in range(3))))
        y = _unit(_cross(normal, x))
        if y[2] < -1e-9 or (abs(y[2]) <= 1e-9 and (y[1] < -1e-9 or (abs(y[1]) <= 1e-9 and y[0] < 0))):
            y = tuple(-c for c in y)
    system = gp_Ax3(gp_Pnt(*(float(c) for c in centroid)), gp_Dir(*_cross(x, y)), gp_Dir(*x))
    transformation = gp_Trsf()
    transformation.SetTransformation(system)
    return transformation, False


def sketch_view(shape):
    """A sketch as the one view it is: its own edges, exactly, laid in XY - no projection, and nothing hidden.

    Answers '(view, laid, line)': the view, the sketch laid in XY, and whether it is a line ('sketch_frame').
    """
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    import build123d as b3d

    transformation, line = sketch_frame(shape)
    if transformation is not None:
        shape = BRepBuilderAPI_Transform(shape, transformation, True).Shape()
    edges = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, edges)
    found = [
        b3d.Edge(TopoDS.Edge_s(edges.FindKey(index)))  # pyright: ignore[reportAttributeAccessIssue]
        for index in range(1, edges.Extent() + 1)
    ]
    if not found:
        raise ValueError("there is nothing to draw: the sketch has no edges")
    keys, seen = set(), []
    for centre, axis, radius in whole_circles(shape):
        if abs(axis[2]) <= 0.5:
            continue
        key = (_quantum(centre[0]), _quantum(centre[1]), _quantum(radius))
        if key not in keys:
            keys.add(key)
            # Each circle of a sketch is a hole of its own.
            seen.append(((centre[0], centre[1]), radius, key))
    return View("front", draft_sheet.primitives(found), [], seen), shape, line


def views_of(request, exact):
    """The views to draw, by name - a solid's four, or a sketch as the one it is - the overall sizes, and the holes.

    The sizes are '(width, height, depth)' as the model measures them: across
    the front view, up it, and across the side view - no depth for a sketch, and
    no height either for a sketch that is a line. The holes are the 'cylinders'
    of a solid, every whole circle of a sketch: '(diameter, line)' each.
    """
    shape = request["wrapped"]
    if kind_of(request) == "sketch":
        view, laid, line = sketch_view(shape)
        x0, y0, _, x1, y1, _ = projection.optimal_box(laid)
        holes = [(2 * radius, key) for _centre, radius, key in view.circles]
        return {"front": view}, (x1 - x0, None if line else y1 - y0, None), holes
    hidden_lines = flag(request.get("hidden_lines"), True, "'hidden_lines'")
    circles = cylinders(shape)
    names = [name for name in VIEWS if name != "iso" or flag(request.get("iso"), True, "'iso'")]
    views = {name: project_view(shape, name, exact, hidden_lines, circles) for name in names}
    if not views["front"].visible and not views["front"].hidden:
        raise ValueError("there is nothing to draw: the object has no edges")
    x0, y0, z0, x1, y1, z1 = projection.optimal_box(shape)
    holes = [(2 * radius, line) for _centre, _axis, radius, line in circles]
    return views, (x1 - x0, z1 - z0, y1 - y0), holes


def without_coincident(hidden, visible):
    """The hidden primitives less what lies on a visible one: where both are, the line is drawn once, as seen.

    The exact projection hands back a through hole's far rim as hidden, on the
    very circle its near rim is drawn as - a Visible CIRCLE and a Hidden one on
    top of it, in the DXF as in the picture. So is any edge straight behind a
    seen one. A hidden circle or arc on a visible circle, an arc or an ellipse
    that is a visible one, and the pieces of a hidden polyline that are pieces
    of a visible one, are left out; what is left of a polyline is kept, in runs.
    """

    def point(p):
        return (_quantum(p[0]), _quantum(p[1]))

    def segment(a, b):
        return tuple(sorted((point(a), point(b))))

    circles, arcs, ellipses, segments = set(), set(), set(), set()
    for item in visible:
        if item[0] == "circle":
            circles.add((point(item[1]), _quantum(item[2])))
        elif item[0] == "arc":
            arcs.add((point(item[1]), _quantum(item[2]), _quantum(item[3] % 360.0), _quantum(item[4] % 360.0)))
        elif item[0] == "ellipse":
            ellipses.add((point(item[1]), point(item[2]), _quantum(item[3]), _quantum(item[4]), _quantum(item[5])))
        elif item[0] == "polyline":
            points = list(item[1]) + ([item[1][0]] if item[2] else [])
            segments.update(segment(a, b) for a, b in zip(points, points[1:]))
    kept = []
    for item in hidden:
        if item[0] == "circle":
            if (point(item[1]), _quantum(item[2])) not in circles:
                kept.append(item)
        elif item[0] == "arc":
            key = (point(item[1]), _quantum(item[2]))
            if key not in circles and key + (_quantum(item[3] % 360.0), _quantum(item[4] % 360.0)) not in arcs:
                kept.append(item)
        elif item[0] == "ellipse":
            key = (point(item[1]), point(item[2]), _quantum(item[3]), _quantum(item[4]), _quantum(item[5]))
            if key not in ellipses:
                kept.append(item)
        elif item[0] == "polyline":
            points = list(item[1]) + ([item[1][0]] if item[2] else [])
            pairs = list(zip(points, points[1:]))
            if not any(segment(a, b) in segments for a, b in pairs):
                kept.append(item)
                continue
            run = []
            for a, b in pairs:
                if segment(a, b) in segments:
                    if len(run) > 1:
                        kept.append(("polyline", run, False))
                    run = []
                    continue
                if not run:
                    run = [a]
                run.append(b)
            if len(run) > 1:
                kept.append(("polyline", run, False))
        else:
            kept.append(item)
    return kept


def arrange(views, angle, factor):
    """Place the views in model space for a drawing at 'factor', and return their (x0, y0, x1, y1).

    Four cells, a row and a column for the front view's: the top view in its
    column, the side view in its row, and the isometric view in the corner left
    over. Third angle puts the top view above the front and the right view to
    its right; first angle puts them below and to the left. The views next to
    the front one are aligned on it, as projection lines would carry them.
    """
    gap = GAP / factor
    front = views["front"]
    if len(views) == 1:
        front.move_to(0.0, 0.0)
        return front.box()
    top, side, iso = views["top"], views["right"], views.get("iso")
    side_width = max(side.width, iso.width if iso else 0.0)
    top_height = max(top.height, iso.height if iso else 0.0)
    if angle == "third":
        front.move_to(0.0, 0.0)
        top.move_to(0.0, front.height + gap)
        side.move_to(front.width + gap, 0.0)
        if iso:
            iso.move_to(front.width + gap, front.height + gap)
    else:
        front.move_to(side_width + gap, top_height + gap)
        top.move_to(side_width + gap, top_height - top.height)
        side.move_to(side_width - side.width, top_height + gap)
        if iso:
            iso.move_to(side_width - iso.width, top_height - iso.height)
    boxes = [view.box() for view in views.values()]
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def room(views, angle, factor):
    """The paper the views take at 'factor', as (width, height): theirs, dimensions on one side, and a margin."""
    x0, y0, x1, y1 = arrange(views, angle, factor)
    extra = DIMENSION_OFFSET + DIMENSION_TEXT + 2 * CLEARANCE
    return (x1 - x0) * factor + extra, (y1 - y0) * factor + extra


def fitting_scale(views, angle, area):
    """The largest ISO 5455 scale the views fit 'area' (width, height on paper) at, and whether any does."""
    for factor in SCALES:
        width, height = room(views, angle, factor)
        if width <= area[0] and height <= area[1]:
            return factor, True
    return SCALES[-1], False


# --------------------------------------------------------------------------- #
# The sheet                                                                   #
# --------------------------------------------------------------------------- #


def _arrow(sheet, tip, towards, length=ARROW_LENGTH):
    """A closed, filled arrowhead with its point at 'tip', pointing along 'towards', 'length' long."""
    sheet.fill(draft_sheet.DIMENSIONS, _arrowhead(tip, towards, length))


def _arrowhead(tip, towards, length=ARROW_LENGTH):
    norm = math.hypot(*towards) or 1.0
    towards = (towards[0] / norm, towards[1] / norm)
    back = (tip[0] - towards[0] * length, tip[1] - towards[1] * length)
    spread = length * math.tan(math.radians(ARROW_HALF_ANGLE))
    across = (-towards[1] * spread, towards[0] * spread)
    return [tip, (back[0] + across[0], back[1] + across[1]), (back[0] - across[0], back[1] - across[1])]


def arrow_length(radius):
    """The arrowhead a hole's leader ends in: ARROW_LENGTH, or the hole's diameter on paper where that is less.

    A 1.6 mm hole - an 8 mm one at 1:5 - under a 2.5 mm arrowhead was drawn
    smaller than what points at it. Never under a millimetre, which is still an
    arrowhead.
    """
    return max(1.0, min(ARROW_LENGTH, 2 * radius))


# --------------------------------------------------------------------------- #
# What a figure may not be drawn over                                         #
# --------------------------------------------------------------------------- #

# How far apart, in paper millimetres, a figure and anything else drawn have
# to stay: the views' edges, the centre marks, the extension and dimension
# lines, the arrowheads and the leaders - its own included - and the other
# figures.
SLACK = 0.5
# How far apart two leaders end at the least, on paper, and how many degrees
# apart, seen from their centre, the leaders of a stepped hole's diameters run;
# and how near two centres are to be one (review P8).
TIPS_APART = ARROW_LENGTH
SPREAD = 25.0
CONCENTRIC = 0.05
# And how far apart two figures stay, which is more: figures next to each other
# with half a millimetre between them read as one.
SPACING = 2.0
# The side of the cells the room keeps what is drawn in, for looking it up.
CELL = 5.0
# How many pieces a circle is followed by, for knowing where it is.
RING = 48


def _ring(centre, radius, start, end):
    count = max(4, int(math.ceil(RING * (end - start) / 360.0)))
    points = [
        (
            centre[0] + radius * math.cos(math.radians(start + (end - start) * step / count)),
            centre[1] + radius * math.sin(math.radians(start + (end - start) * step / count)),
        )
        for step in range(count + 1)
    ]
    return list(zip(points, points[1:]))


def segments_of(item):
    """A sheet primitive, on paper, as the straight pieces it lies along: '[(a, b), ...]'."""
    kind = item[0]
    if kind == "polyline":
        points = list(item[1]) + ([item[1][0]] if item[2] and len(item[1]) > 2 else [])
        return list(zip(points, points[1:]))
    if kind == "fill":
        points = list(item[1]) + [item[1][0]]
        return list(zip(points, points[1:]))
    if kind == "circle":
        return _ring(item[1], item[2], 0.0, 360.0)
    if kind == "arc":
        return _ring(item[1], item[2], item[3], item[4])
    if kind == "ellipse":
        points = draft_sheet.ellipse_points(item, RING)
        return list(zip(points, points[1:]))
    if kind == "text":
        return [pair for line in item[1] for pair in zip(line, line[1:])]
    return []


class Room:
    """What is on the paper already, for knowing where a figure can go: every piece of every line, and the figures.

    The pieces are kept by the cells of a grid they cross, so that asking about
    a figure's box looks at what is near it and not at every edge of an
    assembly.
    """

    def __init__(self):
        self.cells = {}
        self.boxes = []
        self.count = 0
        # The leaders drawn, which another leader may not cross.
        self.leaders = []
        # Where each leader drawn ends - '(centre of its hole, tip)' - which no
        # other leader may end on (review P8).
        self.tips = []

    def _keys(self, x0, y0, x1, y1):
        for i in range(int(math.floor(x0 / CELL)), int(math.floor(x1 / CELL)) + 1):
            for j in range(int(math.floor(y0 / CELL)), int(math.floor(y1 / CELL)) + 1):
                yield i, j

    def add_segment(self, a, b):
        self.count += 1
        piece = (self.count, a, b)
        for key in self._keys(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])):
            self.cells.setdefault(key, []).append(piece)

    def add_item(self, item):
        for a, b in segments_of(item):
            self.add_segment(a, b)

    def add_box(self, box):
        self.boxes.append(box)

    def _near(self, x0, y0, x1, y1):
        seen = set()
        for key in self._keys(x0, y0, x1, y1):
            for piece in self.cells.get(key, ()):
                if piece[0] not in seen:
                    seen.add(piece[0])
                    yield piece[1], piece[2]

    def box_clear(self, box, slack=SLACK):
        """Whether 'box' - a figure's - keeps SPACING clear of every figure, and 'slack' of every line on the paper."""
        if any(_overlaps(box, other, SPACING) for other in self.boxes):
            return False
        grown = (box[0] - slack, box[1] - slack, box[2] + slack, box[3] + slack)
        return not any(_box_meets(box, a, b, slack) for a, b in self._near(*grown))

    def segment_clear(self, a, b, slack=SLACK):
        """Whether the segment a-b keeps 'slack' clear of every line on the paper: a shoulder, which runs along nothing."""
        x0, y0 = min(a[0], b[0]) - slack, min(a[1], b[1]) - slack
        x1, y1 = max(a[0], b[0]) + slack, max(a[1], b[1]) + slack
        return all(_segment_distance(a, b, c, d) >= slack for c, d in self._near(x0, y0, x1, y1))

    def crossings(self, a, b):
        """How many lines on the paper the segment a-b crosses."""
        x0, y0, x1, y1 = min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])
        return sum(1 for c, d in self._near(x0, y0, x1, y1) if _crosses(a, b, c, d))

    def boxes_met(self, a, b, slack=SLACK):
        """Whether the segment a-b enters a figure's box."""
        return any(_box_meets(box, a, b, slack) for box in self.boxes)


def _overlaps(box, other, slack=SLACK):
    return not (
        box[2] + slack <= other[0]
        or other[2] + slack <= box[0]
        or box[3] + slack <= other[1]
        or other[3] + slack <= box[1]
    )


def _near_segment(centre, radius, a, b):
    """Whether the segment a-b comes within 'radius' of 'centre'."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    span = dx * dx + dy * dy
    share = 0.0 if span <= 0 else max(0.0, min(1.0, ((centre[0] - a[0]) * dx + (centre[1] - a[1]) * dy) / span))
    return math.dist(centre, (a[0] + share * dx, a[1] + share * dy)) < radius


def _crosses(a, b, c, d):
    """Whether the segments a-b and c-d cross."""

    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    d1, d2, d3, d4 = side(c, d, a), side(c, d, b), side(a, b, c), side(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and 0 not in (d1, d2, d3, d4):
        return True
    return False


def _box_meets(box, a, b, slack=SLACK):
    """Whether the segment a-b enters 'box', grown by 'slack'."""
    x0, y0, x1, y1 = box[0] - slack, box[1] - slack, box[2] + slack, box[3] + slack
    if any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in (a, b)):
        return True
    corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    return any(_crosses(a, b, corners[i], corners[(i + 1) % 4]) for i in range(4))


def _segment_distance(a, b, c, d):
    """How far apart the segments a-b and c-d come: nought where they cross."""
    if _crosses(a, b, c, d):
        return 0.0

    def to_segment(p, q, r):
        dx, dy = r[0] - q[0], r[1] - q[1]
        span = dx * dx + dy * dy
        share = 0.0 if span <= 0 else max(0.0, min(1.0, ((p[0] - q[0]) * dx + (p[1] - q[1]) * dy) / span))
        return math.dist(p, (q[0] + share * dx, q[1] + share * dy))

    return min(to_segment(a, c, d), to_segment(b, c, d), to_segment(c, a, b), to_segment(d, a, b))


def _within(box, outer):
    return outer[0] <= box[0] and box[2] <= outer[2] and outer[1] <= box[1] and box[3] <= outer[3]


def text_box(origin, along, text, height=TEXT_HEIGHT):
    """The box the figures 'text' take, standing on 'origin' and running along 'along' (one of the axes)."""
    width = stroke_text.width(text) * height
    up = (-along[1], along[0])
    far = (origin[0] + along[0] * width + up[0] * height, origin[1] + along[1] * width + up[1] * height)
    return min(origin[0], far[0]), min(origin[1], far[1]), max(origin[0], far[0]), max(origin[1], far[1])


# --------------------------------------------------------------------------- #
# Linear dimensions                                                           #
# --------------------------------------------------------------------------- #

# How much further out a dimension line is tried, past DIMENSION_OFFSET, where
# its figures have no clear place at the first.
FURTHER = (0.0, 7.0, 14.0)


def linear_plan(value, start, end, offset, where="between"):
    """A linear dimension of 'value' between the paper points 'start' and 'end', its line 'offset' away, unmade.

    'offset' is a paper vector square to start-end: which side the dimension
    line is on, and how far. The figures stand above the line as it is read -
    from the bottom of the sheet, or from its right for an upright one (ISO
    129-1, method 1): 'between' the extension lines, or, where they do not fit
    there, outside them beside the dimension line, carried on under them -
    'after' its end or 'before' its start, as read. Where the arrowheads have
    no room between the extension lines they are drawn outside them, pointing
    in. Answers the lines, the arrowheads (tip, direction), the figures' origin
    and direction, and their box; None for a length of nought.
    """
    length = math.dist(start, end)
    if length <= 0:
        return None
    along = ((end[0] - start[0]) / length, (end[1] - start[1]) / length)
    distance = math.hypot(*offset)
    out = (offset[0] / distance, offset[1] / distance)
    a = (start[0] + offset[0], start[1] + offset[1])
    b = (end[0] + offset[0], end[1] + offset[1])
    text = number_text(value)
    lines = []
    for point, line_end in ((start, a), (end, b)):
        lines.append(
            (
                (point[0] + out[0] * EXTENSION_GAP, point[1] + out[1] * EXTENSION_GAP),
                (line_end[0] + out[0] * EXTENSION_BEYOND, line_end[1] + out[1] * EXTENSION_BEYOND),
            )
        )
    inside = length >= 2 * ARROW_LENGTH + 2 * TEXT_GAP
    reach = 0.0 if inside else ARROW_LENGTH + 2 * TEXT_GAP
    # As read: along the line left to right, or upwards; 'up' is the side of
    # the line the figures stand on.
    read, ra, rb = along, a, b
    if along[0] < -1e-9 or (abs(along[0]) <= 1e-9 and along[1] < 0):
        read, ra, rb = (-along[0], -along[1]), b, a
    up = (-read[1], read[0])
    width = stroke_text.width(text) * TEXT_HEIGHT
    if where == "between":
        middle = ((ra[0] + rb[0]) / 2, (ra[1] + rb[1]) / 2)
        origin = (
            middle[0] - read[0] * width / 2 + up[0] * TEXT_GAP,
            middle[1] - read[1] * width / 2 + up[1] * TEXT_GAP,
        )
        line_from, line_to = ra, rb
    elif where == "after":
        beyond = max(reach, TEXT_GAP) + EXTENSION_BEYOND
        origin = (rb[0] + read[0] * beyond + up[0] * TEXT_GAP, rb[1] + read[1] * beyond + up[1] * TEXT_GAP)
        line_from = ra
        line_to = (rb[0] + read[0] * (beyond + width + TEXT_GAP), rb[1] + read[1] * (beyond + width + TEXT_GAP))
    else:
        beyond = max(reach, TEXT_GAP) + EXTENSION_BEYOND + width
        origin = (ra[0] - read[0] * beyond + up[0] * TEXT_GAP, ra[1] - read[1] * beyond + up[1] * TEXT_GAP)
        line_from = (ra[0] - read[0] * (beyond + TEXT_GAP), ra[1] - read[1] * (beyond + TEXT_GAP))
        line_to = rb
    if inside:
        arrows = [(ra, (-read[0], -read[1])), (rb, read)]
    else:
        arrows = [(ra, read), (rb, (-read[0], -read[1]))]
        reached_from = (ra[0] - read[0] * reach, ra[1] - read[1] * reach)
        reached_to = (rb[0] + read[0] * reach, rb[1] + read[1] * reach)
        # The line runs from the outer arrowhead to the outer arrowhead, and on
        # under figures set beside it.
        if _dot2(line_from, read) > _dot2(reached_from, read):
            line_from = reached_from
        if _dot2(line_to, read) < _dot2(reached_to, read):
            line_to = reached_to
    lines.append((line_from, line_to))
    return {
        "text": text,
        "value": value,
        "lines": lines,
        "arrows": arrows,
        "origin": origin,
        "along": read,
        "box": text_box(origin, read, text),
        "fits": width + 2 * TEXT_GAP <= length,
    }


def _dot2(a, b):
    return a[0] * b[0] + a[1] * b[1]


def draw_linear(sheet, kind, plan):
    """Draw a planned linear dimension ('linear_plan') as one dimension group."""
    sheet.begin(kind, plan["text"], plan["value"])
    for a, b in plan["lines"]:
        sheet.line(draft_sheet.DIMENSIONS, a, b)
    for tip, towards in plan["arrows"]:
        _arrow(sheet, tip, towards)
    sheet.text(draft_sheet.DIMENSIONS, plan["text"], plan["origin"], TEXT_HEIGHT, plan["along"])
    sheet.end()


def plan_pieces(plan):
    """Every straight piece a planned linear dimension draws, its arrowheads' outlines included."""
    pieces = list(plan["lines"])
    for tip, towards in plan["arrows"]:
        head = _arrowhead(tip, towards)
        pieces += list(zip(head, head[1:] + head[:1]))
    return pieces


def place_linear(sheet, room, kind, value, start, end, offset, inside, warnings):
    """A linear dimension, where its figures stand clear of everything on the paper, drawn; answers its plan.

    Its figures go between the extension lines where they fit there, and
    otherwise outside them, beside the dimension line (ISO 129-1); where
    neither is clear, the dimension line is tried further out, FURTHER. Its
    own lines and arrowheads are as much in the way as anything else, and so
    are what was drawn before it; what it draws is added to 'room' for what is
    drawn after it. Where nothing is clear, the first place is taken and said.
    """
    distance = math.hypot(*offset)
    unit = (offset[0] / distance, offset[1] / distance)
    first = None
    for further in FURTHER:
        shifted = (unit[0] * (distance + further), unit[1] * (distance + further))
        probe = linear_plan(value, start, end, shifted)
        if probe is None:
            return None
        ways = ("between", "after", "before") if probe["fits"] else ("after", "before")
        for where in ways:
            plan = linear_plan(value, start, end, shifted, where)
            # Not None: 'probe' was made of the same points.
            assert plan is not None
            if first is None:
                first = plan
            if not _within(plan["box"], inside) or not room.box_clear(plan["box"]):
                continue
            # Nor may its own lines and arrowheads run into it, or into the
            # figures drawn before it.
            pieces = plan_pieces(plan)
            if any(_box_meets(plan["box"], a, b) for a, b in pieces) or any(room.boxes_met(a, b) for a, b in pieces):
                continue
            return _keep_linear(sheet, room, kind, plan)
    assert first is not None
    warnings.append(
        "the %s figure '%s' found no place clear of the drawing, and is drawn over it" % (kind, first["text"])
    )
    return _keep_linear(sheet, room, kind, first)


def _keep_linear(sheet, room, kind, plan):
    draw_linear(sheet, kind, plan)
    for a, b in plan_pieces(plan):
        room.add_segment(a, b)
    room.add_box(plan["box"])
    return plan


# --------------------------------------------------------------------------- #
# Diameters                                                                   #
# --------------------------------------------------------------------------- #

# The directions a hole's leader may leave it in, in degrees, in the order they
# are tried at each length: the diagonals first, up and to the right first, as
# CADCraft's always did, then steeper and shallower; and how far, in leader
# lengths.
LEADER_ANGLES = (45, 135, 315, 225, 60, 120, 300, 240, 30, 150, 330, 210, 75, 105, 285, 255, 82, 98, 278, 262)
LEADER_REACHES = tuple(range(1, 13))
# And, where none of those has a clear place, further out, to the frame (review
# M6): a crowded plate at a small scale has an empty sheet around it.
FURTHER_REACHES = (14, 16, 19, 22, 26, 30, 35, 41, 48, 56, 65, 76, 88)
# A column of figures beside a view, for the sizes that have no clear place by
# any of their holes: how far from the view it starts, how much further each
# try is, and how far apart its shoulders stand.
COLUMN_OFFSET = DIMENSION_OFFSET
COLUMN_FURTHER = 5.0
COLUMN_STEP = TEXT_HEIGHT + 2 * TEXT_GAP + SPACING


def leader(centre, radius, angle, reach, text):
    """Where a diameter's leader goes, leaving the circle at 'angle' degrees and 'reach' leaders long.

    '(tip, knee, shoulder, origin, box)': the arrow's tip on the rim, where the
    leader turns, the end of the shoulder the figures stand on - running the
    way the leader leans - their origin, and their box.
    """
    out = (math.cos(math.radians(angle)), math.sin(math.radians(angle)))
    tip = (centre[0] + radius * out[0], centre[1] + radius * out[1])
    knee = (tip[0] + LEADER * reach * out[0], tip[1] + LEADER * reach * out[1])
    return _shouldered(tip, knee, 1.0 if out[0] > 0 else -1.0, text)


def column_leader(centre, radius, knee, side, text):
    """A diameter set in a column: straight from its hole's rim to 'knee', the shoulder running 'side' (1 right, -1 left)."""
    dx, dy = knee[0] - centre[0], knee[1] - centre[1]
    length = math.hypot(dx, dy) or 1.0
    tip = (centre[0] + radius * dx / length, centre[1] + radius * dy / length)
    return _shouldered(tip, knee, side, text)


def _shouldered(tip, knee, sign, text):
    width = stroke_text.width(text) * TEXT_HEIGHT
    shoulder = (knee[0] + sign * (width + 2 * TEXT_GAP), knee[1])
    left = knee[0] + TEXT_GAP if sign > 0 else shoulder[0] + TEXT_GAP
    origin = (left, knee[1] + TEXT_GAP)
    return tip, knee, shoulder, origin, text_box(origin, (1.0, 0.0), text)


def figures_clear(geometry, room, inside) -> bool:
    """Whether a diameter's figures, and the shoulder they stand on, are clear: of every figure and every line, inside.

    What a figure is never placed over while the sheet has room (review M6).
    """
    _tip, knee, shoulder, _origin, box = geometry
    return _within(box, inside) and room.box_clear(box) and room.segment_clear(knee, shoulder)


def leader_broken(centre, radius, geometry, circles, room) -> int:
    """How many of a leader's rules 'geometry' breaks: into a figure, across another leader, past another hole.

    A leader may cross no figures and no other leader, and passes no other hole
    or its centre mark - neither its leg nor the shoulder its figures stand on;
    its own figures are 'figures_clear''s to ask. It ends on its own circle at a
    point no other leader ends on, and where its hole is one diameter of several
    about one centre - a stepped hole - along a ray of its own, spread round from
    theirs (review P8: a stepped hole's four leaders were fanned onto one point).
    Those other diameters are not holes it passes: it crosses their rims to
    reach its own.
    """
    tip, knee, shoulder, _origin, box = geometry
    broken = 0
    for a, b in ((tip, knee), (knee, shoulder)):
        if room.boxes_met(a, b):
            broken += 1
        if any(_crosses(a, b, c, d) for c, d in room.leaders):
            broken += 1
    for other, other_radius in circles:
        if math.dist(other, centre) < CONCENTRIC:
            continue
        # Its rim, and its centre mark's reach.
        for a, b in ((tip, knee), (knee, shoulder)):
            if _near_segment(other, other_radius + CENTRE_OVERSHOOT + SLACK, a, b):
                broken += 1
        if _overlaps(box, _circle_box(other, other_radius + CENTRE_OVERSHOOT)):
            broken += 1
    for other_centre, other_tip in room.tips:
        if math.dist(other_centre, centre) < CONCENTRIC:
            if _rays_apart(centre, tip, other_tip) < SPREAD:
                broken += 1
        elif math.dist(other_tip, tip) < TIPS_APART:
            broken += 1
    return broken


def _rays_apart(centre, one, other) -> float:
    """How many degrees apart 'one' and 'other' lie, seen from 'centre'."""
    a = math.atan2(one[1] - centre[1], one[0] - centre[0])
    b = math.atan2(other[1] - centre[1], other[0] - centre[0])
    return abs(math.degrees((a - b + math.pi) % (2 * math.pi) - math.pi))


def place_leader(centre, radius, text, circles, room, inside):
    """Where a hole's diameter goes, by its hole: '(angle, reach, score)', or None where no place is clear.

    Clear is 'figures_clear' and no rule of 'leader_broken' broken. Of the
    places that are clear within LEADER_REACHES, the one whose leader crosses
    fewest of the drawing's lines on its way out, then the shortest, then the
    first in LEADER_ANGLES; and where none is, the first clear one further out,
    to the frame (FURTHER_REACHES). 'score' is what it was chosen by, for
    choosing between holes of one size.
    """
    best = None
    for reaches in (LEADER_REACHES, FURTHER_REACHES):
        for reach in reaches:
            for order, angle in enumerate(LEADER_ANGLES):
                geometry = leader(centre, radius, angle, reach, text)
                if not figures_clear(geometry, room, inside):
                    continue
                if leader_broken(centre, radius, geometry, circles, room):
                    continue
                score = (room.crossings(geometry[0], geometry[1]), reach, order)
                if best is None or score < best[0]:
                    best = (score, angle, reach)
            if best is not None and (best[0][0] == 0 or reaches is FURTHER_REACHES):
                # Nothing crossed, or the first clear place out where nothing
                # nearer was: no longer leader does better.
                break
        if best is not None:
            return best[1], best[2], best[0]
    return None


def least_broken_leader(centre, radius, text, circles, room, inside):
    """Where a diameter goes when neither its hole nor a column beside its view has a clear place: '(angle, reach)'.

    The place that breaks the fewest rules, a figure outside the frame counting
    most - what the sheet comes to only once it has no room left.
    """
    fallback = None
    for reach in LEADER_REACHES:
        for order, angle in enumerate(LEADER_ANGLES):
            geometry = leader(centre, radius, angle, reach, text)
            broken = leader_broken(centre, radius, geometry, circles, room)
            if not _within(geometry[4], inside):
                broken += 10
            if not room.box_clear(geometry[4]):
                broken += 1
            if not room.segment_clear(geometry[1], geometry[2]):
                broken += 1
            score = (broken, room.crossings(geometry[0], geometry[1]), reach, order)
            if fallback is None or score < fallback[0]:
                fallback = (score, angle, reach)
    assert fallback is not None
    return fallback[1], fallback[2]


def place_columns(entries, room, inside, circles):
    """The figures of 'entries' in columns beside their views, one under another: '{index: (geometry, broken, hole)}'.

    'entries' are '(index, text, holes)', for the sizes no hole of which has a
    clear place (review M6), 'holes' every hole of the size a view sees end on,
    '(centre, radius, view box, view name)', the one nearest an edge of its
    view first. Each goes in a column beside the view of one of its holes, on
    the side that hole is nearer, else the other; the column as near the view as
    it has room, its figures top to bottom in the order of their holes, so that
    their leaders run side by side. A figure there is as clear as anywhere
    ('figures_clear'); its leader runs straight from the hole, through no
    figure, and may cross the drawing - but only once neither another hole of
    its size nor the other side offers a leader that keeps every rule a leader
    keeps by its hole (review P8: 'leader_broken'). 'broken' says whether the
    one taken breaks one, for the sheet to say, and 'hole' which hole it
    leads to. An entry with no room in either column is left out of the answer.
    """
    placed = {}
    lowest = {}
    ordered = sorted(entries, key=lambda entry: (entry[2][0][2], -entry[2][0][0][1], entry[2][0][0][0]))
    per_view = {}
    for entry in entries:
        for view in {hole[2] for hole in entry[2]}:
            per_view[view] = per_view.get(view, 0) + 1
    for index, text, holes in ordered:
        found = None
        # Beside the view - as high as it is, and as much lower as its own
        # figures need - further out where that has no room, and only then
        # anywhere down the sheet; at each, a place whose leader breaks no
        # rule, from any hole of the size and on either side, else one that
        # crosses no other leader, else any.
        wanted = (
            lambda geometry, hole: not leader_broken(hole[0], hole[1], geometry, circles, room),
            lambda geometry, hole: not any(
                _crosses(a, b, c, d) for a, b in (geometry[:2], geometry[1:3]) for c, d in room.leaders
            ),
            lambda geometry, hole: True,
        )
        for low in (False, True):
            for accept in wanted:
                for hole in holes:
                    centre, radius, view, _name = hole
                    floor = inside[1] if low else view[1] - COLUMN_STEP * per_view[view]
                    nearer = 1.0 if view[2] - centre[0] <= centre[0] - view[0] else -1.0
                    for side in (nearer, -nearer):
                        found = _column_slot(
                            text,
                            centre,
                            radius,
                            view,
                            side,
                            floor,
                            lowest,
                            room,
                            inside,
                            lambda geometry: accept(geometry, hole),
                        )
                        if found is not None:
                            found = found + (hole,)
                            break
                    if found is not None:
                        break
                if found is not None:
                    break
            if found is not None:
                break
        if found is None:
            continue
        column, geometry, hole = found
        lowest[column] = geometry[1][1]
        placed[index] = [column, geometry, hole[0], hole[1], text, hole]
        # The next figure keeps clear of this one, and its leader of this leader.
        _hold(room, geometry, hole[0])
    _uncross(placed, room, inside)
    # What each leader breaks, asked with every other figure of the columns in
    # the room, as they will all be drawn; and then the room as it was.
    answer = {}
    for index, (_column, geometry, centre, radius, _text, hole) in placed.items():
        _release(room, geometry, centre)
        answer[index] = (geometry, leader_broken(centre, radius, geometry, circles, room), hole)
        _hold(room, geometry, centre)
    for index, (geometry, _broken, hole) in answer.items():
        _release(room, geometry, hole[0])
    return answer


def _hold(room, geometry, centre):
    room.add_box(geometry[4])
    room.leaders += [(geometry[0], geometry[1]), (geometry[1], geometry[2])]
    room.tips.append((centre, geometry[0]))


def _release(room, geometry, centre):
    room.boxes.remove(geometry[4])
    room.leaders.remove((geometry[0], geometry[1]))
    room.leaders.remove((geometry[1], geometry[2]))
    room.tips.remove((centre, geometry[0]))


def _uncross(placed, room, inside):
    """Two leaders of one column that cross trade places, where both figures are as clear at the other's place.

    A column's figures go top to bottom in the order of their holes, which keeps
    leaders side by side where the column is beside the holes; where it runs
    on below them, the hole nearer the column wants the higher place, and two
    leaders taken in the other order cross.
    """
    for _round in range(len(placed) * len(placed)):
        swapped = False
        indices = sorted(placed)
        for i in indices:
            for j in indices:
                if j <= i or placed[i][0] != placed[j][0]:
                    continue
                gi, gj = placed[i][1], placed[j][1]
                if not _crosses(gi[0], gi[1], gj[0], gj[1]):
                    continue
                side = placed[i][0][1]
                ti = column_leader(placed[i][2], placed[i][3], gj[1], side, placed[i][4])
                tj = column_leader(placed[j][2], placed[j][3], gi[1], side, placed[j][4])
                if _crosses(ti[0], ti[1], tj[0], tj[1]):
                    continue
                _release(room, gi, placed[i][2])
                _release(room, gj, placed[j][2])
                fits = figures_clear(ti, room, inside) and not any(room.boxes_met(a, b) for a, b in (ti[:2], ti[1:3]))
                if fits:
                    _hold(room, ti, placed[i][2])
                    fits = figures_clear(tj, room, inside) and not any(
                        room.boxes_met(a, b) for a, b in (tj[:2], tj[1:3])
                    )
                    _release(room, ti, placed[i][2])
                if fits:
                    placed[i][1], placed[j][1] = ti, tj
                    _hold(room, ti, placed[i][2])
                    _hold(room, tj, placed[j][2])
                    swapped = True
                else:
                    _hold(room, gi, placed[i][2])
                    _hold(room, gj, placed[j][2])
        if not swapped:
            return


def _column_slot(text, centre, radius, view, side, floor, lowest, room, inside, accept):
    """The first clear place for a figure in a column on 'side' of 'view', no lower than 'floor': '(column, geometry)'.

    The column nearest the view that has one, each under the figures already in
    it, its leader one 'accept' takes; None where none down to 'floor' has.
    """
    offset = COLUMN_OFFSET
    while True:
        x = view[2] + offset if side > 0 else view[0] - offset
        if not inside[0] <= x <= inside[2]:
            return None
        column = (view, side, offset)
        y = min(lowest.get(column, view[3] + COLUMN_STEP), inside[3]) - COLUMN_STEP
        while y >= max(floor, inside[1]):
            geometry = column_leader(centre, radius, (x, y), side, text)
            # Its leader may cross lines, never a figure: one struck through
            # is one nobody reads.
            if (
                figures_clear(geometry, room, inside)
                and not any(room.boxes_met(a, b) for a, b in ((geometry[0], geometry[1]), (geometry[1], geometry[2])))
                and accept(geometry)
            ):
                return column, geometry
            y -= COLUMN_STEP / 2
        offset += COLUMN_FURTHER


def _circle_box(centre, radius):
    return centre[0] - radius, centre[1] - radius, centre[0] + radius, centre[1] + radius


def diameter_text(value, count):
    """What a diameter's figures say: '⌀8', or '3x ⌀8' for a size three holes are."""
    text = DIAMETER + number_text(value)
    return "%dx %s" % (count, text) if count > 1 else text


def draw_diameter(sheet, room, centre, radius, value, text, geometry):
    """A diameter: a leader from outside the circle, its arrow on the rim pointing at the centre, and the figures on its shoulder."""
    sheet.begin("diameter", text, value)
    tip, knee, shoulder, origin, box = geometry
    sheet.line(draft_sheet.DIMENSIONS, tip, knee)
    sheet.line(draft_sheet.DIMENSIONS, knee, shoulder)
    towards = (centre[0] - tip[0], centre[1] - tip[1]) if radius > 0 else (-1.0, 0.0)
    head = _arrowhead(tip, towards, arrow_length(radius))
    sheet.fill(draft_sheet.DIMENSIONS, head)
    sheet.text(draft_sheet.DIMENSIONS, text, origin, TEXT_HEIGHT, (1.0, 0.0))
    sheet.end()
    for a, b in [(tip, knee), (knee, shoulder)] + list(zip(head, head[1:] + head[:1])):
        room.add_segment(a, b)
    room.leaders += [(tip, knee), (knee, shoulder)]
    room.tips.append((centre, tip))
    room.add_box(box)
    return box


def title_block(sheet, origin, request, scale, angle, page, kind):
    """The title block, with its lower left corner at 'origin'.

    The fields ISO 7200 asks for, laid out in four rows: who owns it and what it
    is made of; who drew it, who approved it and when; what it is called; and
    its number, revision, scale, projection and sheet.
    """
    ox, oy = origin
    width, height = TITLE_BLOCK
    rows = (0.0, 10.0, 22.0, 31.0, height)
    title = str(request.get("title") or request.get("shape_name") or "Drawing")
    cells = [
        # (row, x from, x to, label, value, value height)
        (0, 0, 80, "Identification number", request.get("number"), 3.5),
        (0, 80, 105, "Revision", request.get("revision"), 3.5),
        (0, 105, 130, "Scale", scale, 3.5),
        # A sketch is one view, which no projection relates to another.
        (0, 130, 160, "Projection", None if kind == "sketch" else "%s angle" % angle.capitalize(), 2.5),
        (0, 160, 180, "Sheet", "1/1", 3.5),
        (1, 0, 150, "Title", title, 5.0),
        (1, 150, 180, "Size", page.upper(), 3.5),
        (2, 0, 60, "Created by", request.get("drawn_by"), 3.0),
        (2, 60, 120, "Approved by", request.get("approved_by"), 3.0),
        (2, 120, 180, "Date of issue", request.get("date"), 3.0),
        (3, 0, 90, "Legal owner", request.get("company"), 3.0),
        (3, 90, 180, "Material", request.get("material"), 3.0),
    ]
    layer = draft_sheet.TITLE_BLOCK
    sheet.polyline(layer, [(ox, oy), (ox + width, oy), (ox + width, oy + height), (ox, oy + height)], closed=True)
    for y in rows[1:-1]:
        sheet.line(layer, (ox, oy + y), (ox + width, oy + y))
    for row, x_from, x_to, label, value, size in cells:
        bottom, top = oy + rows[row], oy + rows[row + 1]
        if x_from > 0:
            sheet.line(layer, (ox + x_from, bottom), (ox + x_from, top))
        sheet.text(layer, label, (ox + x_from + 1.0, top - 1.0 - LABEL_HEIGHT), LABEL_HEIGHT, (1.0, 0.0))
        if value not in (None, ""):
            room_for = x_to - x_from - 3.0
            text = str(value)
            # A value longer than its cell is drawn smaller to fit, down to the
            # height of the labels, and cut short below that.
            fitted = min(size, room_for / max(stroke_text.width(text), 1e-9))
            if fitted < LABEL_HEIGHT:
                fitted = LABEL_HEIGHT
                while text and stroke_text.width(text + "...") * fitted > room_for:
                    text = text[:-1]
                text += "..."
            sheet.text(layer, text, (ox + x_from + 1.5, bottom + 1.5), fitted, (1.0, 0.0))


def place_note(sheet, room, text, frame):
    """A note in the sheet's own words - what it leaves out - where it is clear: beside the title block, else above it.

    Left of the title block at the frame's foot where the frame is wider than
    the block; else on the block's top edge, at its right; else in the frame's
    top left corner. Drawn on the title block's layer, at the figures' height.
    """
    width = stroke_text.width(text) * TEXT_HEIGHT
    block_left = frame[2] - TITLE_BLOCK[0]
    candidates = (
        (block_left - 2 * TEXT_GAP - width, frame[1] + 2 * TEXT_GAP),
        (frame[2] - 2 * TEXT_GAP - width, frame[1] + TITLE_BLOCK[1] + 2 * TEXT_GAP),
        (frame[0] + 2 * TEXT_GAP, frame[3] - 2 * TEXT_GAP - TEXT_HEIGHT),
    )
    chosen = candidates[1]
    for origin in candidates:
        box = text_box(origin, (1.0, 0.0), text)
        if box[0] >= frame[0] + TEXT_GAP and box[2] <= frame[2] - TEXT_GAP and room.box_clear(box):
            if origin == candidates[0] and box[2] > block_left - TEXT_GAP:
                continue
            chosen = origin
            break
    sheet.text(draft_sheet.TITLE_BLOCK, text, chosen, TEXT_HEIGHT, (1.0, 0.0))
    room.add_box(text_box(chosen, (1.0, 0.0), text))


def layout(request):
    """The whole sheet for 'request', and what it has to say: '(sheet, warnings, info)'."""
    page, width, height, landscape = page_of(request)
    angle = angle_of(request)
    kind = kind_of(request)
    exact = exact_of(request)
    views, (size_x, size_y, size_z), holes = views_of(request, exact)

    # The frame, the title block in its corner, and the paper above that block
    # left for the views.
    frame = (FILING_MARGIN, MARGIN, width - MARGIN, height - MARGIN)
    area = (frame[2] - frame[0], frame[3] - frame[1] - TITLE_BLOCK[1])
    asked = scale_of(request.get("scale"))
    largest, fitted = fitting_scale(views, angle, area)
    factor = largest if asked is None else asked
    width_needed, height_needed = room(views, angle, factor)
    if width_needed > area[0] + 1e-9 or height_needed > area[1] + 1e-9:
        if not fitted:
            raise ValueError(
                "the views do not fit an %s sheet at any scale from %s to %s; name a larger 'page'"
                % (page.upper(), scale_text(SCALES[0]), scale_text(SCALES[-1]))
            )
        # A scale that does not fit is refused, rather than drawn off the paper.
        raise ValueError(
            "at %s the views need %.0f by %.0f mm, and an %s sheet has %.0f by %.0f above its title block; "
            "the largest scale they fit at is %s"
            % (scale_text(factor), width_needed, height_needed, page.upper(), area[0], area[1], scale_text(largest))
        )
    x0, y0, x1, y1 = arrange(views, angle, factor)
    warnings = []

    # The views and their dimensions centred on the paper above the title
    # block: the dimensions hang under and to the left of the views in third
    # angle (and a sketch), over and to the right in first.
    extra = DIMENSION_OFFSET + DIMENSION_TEXT + CLEARANCE
    lower_left = angle == "third" or len(views) == 1
    content = (
        x0 * factor - (extra if lower_left else 0.0),
        y0 * factor - (extra if lower_left else 0.0),
        x1 * factor + (0.0 if lower_left else extra),
        y1 * factor + (0.0 if lower_left else extra),
    )
    centre = ((frame[0] + frame[2]) / 2, frame[1] + TITLE_BLOCK[1] + area[1] / 2)
    shift = (centre[0] - (content[0] + content[2]) / 2, centre[1] - (content[1] + content[3]) / 2)

    def paper(point, view):
        return ((point[0] + view.dx) * factor + shift[0], (point[1] + view.dy) * factor + shift[1])

    sheet = draft_sheet.Sheet(width, height, title=str(request.get("title") or request.get("shape_name") or ""))
    hidden_lines = flag(request.get("hidden_lines"), True, "'hidden_lines'")
    for view in views.values():
        place = draft_sheet.placement(view.dx, view.dy, factor, shift)
        sheet.add(draft_sheet.VISIBLE, [place(item) for item in view.visible])
        if hidden_lines:
            sheet.add(draft_sheet.HIDDEN, [place(item) for item in view.hidden])
        for centre_point, radius, _line in view.circles:
            c = paper(centre_point, view)
            reach = radius * factor + CENTRE_OVERSHOOT
            sheet.line(draft_sheet.CENTRE, (c[0] - reach, c[1]), (c[0] + reach, c[1]))
            sheet.line(draft_sheet.CENTRE, (c[0], c[1] - reach), (c[0], c[1] + reach))

    left_out = []
    if flag(request.get("dimensions"), True, "'dimensions'"):
        # Everything drawn so far is in a figure's way: every edge of every
        # view, seen or hidden, and every centre mark; and each dimension, as
        # it is drawn, for those after it.
        space = Room()
        for _layer, item, _group in sheet.items:
            space.add_item(item)
        inside = (frame[0], frame[1] + TITLE_BLOCK[1], frame[2], frame[3])

        def on_paper(view):
            b = view.box()
            return (
                b[0] * factor + shift[0],
                b[1] * factor + shift[1],
                b[2] * factor + shift[0],
                b[3] * factor + shift[1],
            )

        fx0, fy0, fx1, fy1 = on_paper(views["front"])
        if lower_left:
            place_linear(
                sheet, space, "width", size_x, (fx0, fy0), (fx1, fy0), (0.0, -DIMENSION_OFFSET), inside, warnings
            )
            if size_y is not None:
                place_linear(
                    sheet, space, "height", size_y, (fx0, fy0), (fx0, fy1), (-DIMENSION_OFFSET, 0.0), inside, warnings
                )
        else:
            place_linear(
                sheet, space, "width", size_x, (fx0, fy1), (fx1, fy1), (0.0, DIMENSION_OFFSET), inside, warnings
            )
            if size_y is not None:
                place_linear(
                    sheet, space, "height", size_y, (fx1, fy0), (fx1, fy1), (DIMENSION_OFFSET, 0.0), inside, warnings
                )
        side = views.get("right")
        if side is not None and size_z is not None:
            sx0, sy0, sx1, sy1 = on_paper(side)
            if lower_left:
                place_linear(
                    sheet, space, "depth", size_z, (sx0, sy0), (sx1, sy0), (0.0, -DIMENSION_OFFSET), inside, warnings
                )
            else:
                place_linear(
                    sheet, space, "depth", size_z, (sx0, sy1), (sx1, sy1), (0.0, DIMENSION_OFFSET), inside, warnings
                )

        # The holes, one diameter per size, largest first, counted by how many
        # holes are that size; each where the first of the front, top and
        # right views sees one of them end on.
        circles = [
            (paper(centre_point, view), radius * factor)
            for view in views.values()
            for centre_point, radius, _line in view.circles
        ]
        counted, value = {}, {}
        for size, line in holes:
            counted.setdefault(_quantum(size), set()).add(line)
            value[_quantum(size)] = size
        # Every hole of a size, in each of the front, top and right views that
        # sees it end on: the one whose figures find the clearest place is the
        # one dimensioned.
        seen = {}
        for name in ("front", "top", "right"):
            view = views.get(name)
            for centre_point, radius, _line in view.circles if view is not None else ():
                seen.setdefault(_quantum(2 * radius), []).append((name, view, centre_point, radius))
        beyond, unseen = [], []
        # Where each size goes, in the order the sizes are drawn: by one of its
        # holes where a place there is clear; else in a column beside a view,
        # once every size that has a clear place by its holes has taken it.
        placed, crowded = {}, []
        for key in sorted(counted, key=lambda k: (-value[k], k)):
            if key not in seen:
                unseen.append(value[key])
                continue
            if len(placed) + len(crowded) >= MAX_HOLE_DIMENSIONS:
                beyond.append(value[key])
                continue
            text = diameter_text(value[key], len(counted[key]))
            chosen = None
            for name, view, centre_point, radius in seen[key]:
                at = paper(centre_point, view)
                found = place_leader(at, radius * factor, text, circles, space, inside)
                if found is not None and (chosen is None or found[2] < chosen[3]):
                    chosen = (at, radius * factor, leader(at, radius * factor, found[0], found[1], text), found[2])
            if chosen is None:
                crowded.append(key)
                continue
            at, rim, geometry, _score = chosen
            draw_diameter(sheet, space, at, rim, value[key], text, geometry)
            placed[key] = True
        if crowded:
            # Each crowded size by one of its holes, the one nearest an edge of
            # its view first: the shortest leader into a column beside it.
            entries = []
            for key in crowded:
                text = diameter_text(value[key], len(counted[key]))
                holes = []
                for name, view, centre_point, radius in seen[key]:
                    at, box = paper(centre_point, view), on_paper(view)
                    holes.append((min(box[2] - at[0], at[0] - box[0]), (at, radius * factor, box, name)))
                holes = [hole for _distance, hole in sorted(holes, key=lambda pair: pair[0])]
                entries.append((key, text, holes))
            columns = place_columns(entries, space, inside, circles)
            for key, text, holes in entries:
                at, rim, _box, name = holes[0]
                if key in columns:
                    geometry, broken, (at, rim, _box, name) = columns[key]
                    if broken:
                        warnings.append(
                            "the diameter '%s' has no clear place by its holes, and is set beside the %s view, "
                            "its leader across the drawing" % (text, name)
                        )
                else:
                    warnings.append(
                        "the diameter '%s' found no place clear of the drawing, and is drawn over it" % text
                    )
                    geometry = leader(at, rim, *least_broken_leader(at, rim, text, circles, space, inside), text)
                draw_diameter(sheet, space, at, rim, value[key], text, geometry)
        if beyond or unseen:
            count = len(beyond) + len(unseen)
            note = "%d more size%s of hole %s not dimensioned" % (
                count,
                "" if count == 1 else "s",
                "is" if count == 1 else "are",
            )
            place_note(sheet, space, note, frame)
            why = []
            if beyond:
                why.append(
                    "%s, past the %d largest"
                    % (", ".join(DIAMETER + number_text(v) for v in beyond), MAX_HOLE_DIMENSIONS)
                )
            if unseen:
                why.append("%s, which no view sees end on" % ", ".join(DIAMETER + number_text(v) for v in unseen))
            left_out = beyond + unseen
            warnings.append("%s, as the sheet says: %s" % (note[0].upper() + note[1:], "; ".join(why)))

    sheet.polyline(
        draft_sheet.FRAME,
        [(frame[0], frame[1]), (frame[2], frame[1]), (frame[2], frame[3]), (frame[0], frame[3])],
        closed=True,
    )
    title_block(sheet, (frame[2] - TITLE_BLOCK[0], frame[1]), request, scale_text(factor), angle, page, kind)
    return (
        sheet,
        warnings,
        {"page": page, "landscape": landscape, "scale": factor, "angle": angle, "left_out": left_out},
    )
