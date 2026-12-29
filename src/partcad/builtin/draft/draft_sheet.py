#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A drawing sheet as what is drawn on it, and that sheet written as an SVG or a DXF.

'draft_layout' decides where everything goes; this holds it - lines, circles,
arcs, polylines, filled arrowheads and stroked text, in millimetres of paper
with y upwards, each on one of the sheet's layers - and writes it. Both
writers draw the same things the same way, so the SVG (and the PDF and the PNG,
which are that SVG converted) and the DXF are one drawing. Every number is
written to a thousandth of a millimetre of paper, which is as fine as a sheet
is read and settles the noise a CAD kernel's arithmetic leaves in the last
digits.
"""

import math
import os
import sys
from collections import defaultdict
from typing import Any
from xml.sax.saxutils import escape, quoteattr

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import stroke_text
import xml_text

# The layers, in the order they are drawn, and how each is drawn: its line
# width in millimetres (ISO 128: wide for what is seen, narrow for the rest) and
# its dashes (ISO 128-2 for a 0.25 mm line: a dashed line 12d long with 3d gaps,
# a long-dashed dotted one 24d, 3d, 0.5d, 3d).
VISIBLE = "Visible"
HIDDEN = "Hidden"
CENTRE = "Centre"
DIMENSIONS = "Dimensions"
FRAME = "Frame"
TITLE_BLOCK = "Title block"
CREDIT = "Credit"
LAYERS = (VISIBLE, HIDDEN, CENTRE, DIMENSIONS, FRAME, TITLE_BLOCK, CREDIT)
WIDTHS = {VISIBLE: 0.5, HIDDEN: 0.25, CENTRE: 0.25, DIMENSIONS: 0.25, FRAME: 0.7, TITLE_BLOCK: 0.35, CREDIT: 0.25}
DASHES = {HIDDEN: (3.0, 0.75), CENTRE: (6.0, 0.75, 0.125, 0.75)}
INK = "#000000"
PAPER = "#ffffff"

# The decimal places every number is written to: a thousandth of a millimetre.
PRECISION = 3

# Two points this close, in model millimetres, are one point: where the
# polygonal projection's short lines are joined into the polylines they are,
# so that a dashed line is dashed along its length rather than once per piece.
JOIN = 1e-6

# How closely a curve that is neither a line nor a circle is followed by the
# polyline it is drawn as, as a share of its length, and the floor under that.
DEFLECTION = 1e-3
MIN_DEFLECTION = 1e-4


# --------------------------------------------------------------------------- #
# What a view is drawn with                                                   #
# --------------------------------------------------------------------------- #


def _sampled(curve, first, last, length):
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection

    sampler = GCPnts_QuasiUniformDeflection(curve, max(length * DEFLECTION, MIN_DEFLECTION), first, last)
    if not sampler.IsDone() or sampler.NbPoints() < 2:
        return [curve.Value(first), curve.Value(last)]
    return [sampler.Value(index) for index in range(1, sampler.NbPoints() + 1)]


def primitives(edges):
    """Projected edges as what a sheet draws.

    '("circle", c, r)', '("arc", c, r, start, end)', '("ellipse", c, major,
    ratio, start, end)' and '("polyline", points, closed)', in the edges' own
    plane coordinates (x, y). A circle, an arc and an ellipse - a circle seen at
    an angle - are kept as such, so that a sheet is drawn from their own
    parameters rather than from points sampled along them, whose number can
    differ between machines: an arc's angles in degrees, counterclockwise from
    'start' to 'end'; an ellipse's 'major' the vector from its centre to the end
    of its major axis, 'ratio' its minor over its major, and its parameters, in
    radians, counterclockwise. Anything else is followed by a polyline. Lines
    that meet end to end, and only two at a point, are joined into one polyline.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Ellipse, GeomAbs_Line

    shapes, pieces = [], []
    for edge in edges:
        curve = BRepAdaptor_Curve(edge.wrapped)
        first, last = curve.FirstParameter(), curve.LastParameter()
        kind = curve.GetType()
        if kind == GeomAbs_Line:
            a, b = curve.Value(first), curve.Value(last)
            pieces.append([(a.X(), a.Y()), (b.X(), b.Y())])
        elif kind == GeomAbs_Circle and abs(abs(curve.Circle().Axis().Direction().Z()) - 1.0) < 1e-9:
            circle = curve.Circle()
            centre, radius = circle.Location(), circle.Radius()
            c = (centre.X(), centre.Y())
            if abs(abs(last - first) - 2 * math.pi) < 1e-9:
                shapes.append(("circle", c, radius))
                continue
            points = [curve.Value(first), curve.Value((first + last) / 2), curve.Value(last)]
            (sx, sy), (mx, my), (ex, ey) = ((p.X(), p.Y()) for p in points)
            turn = (mx - sx) * (ey - my) - (my - sy) * (ex - mx)
            start = math.degrees(math.atan2(sy - c[1], sx - c[0]))
            end = math.degrees(math.atan2(ey - c[1], ex - c[0]))
            if turn < 0:
                start, end = end, start
            while end <= start:
                end += 360.0
            shapes.append(("arc", c, radius, start, end))
        elif kind == GeomAbs_Ellipse and abs(abs(curve.Ellipse().Axis().Direction().Z()) - 1.0) < 1e-9:
            ellipse = curve.Ellipse()
            centre, axis = ellipse.Location(), ellipse.XAxis().Direction()
            major = (axis.X() * ellipse.MajorRadius(), axis.Y() * ellipse.MajorRadius())
            ratio = ellipse.MinorRadius() / ellipse.MajorRadius()
            # Its parameter runs counterclockwise about its axis; about -Z, that
            # is clockwise on the sheet, which is the same points at minus the
            # parameter on the ellipse whose minor axis is turned the other way.
            if ellipse.Axis().Direction().Z() < 0:
                first, last = -last, -first
            shapes.append(("ellipse", (centre.X(), centre.Y()), major, ratio, first, last))
        else:
            # A spline, and anything else: followed - unless it is straight, as
            # a circle seen edge on is, which is the line between its ends.
            points = [(p.X(), p.Y()) for p in _sampled(curve, first, last, edge.length)]
            pieces.append(straightened(points))
    return shapes + [("polyline", points, closed) for points, closed in chained(pieces)]


