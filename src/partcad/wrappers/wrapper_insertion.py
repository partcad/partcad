#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

# This script is executed within a python runtime environment to find whether
# each item of an assembly can be put in place along the direction its
# connection gives it, whether the tool that drives a fastener can reach it,
# and whether what moves on a sliding joint can travel its whole range. The
# core has no CAD library, so the only place this can be answered is a runtime
# that has one.
#
# All three are the same question: what does a solid sweep as it moves along a
# straight line, and does that share space with anything? 'swept_volume' says
# what it sweeps, as one prism per face; the obstacles are asked one by one,
# boxes first. The steps -- which item, which way, past what -- are worked out
# by the core from the assembly's declarations ('qual/topology/insertion.py'),
# so this does not know what a stage or a joint is: only paths, directions and
# distances.

import math
import os
import sys

# Pinned before the CAD imports below, which load OCP and with it VTK's
# bundled copy of expat: see the note in ocp_serialize.
import pyexpat  # noqa: F401

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from OCP.TopLoc import TopLoc_Location

sys.path.append(os.path.dirname(__file__))
import assembly_tree
import ocp_serialize
import swept_volume
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again. That includes a change in what the core plans for
# it to do (the steps), since only this number keys the cached verdict.
CACHE_VERSION = 1

# mm: how far past the obstacles a sweep starts and a tool reaches, so that
# where it starts it shares nothing with anything.
MARGIN = 1.0
# mm: how closely the first contact along a path is found.
RESOLUTION = 0.05
# The finest a fastener is meshed to find how wide its tool is, in mm; and the
# fraction of its size a large one is meshed to instead.
TOOL_DEFLECTION = 0.01
TOOL_DEFLECTION_FRACTION = 0.001


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _unit(vector):
    length = math.sqrt(_dot(vector, vector))
    if length < 1e-12:
        return None
    return tuple(c / length for c in vector)


def _rotate(location, vector):
    v = gp_Vec(*[float(c) for c in vector]).Transformed(location.Transformation())
    return (v.X(), v.Y(), v.Z())


def _transform(location, point):
    p = gp_Pnt(*[float(c) for c in point]).Transformed(location.Transformation())
    return (p.X(), p.Y(), p.Z())


def _translation(vector):
    trsf = gp_Trsf()
    trsf.SetTranslation(gp_Vec(*vector))
    return TopLoc_Location(trsf)


def _packed(location):
    """'location' in the packed [[t], [axis], angle] form a node's location travels in."""
    trsf = location.Transformation()
    t = trsf.TranslationPart()
    q = trsf.GetRotation()
    w = max(-1.0, min(1.0, q.W()))
    angle = 2.0 * math.acos(w)
    s = math.sqrt(max(0.0, 1.0 - w * w))
    axis = [q.X() / s, q.Y() / s, q.Z() / s] if s > 1e-12 else [0.0, 0.0, 1.0]
    return [[t.X(), t.Y(), t.Z()], axis, math.degrees(angle)]


def _span(box, d):
    """(lowest, highest) of the corners of 'box' along 'd'."""
    xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
    values = [_dot((x, y, z), d) for x in (xmin, xmax) for y in (ymin, ymax) for z in (zmin, zmax)]
    return min(values), max(values)


def _spans(leaves, d):
    spans = [_span(leaf.box, d) for leaf in leaves]
    return min(low for low, _ in spans), max(high for _, high in spans)


def _around(pieces):
    box = Bnd_Box()
    for piece in pieces:
        if piece is not None:
            box.Add(swept_volume.box_of(piece))
    return box


def _under(leaves, paths, outside=()):
    """The leaves under any of 'paths' and under none of 'outside'."""
    return [
        leaf
        for leaf in leaves
        if any(assembly_tree.within(leaf.path, path) for path in paths)
        and not any(assembly_tree.within(leaf.path, path) for path in outside)
    ]


def _shared(found):
    """The solids of what the pieces in 'found' share with an obstacle: what is left behind to look at."""
    solids = []
    for _, _, common in found:
        solids += [solid for solid in assembly_tree.solids(common) if assembly_tree.volume(solid) > 0.0]
    return solids


