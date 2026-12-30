#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The built-in G-code route implementation (see '//builtin/cam' in partcad.yaml).

What it produces is a 2.5D route: the object's outline, offset by the radius of
the cutter, cut at a series of depths. That is what a CNC router does to sheet
goods and what a mill does to a plate, and it is arithmetic on the object's own
geometry rather than a simulation of anything - which is why PartCAD ships it,
where it ships no solver.

The outline is a **section**, taken at the bottom of the cut. For a prismatic
object - a panel, a plate, a gasket, anything cut out of stock of one thickness
- that is the same outline at every depth and there is nothing more to say. For
an object whose cross-section changes over the cut, no single outline is right:
following the widest gouges nothing but leaves material, following the narrowest
cuts into the part. This one follows the bottom and says so, as a warning naming
how much the two ends of the cut differ by, because a route produced from an
outline the user did not expect is the one failure that looks like a success all
the way to the machine.

The three operations differ in which side of that outline the tool runs on:

    'profile'   outward by the tool's radius on the outer boundary, inward on
                every hole. The object survives the cut at its nominal size.
                Holes are cut first, so that the part is still held by its stock
                while they are.
    'pocket'    inward by the tool's radius, and then inward again by
                'stepover' of the tool's diameter until nothing is left. Emitted
                innermost ring first, so the wall is cut last and by a tool that
                is only engaged on one side.
    'engrave'   along the outline itself, offset by nothing. What a V-bit or a
                drag knife does.

Every curve is emitted as G1 moves within 'tolerance' of the true curve, rather
than as G2/G3 arcs. An arc word is only an arc while the plane it was written in
survives the post-processor, and 'tolerance' is one number that says exactly what
the approximation costs; two of them (the arc and the tolerance) say less.

The file is byte-stable by construction: nothing in it is a timestamp, a host
name or a version, so the same object and the same parameters produce the same
bytes on any machine. That is what makes a route something a repository can hold
and a reviewer can diff.
"""

import math
import os
import sys
from typing import Any

# Pinned before the CAD imports below, which load OCP and with it VTK's bundled
# copy of expat: see the note in ocp_serialize, and 'render_svg.py', which needs
# this for the same reason.
import pyexpat  # noqa: F401

import build123d as b3d

sys.path.append(os.path.dirname(__file__))
import wrapper_common

# What this implementation reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again.
CACHE_VERSION = 1

# Millimetres per inch. The request is in millimetres whatever the configuration
# was written in (see 'partcad.cam'), so this is only ever used on the way out.
MM_PER_INCH = 25.4

# Two points closer than this are the same point, as far as a cutting move goes.
# A micron: finer than any router positions to, and coarser than the noise an
# offset leaves where two edges meet.
TOLERANCE = 1e-6

# How far the section at the top of the cut may differ in area from the one at
# the bottom before the object is called non-prismatic, as a fraction. One
# percent is under what a fillet at the edge of a panel costs and over what
# floating-point noise in two independent sections does.
PRISMATIC_TOLERANCE = 0.01

# How far inside each end of the cut the two sections are taken, as a fraction
# of the cut depth. Sectioning a solid exactly at its own top or bottom face is
# a degenerate intersection, and what comes back from one is not reliably the
# face: a hair inside is the whole of the trick.
SECTION_INSET = 1e-3

# The most rings a pocket may be cleared with, as a multiple of the number the
# stepover implies. A pocket is cleared by offsetting inward until the offset
# comes back empty, and "empty" is the offsetting library's judgement rather
# than ours - so the loop needs a bound that does not depend on it agreeing.
POCKET_RING_LIMIT = 4


def _shape(wrapped):
    """A build123d object around the raw OCCT shape the request carries.

    The same trick '//builtin/render/render_svg.py' uses: build123d has no
    public constructor from a 'TopoDS_Shape', so a throwaway solid is made and
    its 'wrapped' replaced.
    """
    obj = b3d.Solid.make_box(1, 1, 1)
    obj.wrapped = wrapped
    return obj


def _faces_at(obj, z):
    """The object's cross-section at one height, as faces.

    An empty list is an answer rather than a failure: a Z above or below the
    object has no section, and the caller says what that means where it knows
    what it was asking.
    """
    try:
        return list(b3d.section(obj, b3d.Plane.XY.offset(z)).faces())
    except Exception:
        # A section that OCCT cannot take is one there is nothing at. Treated as
        # empty so that the caller's own message - which knows the depth, the
        # object and what it was for - is what the user reads.
        return []


def _face_wires(faces):
    """Every outline of a section's faces, outer and inner alike."""
    return [wire for face in faces for wire in [face.outer_wire()] + list(face.inner_wires())]


class _Slicer:
    """An object's outlines at one height after another: a print's layers.

    `_faces_at` intersects the whole object with a plane, and that costs as
    much for every face the plane misses as for the ones it crosses: a
    triangulated STEP of 8000 faces took a second a layer, 11 minutes for its
    645 layers. A layer's outline is made only of the faces whose heights span
    it, so this notes the heights each face spans once, and sections only
    those -- the same intersection, of the same surfaces, by the same plane,
    and so the same region (`cam_fff.section` adds the wires even-odd either
    way): 35 seconds for the same part.

    It gives back the section's wires rather than its faces, which is all a
    print reads. A layer whose wires do not all close -- a design that is not
    a closed solid, a plane through a seam OCCT cannot follow -- is sectioned
    the old way instead, so that the slow path is still the one that decides
    what such a layer is.
    """

    def __init__(self, obj):
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib

        self.obj = obj
        self.spans = []
        for face in obj.faces():
            box = Bnd_Box()
            BRepBndLib.Add_s(face.wrapped, box, False)
            if box.IsVoid():
                # A face with no bounds is one this cannot place, so it is
                # in every layer and the section says where it is.
                self.spans.append((-math.inf, math.inf, face.wrapped))
                continue
            _, _, low, _, _, high = box.Get()
            self.spans.append((low, high, face.wrapped))

    def wires_at(self, z):
        """The object's outlines at height z, as wires; an empty list where it has none."""
        from OCP.BRep import BRep_Builder
        from OCP.TopoDS import TopoDS_Compound

        compound = TopoDS_Compound()
        builder = BRep_Builder()
        builder.MakeCompound(compound)
        crossed = 0
        for low, high, face in self.spans:
            if low - TOLERANCE <= z <= high + TOLERANCE:
                builder.Add(compound, face)
                crossed += 1
        if not crossed:
            return []
        wires = self._section(compound, z)
        if wires is None:
            return _face_wires(_faces_at(self.obj, z))
        return wires

    @staticmethod
    def _section(compound, z):
        """The closed wires a horizontal plane at z cuts from these faces, or None for "ask `_faces_at`"."""
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
        from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
        from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
        from OCP.TopAbs import TopAbs_EDGE
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopoDS import TopoDS
        from OCP.TopTools import TopTools_HSequenceOfShape

        try:
            cut = BRepAlgoAPI_Section(compound, gp_Pln(gp_Pnt(0.0, 0.0, z), gp_Dir(0.0, 0.0, 1.0)), False)
            cut.Build()
            if not cut.IsDone():
                return None
            edges = TopTools_HSequenceOfShape()
            explorer = TopExp_Explorer(cut.Shape(), TopAbs_EDGE)
            while explorer.More():
                edges.Append(explorer.Current())
                explorer.Next()
            if edges.Length() == 0:
                # The faces' bounds reach z and the faces do not: nothing there.
                return []
            joined = TopTools_HSequenceOfShape()
            ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(edges, TOLERANCE, False, joined)
            wires = []
            for index in range(1, joined.Length() + 1):
                wire = b3d.Wire(TopoDS.Wire_s(joined.Value(index)))  # pyright: ignore[reportAttributeAccessIssue]
                if (wire.start_point() - wire.end_point()).length > TOLERANCE:
                    return None
                wires.append(wire)
            return wires
        except Exception:
            return None