def straightened(points):
    """'points' as the two that end them where they lie on one straight line, out to the farthest; else as they are.

    A circle the exact projection sees edge on comes back as a curve whose
    points all lie on a line, back and forth along it: drawn as those points it
    is a line of many pieces, and how many depends on the arithmetic of the
    machine that sampled it.
    """
    if len(points) < 3:
        return points
    origin = points[0]
    far = max(points, key=lambda p: math.dist(p, origin))
    length = math.dist(far, origin)
    if length <= JOIN:
        return points
    along = ((far[0] - origin[0]) / length, (far[1] - origin[1]) / length)
    offsets = []
    for x, y in points:
        dx, dy = x - origin[0], y - origin[1]
        if abs(dx * along[1] - dy * along[0]) > JOIN:
            return points
        offsets.append(dx * along[0] + dy * along[1])
    low, high = min(offsets), max(offsets)
    return [
        (origin[0] + along[0] * low, origin[1] + along[1] * low),
        (origin[0] + along[0] * high, origin[1] + along[1] * high),
    ]


def _key(point):
    return (round(point[0] / JOIN), round(point[1] / JOIN))


def chained(pieces):
    """Point lists joined end to end where two, and only two, meet: '[(points, closed), ...]', in the order found."""
    ends = defaultdict(list)
    for index, points in enumerate(pieces):
        ends[_key(points[0])].append(index)
        ends[_key(points[-1])].append(index)
    used = [False] * len(pieces)

    def follow(chain):
        while True:
            at = _key(chain[-1])
            if len(ends[at]) != 2:
                return
            nexts = [index for index in ends[at] if not used[index]]
            if not nexts:
                return
            index = nexts[0]
            used[index] = True
            points = pieces[index]
            chain.extend(points[1:] if _key(points[0]) == at else list(reversed(points))[1:])

    found = []
    for index, points in enumerate(pieces):
        if used[index]:
            continue
        used[index] = True
        chain = list(points)
        follow(chain)
        chain.reverse()
        follow(chain)
        chain.reverse()
        closed = len(chain) > 2 and _key(chain[0]) == _key(chain[-1])
        found.append((chain[:-1] if closed else chain, closed))
    return found