class _Step:
    """What one step is asked about, in the frame the decoded parts are in."""

    def __init__(self, step, checked, frames):
        self.step = step
        self.item = step.get("item") or ""
        frame = step.get("frame") or ""
        self.frame = frames.get(frame)
        if self.frame is None:
            raise ValueError("'%s' is not a node of the assembly" % frame)
        self.mine = _under(checked, [self.item])
        obstacles = step.get("obstacles")
        if isinstance(obstacles, list):
            self.theirs = _under(checked, obstacles, outside=[self.item])
        else:
            # Everything else: what does not move with the item.
            moving = step.get("moving") or [self.item]
            self.theirs = [
                leaf for leaf in checked if not any(assembly_tree.within(leaf.path, path) for path in moving)
            ]


def _sweep_one(leaf, start, direction, length, problems):
    """(faces, pieces) of 'leaf' moved by 'start' and swept 'length' along 'direction', or None (with a problem)."""
    placed = leaf.shape.Moved(start)
    faces, found = swept_volume.split_for(placed, direction)
    if found:
        problems.append("'%s': %s" % (leaf.path, found[0]))
        return None
    pieces, found = swept_volume.prisms(faces, tuple(length * c for c in direction))
    if found:
        problems.append("'%s': %s" % (leaf.path, found[0]))
        return None
    return faces, pieces


def _blocking(leaf, faces, pieces, theirs, direction, length, excused, floor, problems):
    """[(other, found, distance)] for each leaf of 'theirs' the sweep runs into, first contact and all.

    'distance' is how far short of the end of the motion it first touches. A
    pair a joint excuses is not asked about at all, and neither is a pair that
    already shares space where the assembly puts it: that is 'interference''s
    to report, and the same defect is not reported twice.
    """
    around = _around(pieces)
    blocked = []
    for other in theirs:
        if around.IsOut(other.box):
            continue
        if assembly_tree.is_expected(leaf.path, other.path, excused):
            continue
        found = swept_volume.hits(pieces, other.shape, floor, other.box)
        if found is None:
            problems.append("a boolean between '%s' and '%s' did not complete" % (leaf.path, other.path))
            continue
        if not found:
            continue
        seated = swept_volume.common_volume(leaf.shape, other.shape)
        if seated is None:
            problems.append("a boolean between '%s' and '%s' did not complete" % (leaf.path, other.path))
            continue
        if seated[0] > floor:
            continue
        distance = swept_volume.first_contact(
            [faces[index] for index, _, _ in found], direction, length, other.shape, floor, RESOLUTION
        )
        if distance is None:
            problems.append("where '%s' first meets '%s' could not be found" % (leaf.path, other.path))
            continue
        blocked.append((other, found, distance))
    return blocked


def _insert(step, checked, frames, excused, floor, keep_common):
    """An item coming in from outside everything placed before its stage, along its connection, to its seat."""
    asked = _Step(step, checked, frames)
    direction = _unit(_rotate(asked.frame, step.get("direction") or (0.0, 0.0, 0.0)))
    if direction is None:
        return [], ["it has no direction to go in along"]
    if not asked.mine or not asked.theirs:
        return [], []

    # Far enough back that it starts wholly behind every obstacle, and at least
    # its own length, so that the prisms of its faces cover it at both ends.
    low, high = _spans(asked.mine, direction)
    obstacles_low, _ = _spans(asked.theirs, direction)
    length = max(float(step.get("min_length") or 0.0), high - low, high - obstacles_low + MARGIN, MARGIN)
    start = _translation(tuple(-length * c for c in direction))

    worst, problems = {}, []
    for leaf in asked.mine:
        swept = _sweep_one(leaf, start, direction, length, problems)
        if swept is None:
            continue
        faces, pieces = swept
        for other, found, distance in _blocking(
            leaf, faces, pieces, asked.theirs, direction, length, excused, floor, problems
        ):
            if other.path in worst and worst[other.path]["distance"] >= distance:
                continue
            finding = {
                "a": leaf.path,
                "b": other.path,
                "volume": max(volume for _, volume, _ in found),
                "distance": distance,
                "length": length,
                "direction": list(direction),
            }
            if keep_common:
                finding["solids"] = _shared(found)
                finding["pieces"] = assembly_tree.pieces(finding["solids"])
                # Where the item is when it first touches: 'distance' back from its seat.
                finding["moved"] = _packed(_translation(tuple(-distance * c for c in direction)))
            worst[other.path] = finding
    return list(worst.values()), problems