def _planar_faces(obj):
    """An object that is already flat, as the faces it is made of.

    A sketch has no thickness to section: its faces *are* the outline, and
    asking for a cross-section of something that lies in the plane you are
    cutting it with is a degenerate intersection. This is that case.
    """
    return [face for face in obj.faces() if face.area > 0]


def _edge_points(edge, tolerance):
    """One edge as a list of (x, y), within 'tolerance' of the true curve.

    A straight edge is its two ends and nothing else - a line needs no
    approximating, and a linearized one is bytes rather than accuracy.
    """
    if edge.geom_type == b3d.GeomType.LINE:
        start, end = edge.start_point(), edge.end_point()
        return [(start.X, start.Y), (end.X, end.Y)]

    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection

    adaptor = BRepAdaptor_Curve(edge.wrapped)
    sampler = GCPnts_QuasiUniformDeflection(adaptor, tolerance)
    if not sampler.IsDone() or sampler.NbPoints() < 2:
        # Nothing was sampled, so fall back to the ends. A curve that cannot be
        # sampled is one whose chord is the best available answer, and an edge
        # dropped from the path would be a gouge.
        start, end = edge.start_point(), edge.end_point()
        return [(start.X, start.Y), (end.X, end.Y)]

    points = [(sampler.Value(i).X(), sampler.Value(i).Y()) for i in range(1, sampler.NbPoints() + 1)]

    # The sampler follows the underlying curve's parametrization, which is not
    # the edge's orientation: an edge the wire traverses backwards comes back
    # sampled forwards. Whichever end of the samples is nearer the edge's own
    # start point is the end the wire starts from.
    start = edge.start_point()
    if _distance(points[0], (start.X, start.Y)) > _distance(points[-1], (start.X, start.Y)):
        points.reverse()
    return points


def _distance(a, b):
    """Plane distance between two (x, y) points."""
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _ordered_edges(wire):
    """A wire's edges in the order it traverses them, each turned the way it goes.

    What build123d's `Wire.order_edges()` answers, without its sort: that finds
    where along the wire each edge lies by projecting the edge's centre onto
    the whole wire, which costs the wire's every edge for each of its edges --
    a third of a second for one layer of a triangulated print, and more than
    the section itself. `Wire.edges()` is already in that order (it walks the
    wire with `BRepTools_WireExplorer`, as the wire's own parametrization
    does), so turning each edge to start where the last one ended, by the same
    rule and tolerance, is all that is left. Edges that do not follow on from
    one another that way are handed to `order_edges()` after all.
    """
    edges = wire.edges()
    ordered = edges[:1]
    for edge in edges[1:]:
        end = ordered[-1] @ 1
        if (end - edge @ 0).length < b3d.geometry.TOLERANCE:  # pyright: ignore[reportAttributeAccessIssue]
            ordered.append(edge)
        elif (end - edge @ 1).length < b3d.geometry.TOLERANCE:  # pyright: ignore[reportAttributeAccessIssue]
            ordered.append(edge.reversed())
        else:
            return wire.order_edges()
    return ordered


def _wire_points(wire, tolerance):
    """One closed wire as the polyline a machine cuts, first point repeated last.

    '_ordered_edges()' is what makes this a path rather than a set: it hands
    the edges back in the order the wire traverses them, each oriented the way
    the wire goes through it.
    """
    points = []
    for edge in _ordered_edges(wire):
        segment = _edge_points(edge, tolerance)
        if points and _distance(points[-1], segment[0]) <= TOLERANCE:
            # The edges meet, so the shared point is one point and not two.
            segment = segment[1:]
        points.extend(segment)

    if len(points) > 1 and _distance(points[0], points[-1]) <= TOLERANCE:
        points = points[:-1]
    if len(points) < 2:
        return []
    # Closed: a contour that does not come back to where it started leaves an
    # uncut sliver exactly where the tool entered.
    return points + [points[0]]


def _signed_area(points):
    """Twice the signed area of a closed polyline. Positive is anticlockwise."""
    total = 0.0
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        total += x0 * y1 - x1 * y0
    return total


def _oriented(points, clockwise):
    """The same closed path, traversed the way the cut wants it.

    Which way round a contour is cut is climb milling or conventional milling,
    and the difference is real: it decides which side of the tool the chip comes
    off and which edge of the two is the finished one. A right-hand cutter
    climbs when the material is on its right, which is clockwise around the
    outside of a part and anticlockwise around the inside of a hole.
    """
    if (_signed_area(points) < 0) == bool(clockwise):
        return points
    return list(reversed(points))


def _offset(wire, amount, tolerance):
    """One wire offset by 'amount', or None where nothing is left of it.

    A negative offset eventually consumes the wire, and how it reports that
    depends on the geometry: an exception, nothing at all, or something too
    small to cut. All three mean the same thing here - the pocket is cleared -
    so all three come back as None.
    """
    if abs(amount) <= TOLERANCE:
        return wire
    try:
        offset = wire.offset_2d(amount, kind=b3d.Kind.ARC)
    except Exception:
        return None
    if offset is None:
        return None
    try:
        if offset.length <= tolerance:
            return None
    except Exception:
        return None
    return offset


