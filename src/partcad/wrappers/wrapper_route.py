#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

# This script is executed within the python sandbox environment (python runtime)
# to sweep a routed part's profile along its route (issue #975, design D6), so
# the core process never has to touch a live OCP object. The route arrives as
# the canonical JSON 'route_path.canonical_json' writes: the sampled centreline
# and the profile's X axis at each sample. The profile is a round section
# ('diameter', hollow with 'innerDiameter') or a sketch, which arrives as a BREP
# envelope drawn in its own XY plane. The swept solid goes back as a BREP
# envelope.
#
# The profile is placed in the frame the core computed at sample after sample of
# the path - each end, 'through' entry and 'via' point among them, roll included
# - and lofted through those sections (see '_section_indices' and '_loft').
# What comes out has to be exactly one valid solid of positive volume (design D9,
# after the sweep): anything else means the path could not carry the profile,
# and is refused with the defect named rather than handed back with a warning.

import json
import math
import os

# Pinned before the CAD imports below, which load OCP and with it VTK's bundled
# copy of expat: see the note in ocp_serialize.
import pyexpat  # noqa: F401
import sys

sys.path.append(os.path.dirname(__file__))
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again.
CACHE_VERSION = 3

# Where a section of the profile is placed between the knots: once the path or
# the profile's roll has turned this far, in degrees, since the last one, or
# this many samples on. The loft between two sections is ruled, straight from
# one to the next, as near the path as the turn between them is small: at 2
# degrees the volume of a tube or a strip, rolled or not, is within 0.1% of its
# section times its length. A smooth loft through the same sections was not:
# it overshot between close ones, by up to a hundred times the volume.
SECTION_TURN = 2.0
SECTION_GAP = 50

# How far the swept solid's volume may be from the profile's area times the
# path's length, as a share of that. A sweep that follows the path comes within
# a fraction of a percent; one that shears or turns the profile is off by tens
# of percent, or inside out.
VOLUME_TOLERANCE = 0.02


class RouteBuildError(Exception):
    """The path could not carry the profile (D9, after the sweep)."""


def _turn(a, b) -> float:
    """The angle between two unit vectors, in degrees."""
    return math.degrees(math.acos(max(-1.0, min(1.0, sum(p * q for p, q in zip(a, b))))))


def _section_indices(path):
    """The samples a section of the profile is placed at, in order along the path.

    Every knot - the ends, each 'through' entry and each 'via' point - so that
    the profile meets each exactly as the core turned it, and enough samples
    between for the loft to follow the path's bends and the profile's roll (see
    SECTION_TURN).
    """
    count = len(path["points"])
    knots = {knot for knot in path.get("knots", []) if 0 <= knot < count} | {0, count - 1}
    chosen = [0]
    for index in range(1, count):
        last = chosen[-1]
        if (
            index in knots
            or index - last >= SECTION_GAP
            or _turn(path["z"][last], path["z"][index]) >= SECTION_TURN
            or _turn(path["x"][last], path["x"][index]) >= SECTION_TURN
        ):
            chosen.append(index)
    return chosen


def _frame(path, index):
    """The frame the core computed at a sample: its point, the path's tangent as Z, the profile's X."""
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt

    return gp_Ax3(gp_Pnt(*path["points"][index]), gp_Dir(*path["z"][index]), gp_Dir(*path["x"][index]))


