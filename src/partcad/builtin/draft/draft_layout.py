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


def flag(value, default):
    """A yes-or-no parameter, read as PartCAD reads its own: "false" from a caller that is not YAML is false."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "on", "1")
    return bool(value)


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
    return flag(request.get("reproducible"), False)


def number_text(value):
    """A length as a drawing writes it: millimetres, to two places at most, no trailing zeros."""
    text = ("%.2f" % float(value)).rstrip("0").rstrip(".")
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
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edges.FindKey(index)))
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


def _dot(a, b):
    return sum(a[axis] * b[axis] for axis in range(3))


def project_view(shape, name, exact, hidden_lines, circles):
    """The view 'name' of 'shape' (an OCCT shape), and the circles of 'circles' it sees end on, where it sees them."""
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
        for centre, axis, radius in circles:
            if abs(abs(_dot(axis, along)) - 1.0) > PARALLEL:
                continue
            x = _dot(centre, right) + offset[0]
            y = _dot(centre, upward) + offset[1]
            key = (_quantum(x), _quantum(y), _quantum(radius))
            if key in keys:
                # The rim at the other end of the same hole.
                continue
            keys.add(key)
            seen.append(((x, y), radius))
    return View(name, draft_sheet.primitives(visible), draft_sheet.primitives(hidden), seen)


def sketch_frame(shape):
    """The OCCT transformation that lays a flat sketch in XY, seen from above; the identity for one that is.

    A sketch that is not flat is no sketch to draw.
    """
    from OCP.BRepLib import BRepLib_FindSurface
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf

    found = BRepLib_FindSurface(shape, 1e-6, True)
    if not found.Found():
        raise ValueError("this sketch does not lie in one plane, so it cannot be drawn as one view")
    # The plane as the sketch's own location has it, moved to where the sketch
    # is: a sketch drawn on another plane than XY is a face in XY, placed.
    plane = found.Surface().Pln().Transformed(found.Location().Transformation())
    normal = plane.Axis().Direction()
    if abs(normal.Z()) > 1.0 - 1e-9:
        # In XY already, or under it: drawn as it is, as it was drawn.
        return None
    up = (0.0, 0.0, 1.0) if abs(normal.Z()) < 0.9 else (0.0, 1.0, 0.0)
    n = (normal.X(), normal.Y(), normal.Z())
    # Right is up across the normal, so that the sketch is seen from the side
    # its normal points to, the right way up.
    right = (up[1] * n[2] - up[2] * n[1], up[2] * n[0] - up[0] * n[2], up[0] * n[1] - up[1] * n[0])
    length = math.sqrt(_dot(right, right))
    right = tuple(r / length for r in right)
    location = plane.Location()
    system = gp_Ax3(gp_Pnt(location.X(), location.Y(), location.Z()), gp_Dir(*n), gp_Dir(*right))
    transformation = gp_Trsf()
    transformation.SetTransformation(system)
    return transformation


def sketch_view(shape):
    """A sketch as the one view it is: its own edges, exactly, laid in XY - no projection, and nothing hidden."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    import build123d as b3d

    transformation = sketch_frame(shape)
    if transformation is not None:
        shape = BRepBuilderAPI_Transform(shape, transformation, True).Shape()
    edges = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, edges)
    found = [b3d.Edge(TopoDS.Edge_s(edges.FindKey(index))) for index in range(1, edges.Extent() + 1)]
    if not found:
        raise ValueError("there is nothing to draw: the sketch has no edges")
    circles = [((centre[0], centre[1]), radius) for centre, axis, radius in whole_circles(shape) if abs(axis[2]) > 0.5]
    keys, seen = set(), []
    for (x, y), radius in circles:
        key = (_quantum(x), _quantum(y), _quantum(radius))
        if key not in keys:
            keys.add(key)
            seen.append(((x, y), radius))
    return View("front", draft_sheet.primitives(found), [], seen), shape