def bounds(items):
    """(x0, y0, x1, y1) of primitives, curves included; zeros for none."""
    xs, ys = [], []
    for item in items:
        kind = item[0]
        if kind == "circle":
            (cx, cy), radius = item[1], item[2]
            xs += [cx - radius, cx + radius]
            ys += [cy - radius, cy + radius]
        elif kind == "arc":
            (cx, cy), radius, start, end = item[1], item[2], item[3], item[4]
            angles = [start, end] + [a for a in range(-720, 1081, 90) if start < a < end]
            xs += [cx + radius * math.cos(math.radians(a)) for a in angles]
            ys += [cy + radius * math.sin(math.radians(a)) for a in angles]
        elif kind == "ellipse":
            for x, y in ellipse_points(item, 64):
                xs.append(x)
                ys.append(y)
        else:
            for x, y in item[1]:
                xs.append(x)
                ys.append(y)
    if not xs:
        return 0.0, 0.0, 0.0, 0.0
    return min(xs), min(ys), max(xs), max(ys)


def ellipse_point(item, parameter):
    """The point of an '("ellipse", ...)' primitive at 'parameter'."""
    (cx, cy), (mx, my), ratio = item[1], item[2], item[3]
    # The minor axis is the major turned a quarter counterclockwise, shortened.
    nx, ny = -my * ratio, mx * ratio
    c, s = math.cos(parameter), math.sin(parameter)
    return (cx + mx * c + nx * s, cy + my * c + ny * s)


def ellipse_points(item, count):
    """'count' points along an ellipse primitive and both of its ends: for measuring it, not for drawing it."""
    start, end = item[4], item[5]
    return [ellipse_point(item, start + (end - start) * index / count) for index in range(count + 1)]


def placement(dx, dy, factor, shift):
    """The function that puts a view's primitive on paper: moved by (dx, dy), scaled by 'factor', moved by 'shift'."""

    def point(p):
        return ((p[0] + dx) * factor + shift[0], (p[1] + dy) * factor + shift[1])

    def place(item):
        kind = item[0]
        if kind == "circle":
            return ("circle", point(item[1]), item[2] * factor)
        if kind == "arc":
            return ("arc", point(item[1]), item[2] * factor, item[3], item[4])
        if kind == "ellipse":
            return ("ellipse", point(item[1]), (item[2][0] * factor, item[2][1] * factor), item[3], item[4], item[5])
        return ("polyline", [point(p) for p in item[1]], item[2])

    return place


# --------------------------------------------------------------------------- #
# The sheet                                                                   #
# --------------------------------------------------------------------------- #