def _profile_paths(faces, radius, tolerance):
    """The contours a profile cut follows: every hole, then every outer boundary.

    Holes first, and not as a matter of taste. A profile cut ends by separating
    the part from its stock, and every hole cut after that is cut in something
    that is no longer held. That is what the group number carries (see
    '_sorted_paths'): 0 is cut before 1, whatever order the faces came back in.
    """
    paths = []
    for face in faces:
        for wire in face.inner_wires():
            # Inward, into the hole: the path is smaller than the hole by the
            # tool's radius, so the hole comes out the size it was drawn.
            offset = _offset(wire, -radius, tolerance)
            if offset is None:
                raise Exception(
                    "A hole of this object is no larger than the %.3f mm tool: "
                    "there is no path around the inside of it" % (radius * 2)
                )
            paths.append((offset, True, 0))
        offset = _offset(face.outer_wire(), radius, tolerance)
        if offset is None:
            raise Exception("The outline of this object could not be offset by the tool's radius")
        paths.append((offset, False, 1))
    return paths


def _pocket_paths(faces, radius, stepover, tolerance):
    """The rings a pocket is cleared with, innermost first.

    Innermost first so that the wall is the last thing cut, by a tool that is
    engaged on one side rather than buried in a slot. The first ring generated
    is the one against the wall, so the list is built outside in and handed back
    reversed.
    """
    paths = []
    for face in faces:
        if face.inner_wires():
            # An island inside a pocket is material that has to be left, and
            # leaving it means knowing where the rings must stop rather than
            # where they run out. Refused rather than cut through: a route that
            # machines away a boss nobody meant to lose is the kind of answer
            # that is only discovered on the machine.
            raise Exception(
                "This object's outline has a hole in it, which would be an island in the middle of the pocket. "
                "'operation: pocket' clears a simple outline; cut the island as a 'profile' of its own"
            )

        outer = face.outer_wire()
        rings = []
        # The offsets go 'radius', 'radius + step', 'radius + 2*step'... until
        # the wire is used up. The bound is what stops a stepover of a
        # thousandth of a millimetre from running until the machine does.
        step = max(stepover, tolerance)
        size = face.bounding_box().size
        limit = int(POCKET_RING_LIMIT * (max(size.X, size.Y) / step + 1))
        amount = radius
        for _ in range(limit):
            offset = _offset(outer, -amount, tolerance)
            if offset is None:
                break
            rings.append(offset)
            amount += step
        if not rings:
            raise Exception(
                "This object's outline is no wider than the %.3f mm tool: nothing can be cleared" % (radius * 2)
            )
        # Reversed, so that group 0 is the innermost ring and the wall is cut
        # last. Two pockets in one section clear ring by ring together, which is
        # the same tool at the same depth either way.
        paths.extend((ring, True, index) for index, ring in enumerate(reversed(rings)))
    return paths


def _engrave_paths(faces):
    """Every contour of the outline, followed exactly.

    No offset, so the diameter of the tool says nothing about where it goes -
    which is what a V-bit and a drag knife want, and what makes this the one
    operation whose path is the object's own geometry.
    """
    paths = []
    for face in faces:
        paths.extend((wire, True, 0) for wire in face.inner_wires())
        paths.append((face.outer_wire(), False, 1))
    return paths


def _sorted_paths(paths):
    """The paths in the order they are cut in.

    The group each path carries is the order its operation asked for -- holes
    before outlines, innermost pocket ring before the wall -- and it is what
    sorts first, because that order is about the part surviving the cut rather
    than about tidiness. Position breaks ties within a group, and only there:
    the faces and wires of a section come back in whatever order the modelling
    kernel built them, and two runs over one object have to produce one file.
    """
    return sorted(
        paths,
        key=lambda path: (
            path[2],
            round(min(point[0] for point in path[0]), 6),
            round(min(point[1] for point in path[0]), 6),
        ),
    )


class Program:
    """The G-code file, accumulated a line at a time.

    Every coordinate goes through 'number()', which is where the output units
    and the precision are applied - once, in one place, so that a file cannot
    come out with its depths in millimetres and its moves in inches.
    """

    def __init__(self, units, precision, comments, semicolons=False):
        self.lines = []
        # A printer's firmware reads a comment from a ';' on, and most of them
        # take a '(' for a command they do not know.
        self.semicolons = bool(semicolons)
        self.scale = 1.0 / MM_PER_INCH if units == "in" else 1.0
        self.precision = int(precision)
        self.comments = bool(comments)
        self.cut_length = 0.0
        self._where = None

    def number(self, value):
        """One length, in the file's units, at the file's precision."""
        # '+ 0.0' turns a negative zero into a zero: '-0.000' is the same place
        # as '0.000' and a diff that says otherwise is noise.
        return "%.*f" % (self.precision, round(value * self.scale, self.precision) + 0.0)

    def feed(self, value):
        """One feed rate, in the file's units per minute.

        Not 'number()': a feed is not a coordinate, and the precision a
        coordinate needs writes '1200.000' where every machine, sender and
        operator writes '1200'. Trailing zeros are dropped for the same reason.
        """
        text = "%.1f" % (value * self.scale)
        return text[:-2] if text.endswith(".0") else text

    def comment(self, text):
        if self.comments and self.semicolons:
            self.lines.append("; %s" % " ".join(text.split()))
        elif self.comments:
            # Parentheses are RS-274's own comment, and the one every controller
            # reads. A ')' inside would end it early, so it cannot travel.
            self.lines.append("(%s)" % text.replace("(", "[").replace(")", "]"))

    def code(self, line):
        self.lines.append(line)

    def rapid_z(self, z):
        self.code("G0 Z%s" % self.number(z))
        self._where = None

    def rapid_xy(self, point):
        self.code("G0 X%s Y%s" % (self.number(point[0]), self.number(point[1])))
        self._where = point

    def plunge(self, z, feed):
        self.code("G1 Z%s F%s" % (self.number(z), self.feed(feed)))

    def cut_to(self, point, feed=None) -> bool:
        """One cutting move, dropped if it goes nowhere. True when one was written.

        A contour offset from a wire with several edges meeting at a tangent
        carries points a micron apart, and a move to where the tool already is
        is a line in the file and a dwell on the machine.

        The answer matters because of what carries the feed. A pass writes 'F'
        on its first cutting move and on none of the others, so a caller that
        counts a dropped move as that first one writes no 'F' at all -- and the
        controller keeps the feed from the 'G1 Z' that plunged into the work,
        cutting the whole contour at the plunge rate. Whether the move happened
        is the only thing that can settle it, and only this knows.
        """
        if self._where is not None:
            distance = _distance(self._where, point)
            if distance <= TOLERANCE:
                return False
            self.cut_length += distance
        word = "" if feed is None else " F%s" % self.feed(feed)
        self.code("G1 X%s Y%s%s" % (self.number(point[0]), self.number(point[1]), word))
        self._where = point
        return True

    def text(self):
        # A trailing newline, and Unix line endings: a G-code file is read by
        # senders, editors and diffs, and all three want the same thing.
        return "\n".join(self.lines) + "\n"


def _require(request, key, what):
    """One numeric parameter of the job, or a refusal naming where to set it."""
    value = request.get(key)
    if value is None:
        raise Exception(
            "No '%s' is configured. Set it in this object's 'manufacturing:' section, or for every object of "
            "the package in the package's 'cam: <file type>:' section" % what
        )
    return float(value)