def views_of(request, exact):
    """The views to draw, by name - a solid's four, or a sketch as the one it is - and the overall sizes.

    The sizes are '(width, height, depth)' as the model measures them: across
    the front view, up it, and across the side view (no depth for a sketch).
    """
    shape = request["wrapped"]
    if kind_of(request) == "sketch":
        view, laid = sketch_view(shape)
        x0, y0, _, x1, y1, _ = projection.optimal_box(laid)
        return {"front": view}, (x1 - x0, y1 - y0, None)
    hidden_lines = flag(request.get("hidden_lines"), True)
    circles = whole_circles(shape)
    names = [name for name in VIEWS if name != "iso" or flag(request.get("iso"), True)]
    views = {name: project_view(shape, name, exact, hidden_lines, circles) for name in names}
    if not views["front"].visible and not views["front"].hidden:
        raise ValueError("there is nothing to draw: the object has no edges")
    x0, y0, z0, x1, y1, z1 = projection.optimal_box(shape)
    return views, (x1 - x0, z1 - z0, y1 - y0)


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


def _arrow(sheet, tip, towards):
    """A closed, filled arrowhead with its point at 'tip', pointing along 'towards'."""
    norm = math.hypot(*towards) or 1.0
    towards = (towards[0] / norm, towards[1] / norm)
    half = math.radians(ARROW_HALF_ANGLE)
    back = (tip[0] - towards[0] * ARROW_LENGTH, tip[1] - towards[1] * ARROW_LENGTH)
    spread = ARROW_LENGTH * math.tan(half)
    across = (-towards[1] * spread, towards[0] * spread)
    sheet.fill(
        draft_sheet.DIMENSIONS,
        [tip, (back[0] + across[0], back[1] + across[1]), (back[0] - across[0], back[1] - across[1])],
    )