def _profiles(request, frame):
    """The profile as (outer wire, [inner wires]) pairs, placed in 'frame'."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire, BRepBuilderAPI_Transform
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Ax2, gp_Ax3, gp_Circ, gp_Trsf
    from OCP.TopAbs import TopAbs_FACE, TopAbs_WIRE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    if request.get("diameter") is not None:
        axes = gp_Ax2(frame.Location(), frame.Direction(), frame.XDirection())

        def circle(diameter):
            edge = BRepBuilderAPI_MakeEdge(gp_Circ(axes, diameter / 2.0)).Edge()
            return BRepBuilderAPI_MakeWire(edge).Wire()

        inner = request.get("innerDiameter")
        return [(circle(request["diameter"]), [circle(inner)] if inner else [])]

    sketch = request.get("sketch")
    if sketch is None:
        raise RouteBuildError("a routed part needs a 'diameter' or a 'sketch' to sweep")
    move = gp_Trsf()
    move.SetDisplacement(gp_Ax3(), frame)
    placed = BRepBuilderAPI_Transform(sketch, move, True).Shape()
    profiles = []
    faces = TopExp_Explorer(placed, TopAbs_FACE)
    while faces.More():
        face = TopoDS.Face_s(faces.Current())
        outer = BRepTools.OuterWire_s(face)
        inner = []
        wires = TopExp_Explorer(face, TopAbs_WIRE)
        while wires.More():
            wire = TopoDS.Wire_s(wires.Current())
            if not wire.IsSame(outer):
                inner.append(wire)
            wires.Next()
        profiles.append((outer, inner))
        faces.Next()
    if not profiles:
        raise RouteBuildError("the sketch has no face to sweep")
    return profiles


def _loft(sections):
    """A solid ruled through one wire of the profile placed at each section, in order.

    A loft rather than a sweep along the path: each section is where the core
    placed the profile, roll included, so the solid turns exactly as the frames
    do. A sweep steered by an auxiliary spine beside the path, the way this was
    first done, matched the two curves by share of length, which is off along
    the path wherever the lengths differ: a tube rolled half a turn on its way to
    a 'through' entry came out sheared into a solid of negative volume, and a
    flat strip on an S-bend at half its volume. OCCT's own sweep frames cannot
    hold a roll.
    """
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections

    maker = BRepOffsetAPI_ThruSections(True, True, 1e-6)
    # The sections are one wire moved: matched already, and not to be re-matched.
    maker.CheckCompatibility(False)
    for wire in sections:
        maker.AddWire(wire)
    maker.Build()
    if not maker.IsDone():
        raise RouteBuildError("the profile could not be carried along the path")
    return maker.Shape()


def _defects(shape):
    """What is wrong with the swept shape, or None (D9, after the sweep)."""
    return wrapper_common.solid_defect(
        shape, "the sweep made", "the swept solid", "the profile intersects itself along the path"
    )


def _profile_area(request):
    """The area of the profile's section, holes left out."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    if request.get("diameter") is not None:
        inner = request.get("innerDiameter") or 0.0
        return math.pi * (request["diameter"] ** 2 - inner**2) / 4.0
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(request["sketch"], props)
    return props.Mass()


def _misshapen(shape, request, length):
    """Why the swept solid is not the profile carried along the path, or None.

    A sweep that follows the path has the volume of its section times the
    path's length, near enough; one off by more than VOLUME_TOLERANCE turned or
    sheared the profile somewhere along the way, and is not the cable.
    """
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    expected = _profile_area(request) * length
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    if expected > 0 and abs(props.Mass() - expected) > VOLUME_TOLERANCE * expected:
        return (
            f"the swept solid is {props.Mass():.1f} mm^3, not the {expected:.1f} mm^3 of the profile carried along "
            "the path: the sweep turned the profile out of the path's frames on the way"
        )
    return None


def process(request):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse

    route = request.get("route")
    if not route:
        raise RouteBuildError("no route: a routed part is built where an assembly places it with 'route:'")
    path = json.loads(route)["path"]
    count = len(path["points"])
    if count < 2:
        raise RouteBuildError("the route has fewer than two samples")
    # The profile at each section: per face of it, its outer wire and each hole,
    # each of them once per section, in the same order.
    placed = [_profiles(request, _frame(path, index)) for index in _section_indices(path)]
    result = None
    for face in range(len(placed[0])):
        solid = _loft([profiles[face][0] for profiles in placed])
        for hole in range(len(placed[0][face][1])):
            solid = BRepAlgoAPI_Cut(solid, _loft([profiles[face][1][hole] for profiles in placed])).Shape()
        result = solid if result is None else BRepAlgoAPI_Fuse(result, solid).Shape()

    defect = _defects(result) or _misshapen(result, request, path["length"])
    if defect is not None:
        raise RouteBuildError(defect)
    return result


if __name__ == "__main__":
    _, request = wrapper_common.handle_input()
    try:
        shape = process(request)
    except Exception as e:
        wrapper_common.handle_exception(e)
        model = {"success": False, "exception": str(e), "shape": None}
    else:
        # Validated and moved here, while it is live (see wrapper_common.finished).
        model = {"success": True, "exception": None, "shape": wrapper_common.finished(shape)}
    wrapper_common.handle_output(model)