def _cnc(request, obj, units):
    """The route a CNC router or mill cuts: contours, offset, at stepped depths.

    What `pc cam` has always written, and what a `subtractive` part that names
    no machine still gets -- unchanged, byte for byte, which is the point.
    """
    # Every default below is written as 'or <default>' rather than as the
    # second argument of 'get'. A layer that declares a key with nothing
    # under it ('stepover:' on its own) parses as None, and None is a value
    # 'get' hands back happily and 'float()' dies on - so a package that
    # blanks a parameter would otherwise take down every object it covers
    # rather than falling back to what it blanked. 'comments' is the one
    # exception, because 'false' is a real answer there and 'or' would
    # overrule it.
    operation = str(request.get("operation") or "profile").lower()
    if operation not in ("profile", "pocket", "engrave"):
        raise Exception("'operation' is 'profile', 'pocket' or 'engrave', not %r" % request.get("operation"))

    direction = str(request.get("direction") or "climb").lower()
    if direction not in ("climb", "conventional"):
        raise Exception("'direction' is 'climb' or 'conventional', not %r" % request.get("direction"))

    tool = _require(request, "diameter", "diameter")
    radius = tool / 2.0
    feed = _require(request, "feed", "feed")
    plunge = float(request.get("plunge") or feed)
    # A clearance, not a coordinate: how far *above the top of the object*
    # the tool travels between contours. The absolute height it becomes is
    # computed once the object's own top is known, below. Writing it out as
    # an absolute Z instead would be right only for an object whose top
    # happens to sit at Z0 and a crash into the work for every other one.
    safe_clearance = _require(request, "safe_z", "safe_z")
    depth_per_pass = _require(request, "depth_per_pass", "depth_per_pass")
    stepover = float(request.get("stepover") or 0.5) * tool
    tolerance = float(request.get("tolerance") or 0.01)
    speed = request.get("speed")

    box = obj.bounding_box()
    top = box.max.Z
    height = box.max.Z - box.min.Z
    on_stock = request.get(STOCK_BOX_KEY)
    if height <= TOLERANCE and on_stock:
        # A drawing followed on the stock it is cut from: the cut starts at the
        # top of the stock and, unless the part says, goes through it.
        top = on_stock[1]
        if request.get("depth") is None:
            request = dict(request)
            request["depth"] = on_stock[1] - on_stock[0]

    warnings = []
    depth = request.get("depth")
    if depth is None:
        if height <= TOLERANCE:
            # A sketch, or anything else with no thickness. There is nothing
            # to cut *through*, so how deep to go is not something the object
            # can answer and not something to guess.
            raise Exception(
                "This object is flat, so there is no thickness to cut through: set 'depth:' in its "
                "'manufacturing:' section"
            )
        depth = height
    depth = float(depth)
    if depth > height + TOLERANCE and height > TOLERANCE:
        warnings.append(
            "the cut is %.3f mm deep and the object is %.3f mm thick, so it goes %.3f mm past the bottom of it"
            % (depth, height, depth - height)
        )

    if height <= TOLERANCE:
        # Flat: the faces are the outline, and there is nothing to section.
        faces = _planar_faces(obj)
    else:
        inset = max(depth * SECTION_INSET, TOLERANCE)
        bottom_of_cut = max(top - depth + inset, box.min.Z + inset)
        faces = _faces_at(obj, bottom_of_cut)
        top_faces = _faces_at(obj, top - inset)
        if faces and top_faces:
            bottom_area = sum(face.area for face in faces)
            top_area = sum(face.area for face in top_faces)
            largest = max(bottom_area, top_area)
            if largest > 0 and abs(top_area - bottom_area) / largest > PRISMATIC_TOLERANCE:
                warnings.append(
                    "the outline changes over the depth of the cut (%.1f mm2 at the top, %.1f mm2 at the bottom); "
                    "this route follows the one at the bottom" % (top_area, bottom_area)
                )

    if not faces:
        raise Exception("This object has no outline to cut: its cross-section at the bottom of the cut is empty")

    if operation == "profile":
        wires = _profile_paths(faces, radius, tolerance)
    elif operation == "pocket":
        wires = _pocket_paths(faces, radius, stepover, tolerance)
    else:
        wires = _engrave_paths(faces)

    paths = []
    for wire, inside, group in wires:
        points = _wire_points(wire, tolerance)
        if len(points) < 3:
            continue
        # Climb means the material on the tool's right: clockwise around the
        # outside of the part, anticlockwise around the inside of a hole or
        # a pocket. Conventional is the other way round, both times.
        clockwise = (direction == "climb") != bool(inside)
        paths.append((_oriented(points, clockwise), inside, group))
    if not paths:
        raise Exception("This object's outline produced no cutting path")

    passes = max(1, int(math.ceil(depth / depth_per_pass - 1e-9)))
    depths = [top - min(depth, depth_per_pass * (index + 1)) for index in range(passes)]
    safe_height = top + safe_clearance

    comments = request.get("comments")
    program = Program(units, request.get("precision") or 3, True if comments is None else bool(comments))
    program.comment("PartCAD route")
    name = request.get("shape_name")
    package = request.get("package_name")
    if name:
        program.comment("object: %s" % ("%s:%s" % (package, name) if package else name))
    program.comment(
        "operation: %s %s, tool %s, depth %s in %d passes"
        % (operation, direction, program.number(tool), program.number(depth), passes)
    )
    program.comment("units: %s" % ("millimeters" if units == "mm" else "inches"))

    program.code("G21" if units == "mm" else "G20")
    program.code("G90")
    program.code("G17")
    program.code("G94")
    if speed:
        program.code("M3 S%d" % int(float(speed)))
    program.rapid_z(safe_height)

    for points, _inside, _group in _sorted_paths(paths):
        program.rapid_xy(points[0])
        for z in depths:
            program.plunge(z, plunge)
            first = True
            for point in points[1:]:
                # Still 'first' until a move is actually written: a dropped
                # one must not consume the pass's feed word (see 'cut_to').
                if program.cut_to(point, feed if first else None):
                    first = False
            # Back at the start of the contour, which is where the next
            # pass plunges from - so there is nothing to move before it.
        program.rapid_z(safe_height)

    if speed:
        program.code("M5")
    program.code("M30")

    return (
        program,
        warnings,
        {
            "machine": "cnc",
            "operation": operation,
            "paths": len(paths),
            "passes": passes,
            "depth": depth,
            "cut_length": program.cut_length,
            # What the tool takes away, for the product ('cam_product.removal');
            # taken out of the stats before they are reported.
            REMOVAL_KEY: {
                "paths": [(points, bool(inside)) for points, inside, _group in paths],
                "radius": radius,
                "bottom": top - depth,
                "top": top,
                "operation": operation,
            },
        },
    )