def _tool_size(leaves, point, direction):
    """(radius, back): how far from the axis the fastener reaches, and how far back along it, from 'point'."""
    radius, back = 0.0, None
    for leaf in leaves:
        copy = BRepBuilderAPI_Copy(leaf.shape).Shape()
        xmin, ymin, zmin, xmax, ymax, zmax = leaf.box.Get()
        size = math.sqrt((xmax - xmin) ** 2 + (ymax - ymin) ** 2 + (zmax - zmin) ** 2)
        BRepMesh_IncrementalMesh(copy, max(TOOL_DEFLECTION, TOOL_DEFLECTION_FRACTION * size), False, 0.5, True)
        for face in swept_volume.faces_of(copy):
            location = TopLoc_Location()
            triangulation = BRep_Tool.Triangulation_s(face, location)
            if triangulation is None:
                continue
            trsf = location.Transformation()
            for index in range(1, triangulation.NbNodes() + 1):
                p = triangulation.Node(index).Transformed(trsf)
                relative = (p.X() - point[0], p.Y() - point[1], p.Z() - point[2])
                along = _dot(relative, direction)
                across = [relative[k] - along * direction[k] for k in range(3)]
                radius = max(radius, math.sqrt(_dot(across, across)))
                back = along if back is None else min(back, along)
    return radius, back


def _tool(step, checked, frames, floor, keep_common, reported):
    """The tool that drives a fastener: a cylinder as wide as the fastener, from its back out past everything."""
    asked = _Step(step, checked, frames)
    direction = _unit(_rotate(asked.frame, step.get("direction") or (0.0, 0.0, 0.0)))
    if direction is None:
        return [], ["it has no direction to be driven along"]
    if not asked.mine or not asked.theirs:
        return [], []
    point = _transform(asked.frame, step.get("point") or (0.0, 0.0, 0.0))
    radius, back = _tool_size(asked.mine, point, direction)
    if radius <= 0.0 or back is None:
        return [], ["how wide its tool is could not be measured"]

    start = tuple(point[k] + back * direction[k] for k in range(3))
    obstacles_low, _ = _spans(asked.theirs, direction)
    length = max(_dot(start, direction) - obstacles_low + MARGIN, MARGIN)
    away = gp_Dir(*[-c for c in direction])
    tool = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*start), away), radius, length).Shape()
    tool_box = swept_volume.box_of(tool)

    findings, problems = [], []
    for other in asked.theirs:
        # Nothing is excused: a tool does not cut its way in. A pair already
        # reported for the fastener's way in is not reported again here.
        if (asked.item, other.path) in reported or tool_box.IsOut(other.box):
            continue
        found = swept_volume.hits([tool], other.shape, floor, other.box)
        if found is None:
            problems.append("a boolean between the tool and '%s' did not complete" % other.path)
            continue
        if not found:
            continue
        finding = {
            "a": asked.item,
            "b": other.path,
            "volume": max(volume for _, volume, _ in found),
            "diameter": 2.0 * radius,
            "direction": list(direction),
        }
        if keep_common:
            finding["solids"] = _shared(found)
            finding["pieces"] = assembly_tree.pieces(finding["solids"])
            finding["tool"] = tool
        findings.append(finding)
    return findings, problems