class Sheet:
    """What is drawn on a sheet 'width' by 'height' millimetres: '(layer, primitive, group)' in drawing order.

    A primitive is what 'primitives' answers, or '("fill", points)' (a filled
    polygon), or '("text", polylines, stroke width, text)'. A group is a
    dimension - '{"kind", "text", "value"}' - or None.
    """

    def __init__(self, width, height, title=""):
        self.width = float(width)
        self.height = float(height)
        self.title = title
        self.items = []
        self.groups = []
        self.missing = []
        self._group = None
        # "Rendered by PartCAD", when it is drawn ('credit'): its colour and
        # stroke are its own, as on every picture.
        self.credit_color = "#808080"
        self.credit_width = 0.0

    def begin(self, kind, text, value):
        self.groups.append({"kind": kind, "text": text, "value": float(value)})
        self._group = len(self.groups) - 1

    def end(self):
        self._group = None

    def add(self, layer, items):
        for item in items:
            self.items.append((layer, item, self._group))

    def line(self, layer, a, b):
        self.add(layer, [("polyline", [tuple(a), tuple(b)], False)])

    def polyline(self, layer, points, closed=False):
        self.add(layer, [("polyline", [tuple(p) for p in points], closed)])

    def fill(self, layer, points):
        self.add(layer, [("fill", [tuple(p) for p in points])])

    def credit(self, lines, width):
        """Draw the credit line: 'lines', polylines on paper, stroked 'width' wide (see 'credit.on_sheet')."""
        import credit

        self.credit_color = credit.COLOR_HEX
        self.credit_width = float(width)
        self.items.append(
            (CREDIT, ("text", [[tuple(p) for p in line] for line in lines], float(width), credit.TEXT), None)
        )

    def text(self, layer, text, origin, height, direction):
        """'text' in 'stroke_text', its baseline from 'origin' along 'direction', its capitals 'height' high."""
        across = (-direction[1], direction[0])
        lines = [
            [
                (
                    origin[0] + (u * direction[0] + v * across[0]) * height,
                    origin[1] + (u * direction[1] + v * across[1]) * height,
                )
                for u, v in line
            ]
            for line in stroke_text.polylines(text)
        ]
        for char in stroke_text.missing(text):
            if char not in self.missing:
                self.missing.append(char)
        # ISO 3098: a letter's strokes are a tenth of its height.
        self.add(layer, [("text", lines, height / 10.0, text)])


# --------------------------------------------------------------------------- #
# SVG                                                                         #
# --------------------------------------------------------------------------- #