def _orient(obj, tool_axis_vector):
    """'obj' turned into the machine's frame (see '_orientation')."""
    rotation = _orientation(tool_axis_vector)
    return obj if rotation is None else rotation * obj


def _orientation(tool_axis_vector):
    """The shape as it sits on the machine, with the tool axis pointing down.

    Everything below this line works in the machine's own frame: Z is the tool
    axis, G17 is the plane the contours are in, and "the top of the object" is
    its highest Z. A part that declares it is cut along some other axis is not a
    different problem -- it is the same part fixtured differently -- so it is
    rotated into that frame once, here, and the rest of the file needs to know
    nothing about it.

    The default '-Z' is the identity, deliberately and testably: a part that
    names no machine, or names one that works the usual way down, produces
    exactly the bytes it produced before any of this existed.
    """
    if not tool_axis_vector:
        return None
    x, y, z = (float(component) for component in tool_axis_vector)
    length = math.sqrt(x * x + y * y + z * z)
    if length <= TOLERANCE:
        raise Exception("the tool axis is a zero vector")
    x, y, z = x / length, y / length, z / length

    # Already pointing down: nothing to do, and nothing to perturb.
    if abs(x) <= TOLERANCE and abs(y) <= TOLERANCE and z < 0:
        return None

    # The rotation that takes the declared axis onto -Z. Written as the six
    # axis cases rather than as a general rotation because these are the only
    # six a 'direction:' can name, and an exact quarter turn keeps coordinates
    # exact -- a general formula would put 6.123e-17 into a file that is
    # supposed to be byte-stable.
    # Each of these takes the declared axis onto -Z, and that is the whole of
    # what "correct" means here -- checked axis by axis in
    # 'test_every_tool_axis_is_rotated_onto_minus_z'. Getting the *sign* wrong
    # still puts the holes along Z, so a through hole and a symmetric part come
    # out identical either way and only the face the tool enters by differs.
    # That is why it is a blind hole that catches it.
    if abs(z) > 0.5:
        # +Z: the part is cut from below, so it is turned over.
        rotation = b3d.Rotation(180, 0, 0)
    elif abs(x) > 0.5:
        rotation = b3d.Rotation(0, 90, 0) if x > 0 else b3d.Rotation(0, -90, 0)
    else:
        rotation = b3d.Rotation(-90, 0, 0) if y > 0 else b3d.Rotation(90, 0, 0)
    return rotation


def _laser(request, obj, units):
    """The route a laser cutter follows: one pass, offset by half the kerf.

    A laser is not a cutter that happens to be thin. It differs from a router in
    three ways that the file has to reflect rather than approximate:

    * **It cuts through in one pass.** There is no depth stepping and no plunge,
      so `depth_per_pass` and `plunge` mean nothing here and are not read. The
      head stays at its focus height and the whole program is one Z.
    * **Its width is the kerf, not a tool diameter.** The offset that makes the
      part come out at its nominal size is half the kerf, and the kerf is a
      property of the machine and the material rather than of the job -- which
      is why it is declared in `manufacturing: laser:` and not in `cam:`. A part
      that names no kerf is cut on its outline, which is what a machine with a
      negligible one wants.
    * **The beam is gated rather than spun.** `M3 S<power>`/`M5` around each
      contour, with no spindle to start or stop.

    There is no `diameter:` here, and asking for one would be wrong: the cutter
    diameter that a router cannot be run without is a thing a laser does not
    have. `laser:` refuses the key outright for that reason.
    """
    tolerance = float(request.get("tolerance") or 0.01)
    feed = _require(request, "feed", "feed")
    power = request.get("power")
    kerf = float(request.get("kerf") or 0.0)
    if kerf < 0:
        raise Exception("'kerf' cannot be negative: %r" % request.get("kerf"))

    box = obj.bounding_box()
    top = box.max.Z
    height = box.max.Z - box.min.Z
    bottom = box.min.Z
    on_stock = request.get(STOCK_BOX_KEY)
    if height <= TOLERANCE and on_stock:
        # A drawing cut out of the stock it is on: through the stock.
        bottom, top = on_stock
        height = top - bottom

    warnings = []
    if box.max.Z - box.min.Z <= TOLERANCE:
        faces = _planar_faces(obj)
    else:
        # The outline halfway down. A laser's beam is very nearly parallel, so
        # the part it produces has the one cross-section all the way through --
        # and a part whose section changes is one this machine cannot make. The
        # check that says so is 'manufacturability-laser'; here the middle is
        # simply the most representative single answer.
        faces = _faces_at(obj, top - height / 2.0)
        top_faces = _faces_at(obj, top - max(height * SECTION_INSET, TOLERANCE))
        if faces and top_faces:
            middle_area = sum(face.area for face in faces)
            top_area = sum(face.area for face in top_faces)
            largest = max(middle_area, top_area)
            if largest > 0 and abs(top_area - middle_area) / largest > PRISMATIC_TOLERANCE:
                warnings.append(
                    "the outline changes over the thickness (%.1f mm2 at the top, %.1f mm2 halfway down); "
                    "a laser cuts one section through, so this route follows the middle one" % (top_area, middle_area)
                )
    if not faces:
        raise Exception("This object has no outline to cut: its cross-section is empty")

    # The same geometry a profile uses, with the beam's half-width in place of
    # the cutter's radius: outward around the part, inward around every hole.
    wires = _profile_paths(faces, kerf / 2.0, tolerance)

    direction = str(request.get("direction") or "climb").lower()
    if direction not in ("climb", "conventional"):
        raise Exception("'direction' is 'climb' or 'conventional', not %r" % request.get("direction"))

    paths = []
    for wire, inside, group in wires:
        points = _wire_points(wire, tolerance)
        if len(points) < 3:
            continue
        clockwise = (direction == "climb") != bool(inside)
        paths.append((_oriented(points, clockwise), inside, group))
    if not paths:
        raise Exception("This object's outline produced no cutting path")

    comments = request.get("comments")
    program = Program(units, request.get("precision") or 3, True if comments is None else bool(comments))
    program.comment("PartCAD route")
    name = request.get("shape_name")
    package = request.get("package_name")
    if name:
        program.comment("object: %s" % ("%s:%s" % (package, name) if package else name))
    program.comment("machine: laser, kerf %s, through %s" % (program.number(kerf), program.number(height)))
    program.comment("units: %s" % ("millimeters" if units == "mm" else "inches"))

    program.code("G21" if units == "mm" else "G20")
    program.code("G90")
    program.code("G17")
    program.code("G94")

    for points, _inside, _group in _sorted_paths(paths):
        program.rapid_xy(points[0])
        # The beam is off while it travels and on while it cuts, which is the
        # whole of a laser's Z axis.
        program.code("M3 S%d" % int(float(power)) if power else "M3")
        first = True
        for point in points[1:]:
            if program.cut_to(point, feed if first else None):
                first = False
        program.code("M5")

    program.code("M30")

    return (
        program,
        warnings,
        {
            "machine": "laser",
            "operation": "cut",
            "paths": len(paths),
            "passes": 1,
            "depth": height,
            "cut_length": program.cut_length,
            REMOVAL_KEY: {
                "paths": [(points, bool(inside)) for points, inside, _group in paths],
                "radius": kerf / 2.0,
                "bottom": bottom,
                "top": top,
                "operation": "profile",
            },
        },
    )