def _travel(step, checked, frames, excused, floor, keep_common):
    """What moves on a sliding joint, swept from one end of its range to the other."""
    asked = _Step(step, checked, frames)
    vector = _rotate(asked.frame, step.get("vector") or (0.0, 0.0, 0.0))
    length = math.sqrt(_dot(vector, vector))
    direction = _unit(vector)
    if direction is None:
        return [], []
    moving = _under(checked, step.get("moving") or [asked.item])
    if not moving or not asked.theirs:
        return [], []
    # From where the joint's placement puts it to where its lower end does,
    # written in the frame of the joint's own list: F . start . F^-1.
    frame = asked.frame
    start = frame.Multiplied(ocp_serialize.toploc_from_packed(step.get("start"))).Multiplied(frame.Inverted())
    lower, upper = [float(value) for value in (step.get("range") or (0.0, length))]

    worst, problems = {}, []
    for leaf in moving:
        swept = _sweep_one(leaf, start, direction, length, problems)
        if swept is None:
            continue
        faces, pieces = swept
        for other, found, distance in _blocking(
            leaf, faces, pieces, asked.theirs, direction, length, excused, floor, problems
        ):
            travelled = max(0.0, length - distance)
            if other.path in worst and worst[other.path]["travel"] <= travelled:
                continue
            finding = {
                "a": leaf.path,
                "b": other.path,
                "volume": max(volume for _, volume, _ in found),
                "travel": travelled,
                "at": lower + (upper - lower) * travelled / length,
                "length": length,
                "direction": list(direction),
            }
            if keep_common:
                finding["solids"] = _shared(found)
                finding["pieces"] = assembly_tree.pieces(finding["solids"])
                where = _translation(tuple(travelled * c for c in direction)).Multiplied(start)
                finding["moved"] = _packed(where)
            worst[other.path] = finding
    return list(worst.values()), problems


def process(path, request):
    try:
        # Read undecoded, as the interference wrapper reads its tree: the
        # names have to survive, and an assembly decodes into one compound.
        obj = request.get("tree")
        if obj is None:
            raise Exception("No assembly provided to check")
        root = assembly_tree.decode(obj)
        frames = assembly_tree.frames(obj)

        # The floor under the arithmetic, as interference has it.
        floor = float(request.get("min_volume", 0.05))
        keep_common = bool(request.get("keep_common"))
        # The pairs a joint says pass through each other on the way in or as
        # they move: never asked about.
        excused = [tuple(pair) for pair in (request.get("excused") or []) if len(pair) == 2]

        checked, unchecked = [], []
        for part in assembly_tree.parts(root):
            box = assembly_tree.box(part.shape)
            if box is None or not assembly_tree.is_solid_enough_to_intersect(part.shape):
                # Not a part that is in nobody's way: one nothing can be asked
                # about, and said so.
                unchecked.append(part.path)
                continue
            part.box = box
            checked.append(part)

        steps = request.get("steps") or []
        blocked, indeterminate = [], []
        reported = set()
        for index, step in enumerate(steps):
            kind = step.get("kind")
            try:
                if kind == "insert":
                    findings, problems = _insert(step, checked, frames, excused, floor, keep_common)
                    reported.update((step.get("item"), finding["b"]) for finding in findings)
                elif kind == "tool":
                    findings, problems = _tool(step, checked, frames, floor, keep_common, reported)
                elif kind == "travel":
                    findings, problems = _travel(step, checked, frames, excused, floor, keep_common)
                else:
                    findings, problems = [], ["'%s' is not a kind of step this answers" % kind]
            except Exception as e:  # pylint: disable=broad-except
                # Not "clear": the question was asked and did not come back.
                findings, problems = [], [str(e) or e.__class__.__name__]
            for finding in findings:
                finding.update({"step": index, "kind": kind, "item": step.get("item")})
                blocked.append(finding)
            if problems:
                indeterminate.append({"step": index, "kind": kind, "item": step.get("item"), "reason": problems[0]})

        return {
            "success": True,
            "exception": None,
            "steps": len(steps),
            "parts": len(checked),
            "blocked": blocked,
            "indeterminate": indeterminate,
            "unchecked": unchecked,
        }
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {
            "success": False,
            "exception": str(e),
            "steps": 0,
            "parts": 0,
            "blocked": [],
            "indeterminate": [],
            "unchecked": [],
        }


if __name__ == "__main__":
    # Undecoded, so that the tree arrives as the dicts it travelled in, names
    # and placements and all, rather than as one compound (see 'process').
    path, request = wrapper_common.handle_input(decode=False)
    response = process(path, request)
    wrapper_common.handle_output(response)