def linear(sheet, kind, value, start, end, offset):
    """A linear dimension of 'value' between the paper points 'start' and 'end', its line 'offset' away.

    'offset' is a paper vector square to start-end: which side the dimension
    line is on, and how far. The figures stand above the line as it is read -
    from the bottom of the sheet, or from its right for an upright one. Where
    the two arrowheads have no room between the extension lines, they are drawn
    outside them, pointing in, on the line carried past each (ISO 129-1).
    Answers the box the figures take, '(x0, y0, x1, y1)'.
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
    sheet.begin(kind, text, value)
    for point, line_end in ((start, a), (end, b)):
        sheet.line(
            draft_sheet.DIMENSIONS,
            (point[0] + out[0] * EXTENSION_GAP, point[1] + out[1] * EXTENSION_GAP),
            (line_end[0] + out[0] * EXTENSION_BEYOND, line_end[1] + out[1] * EXTENSION_BEYOND),
        )
    if length >= 2 * ARROW_LENGTH + 2 * TEXT_GAP:
        sheet.line(draft_sheet.DIMENSIONS, a, b)
        _arrow(sheet, a, (-along[0], -along[1]))
        _arrow(sheet, b, along)
    else:
        reach = ARROW_LENGTH + 2 * TEXT_GAP
        sheet.line(
            draft_sheet.DIMENSIONS,
            (a[0] - along[0] * reach, a[1] - along[1] * reach),
            (b[0] + along[0] * reach, b[1] + along[1] * reach),
        )
        _arrow(sheet, a, along)
        _arrow(sheet, b, (-along[0], -along[1]))
    # Read from the bottom or the right of the sheet (ISO 129-1, method 1):
    # along the line left to right, or upwards; 'up' is the side of the line the
    # figures stand on, away from the object for a dimension under or left of it.
    if along[0] < -1e-9 or (abs(along[0]) <= 1e-9 and along[1] < 0):
        along = (-along[0], -along[1])
        a, b = b, a
    up = (-along[1], along[0])
    width = stroke_text.width(text) * TEXT_HEIGHT
    middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    origin = (
        middle[0] - along[0] * width / 2 + up[0] * TEXT_GAP,
        middle[1] - along[1] * width / 2 + up[1] * TEXT_GAP,
    )
    sheet.text(draft_sheet.DIMENSIONS, text, origin, TEXT_HEIGHT, along)
    sheet.end()
    far = (origin[0] + along[0] * width + up[0] * TEXT_HEIGHT, origin[1] + along[1] * width + up[1] * TEXT_HEIGHT)
    return min(origin[0], far[0]), min(origin[1], far[1]), max(origin[0], far[0]), max(origin[1], far[1])


# The ways a hole's leader may leave it, in the order they are tried: up and to
# the right first, as CADCraft's always did; and how far, in leader lengths.
LEADER_WAYS = ((1.0, 1.0), (-1.0, 1.0), (1.0, -1.0), (-1.0, -1.0))
LEADER_REACHES = (1, 2, 3)


def leader(centre, radius, way, reach, text):
    """Where a diameter's leader goes, leaving the circle 'way' and 'reach' leaders long: '(tip, knee, shoulder, origin, box)'.

    The shoulder runs the way the leader leans, and the figures stand on it.
    """
    out = (way[0] * math.sqrt(0.5), way[1] * math.sqrt(0.5))
    tip = (centre[0] + radius * out[0], centre[1] + radius * out[1])
    knee = (tip[0] + LEADER * reach * out[0], tip[1] + LEADER * reach * out[1])
    width = stroke_text.width(text) * TEXT_HEIGHT
    shoulder = (knee[0] + way[0] * (width + 2 * TEXT_GAP), knee[1])
    left = knee[0] + TEXT_GAP if way[0] > 0 else shoulder[0] + TEXT_GAP
    origin = (left, knee[1] + TEXT_GAP)
    box = (min(knee[0], shoulder[0]), knee[1], max(knee[0], shoulder[0]), knee[1] + TEXT_GAP + TEXT_HEIGHT)
    return tip, knee, shoulder, origin, box


def _overlaps(box, other, slack=0.5):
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
    """Whether the segments a-b and c-d cross or touch."""

    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    d1, d2, d3, d4 = side(c, d, a), side(c, d, b), side(a, b, c), side(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and 0 not in (d1, d2, d3, d4):
        return True
    return False


def _box_meets(box, a, b, slack=0.5):
    """Whether the segment a-b enters 'box', grown by 'slack'."""
    x0, y0, x1, y1 = box[0] - slack, box[1] - slack, box[2] + slack, box[3] + slack
    if any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in (a, b)):
        return True
    corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    return any(_crosses(a, b, corners[i], corners[(i + 1) % 4]) for i in range(4))


def _within(box, outer):
    return outer[0] <= box[0] and box[2] <= outer[2] and outer[1] <= box[1] and box[3] <= outer[3]


def place_leader(centre, radius, text, circles, taken, inside, outlines=(), drawn=()):
    """The first way and reach whose leader and figures touch no circle, no figures already placed, and stay 'inside'.

    'circles' are '(centre, radius)' on paper, every hole of the sheet; 'taken'
    the boxes of the figures drawn so far; 'inside' the box the frame leaves for
    them; 'outlines' the boxes of the views, whose edges the figures may not
    straddle - in a view or out of it, not across its outline; 'drawn' the
    leaders already drawn, '(a, b)' segments, which neither this leader nor its
    figures may cross. Where none is clear, up and to the right, as it always
    was.
    """
    for reach in LEADER_REACHES:
        for way in LEADER_WAYS:
            tip, knee, shoulder, origin, box = leader(centre, radius, way, reach, text)
            if not _within(box, inside):
                continue
            if any(_overlaps(box, other) for other in taken):
                continue
            if any(_overlaps(box, outline, slack=0.0) and not _within(box, outline) for outline in outlines):
                continue
            mine = ((tip, knee), (knee, shoulder))
            if any(_crosses(a, b, c, d) for a, b in mine for c, d in drawn):
                continue
            if any(_box_meets(box, c, d) for c, d in drawn) or any(_box_meets(other, tip, knee) for other in taken):
                continue
            clear = True
            for other, other_radius in circles:
                hit = (
                    other[0] - other_radius,
                    other[1] - other_radius,
                    other[0] + other_radius,
                    other[1] + other_radius,
                )
                same = math.dist(other, centre) < 1e-9 and abs(other_radius - radius) < 1e-9
                if _overlaps(box, hit) or (not same and _near_segment(other, other_radius + 0.5, tip, knee)):
                    clear = False
                    break
            if clear:
                return way, reach
    return LEADER_WAYS[0], LEADER_REACHES[0]


def diameter(sheet, centre, radius, value, way=LEADER_WAYS[0], reach=LEADER_REACHES[0]):
    """A diameter: a leader from outside the circle, its arrow on the rim pointing at the centre, and '⌀d' on its shoulder.

    Answers the box the figures take.
    """
    text = DIAMETER + number_text(value)
    sheet.begin("diameter", text, value)
    tip, knee, shoulder, origin, box = leader(centre, radius, way, reach, text)
    sheet.line(draft_sheet.DIMENSIONS, tip, knee)
    sheet.line(draft_sheet.DIMENSIONS, knee, shoulder)
    _arrow(sheet, tip, (centre[0] - tip[0], centre[1] - tip[1]) if radius > 0 else (-1.0, 0.0))
    sheet.text(draft_sheet.DIMENSIONS, text, origin, TEXT_HEIGHT, (1.0, 0.0))
    sheet.end()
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
        sheet.text(layer, label, (ox + x_from + 1.0, top - 1.0 - 1.8), 1.8, (1.0, 0.0))
        if value not in (None, ""):
            room_for = x_to - x_from - 3.0
            text = str(value)
            # A value longer than its cell is drawn smaller to fit, down to the
            # height of the labels, and cut short below that.
            fitted = min(size, room_for / max(stroke_text.width(text), 1e-9))
            if fitted < 1.8:
                fitted = 1.8
                while text and stroke_text.width(text + "...") * fitted > room_for:
                    text = text[:-1]
                text += "..."
            sheet.text(layer, text, (ox + x_from + 1.5, bottom + 1.5), fitted, (1.0, 0.0))


def layout(request):
    """The whole sheet for 'request', and what it has to say: '(sheet, warnings)'."""
    page, width, height, landscape = page_of(request)
    angle = angle_of(request)
    kind = kind_of(request)
    exact = exact_of(request)
    views, (size_x, size_y, size_z) = views_of(request, exact)

    # The frame, the title block in its corner, and the paper above that block
    # left for the views.
    frame = (FILING_MARGIN, MARGIN, width - MARGIN, height - MARGIN)
    area = (frame[2] - frame[0], frame[3] - frame[1] - TITLE_BLOCK[1])
    factor = scale_of(request.get("scale"))
    fitted = True
    if factor is None:
        factor, fitted = fitting_scale(views, angle, area)
    width_needed, height_needed = room(views, angle, factor)
    x0, y0, x1, y1 = arrange(views, angle, factor)
    warnings = []
    if not fitted or width_needed > area[0] + 1e-9 or height_needed > area[1] + 1e-9:
        warnings.append(
            "the views do not fit an %s sheet at %s; name a larger 'page' or a smaller 'scale'"
            % (page.upper(), scale_text(factor))
        )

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
    hidden_lines = flag(request.get("hidden_lines"), True)
    for view in views.values():
        place = draft_sheet.placement(view.dx, view.dy, factor, shift)
        sheet.add(draft_sheet.VISIBLE, [place(item) for item in view.visible])
        if hidden_lines:
            sheet.add(draft_sheet.HIDDEN, [place(item) for item in view.hidden])
        for centre_point, radius in view.circles:
            c = paper(centre_point, view)
            reach = radius * factor + CENTRE_OVERSHOOT
            sheet.line(draft_sheet.CENTRE, (c[0] - reach, c[1]), (c[0] + reach, c[1]))
            sheet.line(draft_sheet.CENTRE, (c[0], c[1] - reach), (c[0], c[1] + reach))

    said = []
    if flag(request.get("dimensions"), True):
        front = views["front"]
        fx0, fy0, fx1, fy1 = (v * factor for v in front.box())
        fx0, fx1 = fx0 + shift[0], fx1 + shift[0]
        fy0, fy1 = fy0 + shift[1], fy1 + shift[1]
        taken = []
        if lower_left:
            taken.append(linear(sheet, "width", size_x, (fx0, fy0), (fx1, fy0), (0.0, -DIMENSION_OFFSET)))
            taken.append(linear(sheet, "height", size_y, (fx0, fy0), (fx0, fy1), (-DIMENSION_OFFSET, 0.0)))
        else:
            taken.append(linear(sheet, "width", size_x, (fx0, fy1), (fx1, fy1), (0.0, DIMENSION_OFFSET)))
            taken.append(linear(sheet, "height", size_y, (fx1, fy0), (fx1, fy1), (DIMENSION_OFFSET, 0.0)))
        side = views.get("right")
        if side is not None and size_z is not None:
            sx0, sy0, sx1, sy1 = (v * factor for v in side.box())
            sx0, sx1 = sx0 + shift[0], sx1 + shift[0]
            sy0, sy1 = sy0 + shift[1], sy1 + shift[1]
            if lower_left:
                taken.append(linear(sheet, "depth", size_z, (sx0, sy0), (sx1, sy0), (0.0, -DIMENSION_OFFSET)))
            else:
                taken.append(linear(sheet, "depth", size_z, (sx0, sy1), (sx1, sy1), (0.0, DIMENSION_OFFSET)))
        taken = [box for box in taken if box is not None]
        circles = [
            (paper(centre_point, view), radius * factor)
            for view in views.values()
            for centre_point, radius in view.circles
        ]
        inside = (frame[0], frame[1] + TITLE_BLOCK[1], frame[2], frame[3])
        outlines = [
            (b[0] * factor + shift[0], b[1] * factor + shift[1], b[2] * factor + shift[0], b[3] * factor + shift[1])
            for b in (view.box() for view in views.values())
        ]
        sizes = set()
        drawn = []
        for name in ("front", "top", "right"):
            view = views.get(name)
            if view is None:
                continue
            for centre_point, radius in view.circles:
                size = 2 * radius
                key = _quantum(size)
                if key in sizes:
                    continue
                if len(sizes) >= MAX_HOLE_DIMENSIONS:
                    said.append(size)
                    continue
                sizes.add(key)
                text = DIAMETER + number_text(size)
                at = paper(centre_point, view)
                way, reach = place_leader(at, radius * factor, text, circles, taken, inside, outlines, drawn)
                taken.append(diameter(sheet, at, radius * factor, size, way, reach))
                tip, knee, shoulder, _origin, _box = leader(at, radius * factor, way, reach, text)
                drawn += [(tip, knee), (knee, shoulder)]
    if said:
        warnings.append(
            "%d more size%s of hole than the %d dimensioned %s not dimensioned"
            % (len(said), "" if len(said) == 1 else "s", MAX_HOLE_DIMENSIONS, "is" if len(said) == 1 else "are")
        )

    sheet.polyline(
        draft_sheet.FRAME,
        [(frame[0], frame[1]), (frame[2], frame[1]), (frame[2], frame[3]), (frame[0], frame[3])],
        closed=True,
    )
    title_block(sheet, (frame[2] - TITLE_BLOCK[0], frame[1]), request, scale_text(factor), angle, page, kind)
    return sheet, warnings, {"page": page, "landscape": landscape, "scale": factor, "angle": angle}