def _encloses_material(face, cylinder) -> bool:
    """Whether the solid is *outside* this cylindrical face -- a hole, not a boss.

    A cylinder on its own says nothing about which side the material is on. The
    outer wall of a round plate and the wall of a bore through it are the same
    surface with the same axis and the same radius; what separates them is which
    way the solid faces, and a drill can only make the second. Without this a
    round blank is read as one enormous hole and 'drilling' emits a plunge at its
    centre, into material -- a program that breaks the drill on a part that
    needed no drilling at all.

    Asked of the geometry rather than of the topology. 'TopAbs_REVERSED' alone
    does not answer it: the flag says how the face is used in the solid, not
    where its material is, and reading it without the surface it qualifies gets
    the answer right only for whichever convention the modeller happened to use.
    So the outward normal is what is compared -- the sampled surface normal,
    flipped where the face is reversed, which is what 'outward' means -- against
    the radial direction from the axis at the same point:

    * pointing back at the axis, the material is outside the cylinder: a hole.
    * pointing away from it, the material is inside: a boss, or the outside of
      a round part.

    Sampled on a grid and decided by the majority, for the same reason
    'wrapper_manufacturability.wall_alignment' samples: one point can land on a
    seam or a degenerate corner where the normal is undefined. For an exact
    cylinder every defined sample agrees, so the majority is unanimous and the
    grid is only there to guarantee it is not empty.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.TopAbs import TopAbs_Orientation

    surface = BRepAdaptor_Surface(face.wrapped)
    u0, u1 = surface.FirstUParameter(), surface.LastUParameter()
    v0, v1 = surface.FirstVParameter(), surface.LastVParameter()
    if not all(map(math.isfinite, (u0, u1, v0, v1))):
        return False

    # What 'outward' means: OCCT's surface normal is the parameterization's, and
    # a face the solid uses reversed has its material on the other side of it.
    flip = -1.0 if face.wrapped.Orientation() == TopAbs_Orientation.TopAbs_REVERSED else 1.0
    location = cylinder.Location()

    steps = 3
    props = BRepLProp_SLProps(surface, 1, 1e-7)
    inward = 0
    outward = 0
    for i in range(steps):
        for j in range(steps):
            u = u0 + (u1 - u0) * (i + 0.5) / steps
            v = v0 + (v1 - v0) * (j + 0.5) / steps
            props.SetParameters(u, v)
            if not props.IsNormalDefined():
                continue
            normal = props.Normal()
            point = props.Value()
            # The axis is Z by the time this is asked, so the radial direction
            # is the one in the XY plane and the Z component of the normal is
            # not part of the question.
            radial_x = point.X() - location.X()
            radial_y = point.Y() - location.Y()
            radius = math.hypot(radial_x, radial_y)
            if radius <= 1e-9:
                continue
            along_radius = flip * (normal.X() * radial_x + normal.Y() * radial_y) / radius
            if along_radius < 0.0:
                inward += 1
            else:
                outward += 1
    return inward > outward


def _holes(obj, tolerance):
    """Every round hole through the object along Z, as (x, y, diameter, top, bottom).

    A drill makes one feature, and this is how it is recognised: a cylindrical
    face whose axis is Z and whose material is on the outside of it. Each
    becomes one drilled hole at its centre.

    Both halves are needed. The first alone takes the outer wall of a round
    plate, which is a cylinder about Z like any bore -- see '_encloses_material'
    for what separates them and why the topology's own flag does not.

    Read off the surface type rather than sampled the way
    'wrapper_manufacturability.wall_alignment' does, and the difference is what
    each is for: that one asks whether a wall is something a machine *could*
    make and must not be fooled by an extruded spline, while this one has to
    know a radius and a centre, which only an actual cylinder has.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType

    holes = {}
    for face in obj.faces():
        # Asked of the OCCT surface rather than of build123d's wrapper: the
        # radius and the axis are what this needs, and only the adaptor carries
        # them.
        adaptor = BRepAdaptor_Surface(face.wrapped)
        if adaptor.GetType() != GeomAbs_SurfaceType.GeomAbs_Cylinder:
            continue
        cylinder = adaptor.Cylinder()
        axis = cylinder.Axis().Direction()
        if abs(abs(axis.Z()) - 1.0) > 1e-6:
            continue
        # ...and the material is outside it, which is what makes it a hole
        # rather than the outside of a round part or a boss standing on one.
        if not _encloses_material(face, cylinder):
            continue
        location = cylinder.Location()
        box = face.bounding_box()
        # Rounded into a key so that the two half-cylinders OCCT often splits a
        # hole into become one hole rather than two coincident ones.
        key = (
            round(location.X() / max(tolerance, 1e-6)),
            round(location.Y() / max(tolerance, 1e-6)),
            round(cylinder.Radius() / max(tolerance, 1e-6)),
        )
        existing = holes.get(key)
        if existing is None:
            holes[key] = [location.X(), location.Y(), cylinder.Radius() * 2.0, box.max.Z, box.min.Z]
        else:
            existing[3] = max(existing[3], box.max.Z)
            existing[4] = min(existing[4], box.min.Z)
    # Sorted so the file is the same on every run and the machine travels
    # predictably: by Y then X, which is how a bed is read.
    return sorted((tuple(hole) for hole in holes.values()), key=lambda hole: (hole[1], hole[0]))