def number(value):
    """A number as the sheet writes it: to 'PRECISION' places, no trailing zeros, no negative zero."""
    text = ("%.*f" % (PRECISION, value)).rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def svg(sheet):
    """The sheet as the text of an SVG: millimetres, the paper white, a group per layer and per dimension."""
    height = sheet.height

    def xy(point):
        return "%s,%s" % (number(point[0]), number(height - point[1]))

    def path(points, closed):
        return "M " + " L ".join(xy(p) for p in points) + (" Z" if closed else "")

    def element(item):
        kind = item[0]
        if kind == "circle":
            (cx, cy), radius = item[1], item[2]
            return '<circle cx="%s" cy="%s" r="%s" />' % (number(cx), number(height - cy), number(radius))
        if kind == "arc":
            (cx, cy), radius, start, end = item[1], item[2], item[3], item[4]
            a = (cx + radius * math.cos(math.radians(start)), cy + radius * math.sin(math.radians(start)))
            b = (cx + radius * math.cos(math.radians(end)), cy + radius * math.sin(math.radians(end)))
            # Counterclockwise with y up is clockwise with y down: sweep 0.
            return '<path d="M %s A %s,%s 0 %d,0 %s" />' % (
                xy(a),
                number(radius),
                number(radius),
                1 if end - start > 180.0 else 0,
                xy(b),
            )
        if kind == "ellipse":
            (mx, my), ratio, start, end = item[2], item[3], item[4], item[5]
            major = math.hypot(mx, my)
            # Turned as the sheet is: y down, so the angle is the other way.
            turn = number(-math.degrees(math.atan2(my, mx)))
            radii = "%s,%s %s" % (number(major), number(major * ratio), turn)
            if end - start >= 2 * math.pi - 1e-9:
                # Whole: two halves, an arc's ends being where it starts and stops.
                a, b = ellipse_point(item, start), ellipse_point(item, start + math.pi)
                return '<path d="M %s A %s 0,0 %s A %s 0,0 %s" />' % (xy(a), radii, xy(b), radii, xy(a))
            a, b = ellipse_point(item, start), ellipse_point(item, end)
            return '<path d="M %s A %s %d,0 %s" />' % (xy(a), radii, 1 if end - start > math.pi else 0, xy(b))
        if kind == "fill":
            return '<path d="%s" fill="%s" stroke="none" />' % (path(item[1], True), INK)
        if kind == "text":
            return '<path d="%s" stroke-width="%s" />' % (
                " ".join(path(line, False) for line in item[1]),
                number(item[2]),
            )
        return '<path d="%s" />' % path(item[1], item[2])

    out = [
        '<?xml version="1.0" encoding="UTF-8" standalone="no"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" width="%smm" height="%smm" viewBox="0 0 %s %s">'
        % (number(sheet.width), number(sheet.height), number(sheet.width), number(sheet.height)),
    ]
    if sheet.title:
        # What XML cannot hold was left out of the request already, and said
        # ('render_draft.sheet_of'); this is the writer's own guarantee.
        out.append("  <title>%s</title>" % escape(xml_text.allowed(sheet.title)))
    out.append(
        '  <rect x="0" y="0" width="%s" height="%s" fill="%s" stroke="none" />'
        % (number(sheet.width), number(sheet.height), PAPER)
    )
    for layer in LAYERS:
        items = [(item, group) for name, item, group in sheet.items if name == layer]
        if not items:
            continue
        style = 'fill="none" stroke="%s" stroke-width="%s" stroke-linecap="round" stroke-linejoin="round"' % (
            sheet.credit_color if layer == CREDIT else INK,
            number(sheet.credit_width if layer == CREDIT else WIDTHS[layer]),
        )
        if layer in DASHES:
            style += ' stroke-dasharray="%s"' % " ".join(number(dash) for dash in DASHES[layer])
        out.append('  <g id="%s" %s>' % (layer.lower().replace(" ", "-"), style))
        open_group = None
        for item, group in items:
            if group != open_group:
                if open_group is not None:
                    out.append("    </g>")
                if group is not None:
                    said = sheet.groups[group]
                    out.append(
                        '    <g class="dimension" data-dimension=%s data-text=%s data-value="%s">'
                        % (
                            quoteattr(xml_text.allowed(said["kind"])),
                            quoteattr(xml_text.allowed(said["text"])),
                            repr(round(said["value"], 6)),
                        )
                    )
                open_group = group
            out.append(("      " if group is not None else "    ") + element(item))
        if open_group is not None:
            out.append("    </g>")
        out.append("  </g>")
    out.append("</svg>")
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- #
# DXF                                                                         #
# --------------------------------------------------------------------------- #

# The DXF version written: AutoCAD 2010, as '//builtin/render' writes.
DXF_VERSION = "R2010"
# The two dashed line types, by the name they are written under: as DXF states
# a pattern - its length, then each dash, a gap negative.
LINETYPES = {
    HIDDEN: ("PARTCAD_ISO_DASHED", "ISO 128 dashed __ __ __", [3.75, 3.0, -0.75]),
    CENTRE: (
        "PARTCAD_ISO_LONG_DASH_DOT",
        "ISO 128 long dashed dotted ____ . ____ .",
        [7.625, 6.0, -0.75, 0.125, -0.75],
    ),
}


def dxf(sheet, path, reproducible=False):
    """Write the sheet as a DXF at 'path': millimetres of paper, a layer for each of its layers, curves as curves.

    'reproducible' writes the fixed creation time and GUIDs ezdxf has for that
    in place of the clock's, as '//builtin/render''s DXF does.
    """
    import ezdxf

    # Set before the document is made, which is when ezdxf stamps it with the
    # clock and a fresh pair of GUIDs, and put back after it is saved: several
    # files are written in one process.
    before = ezdxf.options.write_fixed_meta_data_for_testing  # pyright: ignore[reportPrivateImportUsage]
    ezdxf.options.write_fixed_meta_data_for_testing = bool(reproducible)  # pyright: ignore[reportPrivateImportUsage]
    try:
        _write_dxf(ezdxf.new(DXF_VERSION), sheet, path)  # pyright: ignore[reportPrivateImportUsage]
    finally:
        ezdxf.options.write_fixed_meta_data_for_testing = before  # pyright: ignore[reportPrivateImportUsage]