def _drilling(request, obj, units):
    """The route a drilling machine follows: plunge, retract, once per hole.

    A drill does not follow a path at all, so nothing here is a contour. It goes
    to a centre, goes in, and comes out; `peck:` breaks that into steps for a
    deep hole, which is what clears the swarf.

    Written as explicit G0/G1 moves rather than as G81/G83 canned cycles, for
    the reason this file emits G1 rather than G2/G3: a canned cycle means what
    the controller says it means, and the moves mean the same thing on all of
    them.

    `diameter:` is the drill in the spindle, and it is checked against the holes
    rather than used to offset anything: a 5 mm drill does not make a 6 mm hole,
    and a route that quietly produced one would be found out at the bench.
    """
    tolerance = float(request.get("tolerance") or 0.01)
    tool = _require(request, "diameter", "diameter")
    plunge = _require(request, "plunge", "plunge")
    safe_clearance = _require(request, "safe_z", "safe_z")
    peck = request.get("peck")
    speed = request.get("speed")

    box = obj.bounding_box()
    top = box.max.Z

    holes = _holes(obj, tolerance)
    if not holes:
        raise Exception("This object has no round hole along the drilling axis, so there is nothing to drill")

    warnings = []
    mismatched = [hole for hole in holes if abs(hole[2] - tool) > tolerance]
    if mismatched:
        warnings.append(
            "%d of the %d holes are not the diameter of the drill (%.3f mm): %s. "
            "They are drilled at the centre anyway, at the size the drill actually is"
            % (
                len(mismatched),
                len(holes),
                tool,
                ", ".join(sorted({"%.3f mm" % hole[2] for hole in mismatched})),
            )
        )

    comments = request.get("comments")
    program = Program(units, request.get("precision") or 3, True if comments is None else bool(comments))
    program.comment("PartCAD route")
    name = request.get("shape_name")
    package = request.get("package_name")
    if name:
        program.comment("object: %s" % ("%s:%s" % (package, name) if package else name))
    program.comment("machine: drill, %d holes, drill %s" % (len(holes), program.number(tool)))
    program.comment("units: %s" % ("millimeters" if units == "mm" else "inches"))

    program.code("G21" if units == "mm" else "G20")
    program.code("G90")
    program.code("G17")
    program.code("G94")
    if speed:
        program.code("M3 S%d" % int(float(speed)))

    safe_height = top + safe_clearance
    program.rapid_z(safe_height)

    deepest = 0.0
    for x, y, diameter, hole_top, hole_bottom in holes:
        program.rapid_xy((x, y))
        program.rapid_z(hole_top)
        depth = hole_top - hole_bottom
        deepest = max(deepest, depth)
        steps = [hole_bottom]
        if peck:
            step = float(peck)
            if step > 0:
                count = max(1, int(math.ceil(depth / step - 1e-9)))
                steps = [hole_top - min(depth, step * (index + 1)) for index in range(count)]
        for z in steps:
            program.plunge(z, plunge)
            if len(steps) > 1:
                # Out to the top of the hole between pecks, which is what
                # carries the swarf out with it.
                program.rapid_z(hole_top)
        program.rapid_z(safe_height)

    if speed:
        program.code("M5")
    program.code("M30")

    return (
        program,
        warnings,
        {
            "machine": "drill",
            "operation": "drill",
            "holes": len(holes),
            "passes": 1,
            "depth": deepest,
            "cut_length": program.cut_length,
            REMOVAL_KEY: {
                "holes": [(x, y, hole_top, hole_bottom) for x, y, _diameter, hole_top, hole_bottom in holes],
                "diameter": tool,
            },
        },
    )


def _fff(request, obj, units):
    """The route a filament printer follows: walls, skins and infill, layer by layer (see 'cam_fff').

    The section, the polylines and the program are this file's own; what a
    printer adds is Clipper's offsets and clipping, and the extrusion per move.
    """
    import cam_fff

    helpers: Any = type("Helpers", (), {})()
    helpers.slicer = _Slicer
    helpers.wire_points = _wire_points
    helpers.Program = Program
    program, warnings, stats, paths, heights, sections = cam_fff.route(request, obj, units, helpers)
    # The sections ride along for 'cam_printability', which asks its questions
    # of exactly what the route was built from.
    stats[REMOVAL_KEY] = {
        "paths": paths,
        "settings": cam_fff.Settings(request),
        "heights": heights,
        "sections": sections,
    }
    return program, warnings, stats


# Which emitter writes the program, by the machine the part says it is made on.
# A part that says nothing is a CNC part: that is what every object routed
# before machines existed meant, and it is the machine that can make anything
# the other two can. A printer is the additive method's machine, and writes
# its route the way the others do.
MACHINES = {
    "cnc": _cnc,
    "laser": _laser,
    "drill": _drilling,
    "fff": _fff,
}

# The key an emitter records what its tool removes (or deposits) under, in the
# stats it returns, for the product; taken out before the stats are reported.
REMOVAL_KEY = "_removal"

# The machines that run no program and still make something: a saw cutting
# stock to length and a mold. Asked only for the product ('materialize').
PRODUCT_ONLY = ("cut", "mold")

# The request key that asks for the product beside the route: what the machine
# makes by following it, as the part's own geometry (see 'cam_product').
MATERIALIZE_KEY = "materialize"

# The request key the stock a subtractive part is cut from travels under.
STOCK_KEY = "stock"

# Where the stock lies along the tool axis, (bottom, top) in the machine's
# frame: what a route that follows a flat drawing starts from.
STOCK_BOX_KEY = "_stock_box"

# The request key that says what the product is wanted as besides a shape:
# 'step' for its STEP text, 'sdf' for a print's distance field as a script.
REPRESENTATION_KEY = "representation"

# The request key that carries a program a slicer wrote for this print, to be
# told what it lays instead of being asked for a route (see 'cam_program').
PROGRAM_KEY = "program"

# The request key that asks a print, beside its route, where it hangs over air,
# spans air and is thinner than a line (see 'cam_printability'). Its value is the
# check's limits, every one given: '{"maxOverhangAngle": 50, "minWall": 0.45, "maxBridge": 20}'.
PRINTABILITY_KEY = "printability"


def _step_text(shape):
    """A shape as STEP text: what a part materialized as 'step' is kept in."""
    import tempfile

    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

    wrapper_common.quiet_occt()
    writer = STEPControl_Writer()
    writer.Transfer(shape, STEPControl_AsIs)
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "product.step")
        if writer.Write(path) != IFSelect_RetDone:
            raise Exception("the product could not be written as STEP")
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()


def _product(machine, request, obj, removed, rotation):
    """What 'machine' makes by following the route it was given, in the part's own frame."""
    import cam_fff
    import cam_product

    tolerance = float(request.get("tolerance") or 0.01)
    if machine == "fff":
        made = cam_fff.deposit(removed["paths"], removed["settings"])
    else:
        stock = request.get(STOCK_KEY)
        if stock is None:
            raise Exception("No stock to cut: a subtractive part names it in 'manufacturing: source:'")
        stock = _orient(_shape(stock), request.get("tool_axis_vector")).wrapped
        if machine == "drill":
            made = cam_product.drilled(stock, removed["holes"], float(removed["diameter"]))
        else:
            made = cam_product.removal(stock, removed, tolerance)
    return _in_the_design(made, rotation)


def _in_the_design(made, rotation):
    """What was made in the machine's frame, back in the part's own."""
    if rotation is None:
        return made
    return (rotation.inverse() * _shape(made)).wrapped


def _laid(path, request, obj, rotation):
    """What a printer lays by running the program in the request, which is written to 'path' as it came."""
    import cam_fff
    import cam_program

    # The pattern is what the slicer drew, whether this route draws it or not.
    settings = cam_fff.Settings({**request, "infillPattern": None})
    beads, floor = cam_program.read(request[PROGRAM_KEY], settings.filament)
    cam_program.place(beads, floor, obj.bounding_box(), settings.line_width)
    with open(path, "w", newline="\n", encoding="utf-8") as f:
        f.write(request[PROGRAM_KEY])
    stats = {
        "machine": "fff",
        "operation": "print",
        "layers": len({bead.layer for bead in beads}),
        "volume": sum(bead.length * bead.width * bead.height for bead in beads),
        "printer": (request.get("printer") or {}).get("name"),
    }
    result = {"success": True, "exception": None, "warnings": [], "stats": stats}
    if request.get(REPRESENTATION_KEY) == "sdf":
        result["sdf_script"] = cam_fff.sdf_script(
            beads, settings, request.get("shape_name"), request.get("tool_axis_vector")
        )
        return result
    result["product"] = _in_the_design(cam_program.deposit(beads, settings.tolerance), rotation)
    if request.get(REPRESENTATION_KEY) == "step":
        result["product_step"] = _step_text(result["product"])
    return result


def _printability(request, removed, rotation):
    """Where the print hangs over air, spans air and is thinner than a line, in the design's frame.

    Asked of the sections the route was just built from ('_fff'), in the
    machine's frame, and handed back in the part's: every point and height goes
    through the inverse of the rotation the part was printed in, and so do the
    highlight prisms, built the way 'cam_fff.deposit' builds its own.
    """
    import cam_fff
    import cam_printability
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    inverse = None if rotation is None else rotation.inverse()

    def to_design(point):
        if inverse is None:
            return tuple(float(value) for value in point)
        return tuple((inverse * b3d.Pos(*point)).position)

    params = request.get(PRINTABILITY_KEY)
    params = params if isinstance(params, dict) else {}
    settings = removed["settings"]
    answer, regions = cam_printability.analyse(
        removed["sections"], removed["heights"], settings, params, to_design=to_design
    )
    axis = request.get("tool_axis_vector")
    answer["axis"] = [float(value) for value in axis] if axis else [0.0, 0.0, -1.0]
    highlights = {}
    for kind, found in regions.items():
        if not found:
            continue
        builder = BRep_Builder()
        compound = TopoDS_Compound()
        builder.MakeCompound(compound)
        if cam_fff.prisms(cam_printability.highlight_regions(found), settings.layer_height, builder, compound):
            highlights[kind] = compound if inverse is None else (inverse * _shape(compound)).wrapped
    answer["highlights"] = highlights
    return answer


def _made_without_route(machine, request):
    """What a machine that runs no program makes: a saw's cuts in the stock, a mold's shrunk cavity."""
    import cam_product

    if machine == "cut":
        stock = request.get(STOCK_KEY)
        if stock is None:
            raise Exception("No stock to cut: a part cut to size names it in 'manufacturing: source:'")
        return cam_product.sawn(stock, request.get("cuts") or [])
    return cam_product.molded(request["wrapped"], float(request.get("shrinkage") or 0.0))


def process(path, request):
    """Write the program for this job, and say what it came to.

    The entry point every route implementation has: `Shape._route_run_async`
    hands it the merged request -- the file type's parameters, the package's
    `cam:`, the object's own, anything the call passed, and last the machine the
    part's `manufacturing:` section named -- and the path to write.

    The machine is what decides which program this is, and `MACHINES` is the
    whole of that branch: a router follows contours at stepped depths, a laser
    makes one pass with the beam's width offset off it, a drill goes in and out
    once per hole. `cnc` is the default and its emitter is unchanged, so a part
    that never heard of machines gets the bytes it always got.

    Returns:
        A dict the meta-wrapper passes back: `success`, and on success the
        `stats` the emitter counted and any `warnings` it raised. A refusal is
        reported as `success: False` with an `exception` rather than raised,
        because one object's bad job must not abort a run over a package.
    """
    try:
        units = str(request.get("units") or "mm").lower()
        if units not in ("mm", "in"):
            raise Exception("'units' is 'mm' or 'in', not %r" % request.get("units"))

        machine = str(request.get("machine") or "cnc").lower()
        materialize = bool(request.get(MATERIALIZE_KEY))
        if machine in PRODUCT_ONLY:
            if not materialize:
                raise Exception("a '%s' runs no program, so there is no route to write for it" % machine)
            product = _made_without_route(machine, request)
            result = {"success": True, "exception": None, "product": product}
            if request.get(REPRESENTATION_KEY) == "step":
                result["product_step"] = _step_text(product)
            return result
        if machine not in MACHINES:
            raise Exception("'machine' is one of %s, not %r" % (", ".join(sorted(MACHINES)), request.get("machine")))

        obj = _shape(request["wrapped"])
        # Into the machine's frame, where the tool axis is Z, before anything
        # measures the object. The default is the identity (see '_orient').
        rotation = _orientation(request.get("tool_axis_vector"))
        if rotation is not None:
            obj = rotation * obj

        if request.get(PROGRAM_KEY) is not None:
            return _laid(path, request, obj, rotation)

        if request.get(STOCK_KEY) is not None:
            stock = _shape(request[STOCK_KEY])
            if rotation is not None:
                stock = rotation * stock
            stock_box = stock.bounding_box()
            request[STOCK_BOX_KEY] = (stock_box.min.Z, stock_box.max.Z)

        program, warnings, stats = MACHINES[machine](request, obj, units)
        removed = stats.pop(REMOVAL_KEY, None)

        with open(path, "w", newline="\n", encoding="utf-8") as f:
            f.write(program.text())

        result = {"success": True, "exception": None, "warnings": warnings, "stats": stats}
        if request.get(PRINTABILITY_KEY) is not None:
            if machine != "fff":
                raise Exception("Only a print hangs over air or is thinner than a line: a '%s' cuts" % machine)
            result[PRINTABILITY_KEY] = _printability(request, removed, rotation)
        if materialize:
            if request.get(REPRESENTATION_KEY) == "sdf":
                if machine != "fff":
                    raise Exception("Only a print is kept as an SDF: a '%s' makes a solid" % machine)
                import cam_fff

                result["sdf_script"] = cam_fff.sdf_script(
                    removed["paths"],
                    removed["settings"],
                    request.get("shape_name"),
                    request.get("tool_axis_vector"),
                )
            else:
                result["product"] = _product(machine, request, obj, removed, rotation)
                if request.get(REPRESENTATION_KEY) == "step":
                    result["product_step"] = _step_text(result["product"])
        return result

    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": wrapper_common.exception_to_str(e)}