def _write_dxf(document, sheet, path):
    import ezdxf.colors
    import line_weights

    header = document.header
    header["$INSUNITS"] = 4
    header["$MEASUREMENT"] = 1
    header["$LWDISPLAY"] = 1
    header["$EXTMIN"] = (0.0, 0.0, 0.0)
    header["$EXTMAX"] = (sheet.width, sheet.height, 0.0)
    header["$LIMMIN"] = (0.0, 0.0)
    header["$LIMMAX"] = (sheet.width, sheet.height)
    # The layers that hold something, as the SVG has a group for each and no
    # other: an exported sheet, which draws no credit, has no "Credit" layer
    # left empty in its table (review M8).
    used = [layer for layer in LAYERS if any(name == layer for name, _item, _group in sheet.items)]
    for layer, (name, description, pattern) in LINETYPES.items():
        if layer in used:
            document.linetypes.add(name, pattern=pattern, description=description)
    for layer in used:
        attributes: dict[str, Any] = {"color": 7, "lineweight": line_weights.dxf_weight(WIDTHS[layer])}
        if layer in LINETYPES:
            attributes["linetype"] = LINETYPES[layer][0]
        document.layers.add(layer, **attributes)
    if CREDIT in used:
        document.layers.get(CREDIT).rgb = tuple(int(sheet.credit_color[i : i + 2], 16) for i in (1, 3, 5))
    space = document.modelspace()
    # Saved, the header's extents and limits are the model space's own, which
    # nobody had set: '$EXTMIN' and '$EXTMAX' came out as 1e+20 and -1e+20.
    # The sheet is the paper, from its corner.
    space.dxf.extmin = (0.0, 0.0, 0.0)
    space.dxf.extmax = (sheet.width, sheet.height, 0.0)
    space.dxf.limmin = (0.0, 0.0)
    space.dxf.limmax = (sheet.width, sheet.height)

    def r(point):
        return (round(point[0], PRECISION), round(point[1], PRECISION))

    for layer, item, _group in sheet.items:
        attributes = {"layer": layer}
        kind = item[0]
        if kind == "circle":
            space.add_circle(r(item[1]), round(item[2], PRECISION), dxfattribs=attributes)
        elif kind == "arc":
            space.add_arc(
                r(item[1]),
                round(item[2], PRECISION),
                round(item[3], 6) % 360.0,
                round(item[4], 6) % 360.0,
                dxfattribs=attributes,
            )
        elif kind == "ellipse":
            start, end = item[4], item[5]
            if end - start >= 2 * math.pi - 1e-9:
                start, end = 0.0, 2 * math.pi
            space.add_ellipse(
                r(item[1]) + (0.0,),
                major_axis=r(item[2]) + (0.0,),
                ratio=round(item[3], 9),
                start_param=round(start % (2 * math.pi), 9),
                end_param=round(end % (2 * math.pi), 9) or 2 * math.pi,
                dxfattribs=attributes,
            )
        elif kind == "fill":
            space.add_solid([r(p) for p in item[1]], dxfattribs=attributes)
        elif kind == "text":
            attributes["lineweight"] = line_weights.dxf_weight(item[2])
            if layer == CREDIT:
                attributes["true_color"] = ezdxf.colors.rgb2int(document.layers.get(CREDIT).rgb)
            for line in item[1]:
                space.add_lwpolyline([r(p) for p in line], dxfattribs=attributes)
        else:
            space.add_lwpolyline([r(p) for p in item[1]], close=bool(item[2]), dxfattribs=attributes)
    document.saveas(path)
