#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a solid sweeps as it moves along a straight line, as pieces a boolean can trust.

OCCT cannot sweep a solid directly: 'BRepPrimAPI_MakePrism' raises "Solids are
not Processed", and fusing the prisms of a solid's faces into one swept solid
comes back with no solid in it. What does hold is the prism of each face on its
own, tested against an obstacle on its own -- as long as the face faces one way
along the motion. A curved face that turns round inside itself (a sphere, a
lying cylinder, a fillet on an angled path) has its outline in the middle of the
face rather than on its edges, and its prism is then wrong. So such faces are
first split along their outline, which is what OCCT's hidden-line algorithm
computes.

Why the pieces are the whole of it: a point the solid passes through is either
inside the solid where it starts, or is reached from a point of the solid's
boundary by moving along the motion no further than the motion goes -- so it is
in the prism of the face that point lies on -- and of a face that leads, one
whose outward normal is with the motion, since that is where the point left the
solid. The caller starts the motion where the solid shares nothing with what it
is tested against, so the prisms alone decide, and those of the leading faces
are enough ('split_for(..., leading=True)').

Nothing here is trusted unverified. A curved face that still faces both ways
after the split, a face too small to sample, a prism OCCT does not call a valid
solid: each is a problem the caller reports as "could not be checked", and
never as "clear". A mesh is not a fallback: a prism per triangle of one was
wrong both ways when it was tried (a sphere through a wider hole came back
blocked, a ring through a narrower slot came back clear) and took ten seconds.

A turn about an axis ('sweep_rotation') is here as far as it can be trusted,
and no check uses it yet: a curved face whose speed about the axis changes sign
inside it has no outline OCCT computes, so it is reported rather than guessed
at, until such faces are divided in their own parameters until each is
one-signed.
"""

# A change to what this answers is a change to the CACHE_VERSION of
# 'wrapper_insertion', which is the number the cache reads (see
# 'partcad.code_version').

import math
import os
import sys

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Splitter
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism, BRepPrimAPI_MakeRevol
from OCP.BRepTools import BRepTools
from OCP.BRepTopAdaptor import BRepTopAdaptor_FClass2d
from OCP.GeomAbs import GeomAbs_Plane
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pln, gp_Pnt, gp_Pnt2d, gp_Vec
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape, HLRBRep_TypeOfResultingEdge
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_IN, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.ShapeFix import ShapeFix_Wireframe
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS
from OCP.TopTools import TopTools_ListOfShape

sys.path.append(os.path.dirname(__file__))
import assembly_tree

# Normals sampled per face, in each parameter direction; and the finer grid a
# face is sampled on again when none of the first lands inside it.
SAMPLES = 15
SAMPLES_FINE = 61
# mm: a torus's outline is an approximation, and splits the torus only with
# some give. Tried in turn until every piece faces one way, which is what each
# piece is checked for whatever the give: a 0.127 mm fillet ring of a bearing,
# square to a motion a millionth of a radian off -X, was left whole with the
# first and split cleanly with the second, and another torus the other way round.
SPLIT_FUZZIES = (1e-3, 1e-2, 1e-4)
# |n.d| below this is "along the motion".
TURNS = 1e-6


def faces_of(shape):
    found, explorer = [], TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        found.append(TopoDS.Face_s(explorer.Current()))
        explorer.Next()
    return found


def _edges_of(shape):
    found, explorer = [], TopExp_Explorer(shape, TopAbs_EDGE)
    while explorer.More():
        found.append(explorer.Current())
        explorer.Next()
    return found


def box_of(shape):
    """The box around 'shape', empty (and so out of every other box) when it has no extent."""
    box = assembly_tree.box(shape)
    return box if box is not None else Bnd_Box()


def _is_plane(face):
    return BRepAdaptor_Surface(face).GetType() == GeomAbs_Plane


def _plane_speed(face, d):
    """n.d of a planar face: one number, from its plane, with the face's orientation."""
    normal = BRepAdaptor_Surface(face).Plane().Axis().Direction()
    value = normal.X() * d.X() + normal.Y() * d.Y() + normal.Z() * d.Z()
    return -value if face.Orientation() == TopAbs_REVERSED else value


def _speeds(face, speed, samples):
    """n.speed(p) at points p sampled inside the trimmed face (never outside it: a split piece shares its surface).

    'speed' is a vector, the same everywhere for a straight motion, or a
    function of the point for a turn.
    """
    if not callable(speed):
        constant = speed

        def speed(_point):
            return constant

    surface = BRepAdaptor_Surface(face)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    inside = BRepTopAdaptor_FClass2d(face, 1e-7)
    found = []
    for i in range(samples):
        for j in range(samples):
            u = u0 + (u1 - u0) * (i + 0.5) / samples
            v = v0 + (v1 - v0) * (j + 0.5) / samples
            if inside.Perform(gp_Pnt2d(u, v)) != TopAbs_IN:
                continue
            p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
            surface.D1(u, v, p, du, dv)
            n = du.Crossed(dv)
            if n.Magnitude() < 1e-12:
                continue
            n.Normalize()
            if face.Orientation() == TopAbs_REVERSED:
                n.Reverse()
            found.append(n.Dot(speed(p)))
    return found


# How a face faces along a motion: along it, ahead (its outward normal with the
# motion: it leads), behind (it trails), turning round, or too small to tell.
NONE, AHEAD, BEHIND, BOTH, UNKNOWN = "none", "ahead", "behind", "both", "unknown"


def _facing(face, d):
    """How 'face' faces along 'd': NONE, AHEAD, BEHIND, BOTH or UNKNOWN."""
    if _is_plane(face):
        speed = _plane_speed(face, d)
        return NONE if abs(speed) < TURNS else (AHEAD if speed > 0 else BEHIND)
    values = _speeds(face, d, SAMPLES) or _speeds(face, d, SAMPLES_FINE)
    if not values:
        return UNKNOWN
    if max(abs(value) for value in values) < TURNS:
        return NONE
    if min(values) < -TURNS and max(values) > TURNS:
        return BOTH
    return AHEAD if max(values) > TURNS else BEHIND


def _outline(shape, direction):
    """The 3D edges of the outline of 'shape' seen along 'direction', visible and hidden."""
    algo = HLRBRep_Algo()
    algo.Add(shape)
    algo.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*direction))))
    algo.Update()
    algo.Hide()
    result = HLRBRep_HLRToShape(algo)
    edges = []
    for visible in (True, False):
        compound = result.CompoundOfEdges(HLRBRep_TypeOfResultingEdge.HLRBRep_OutLine, visible, True)
        if compound is not None and not compound.IsNull():
            edges += _edges_of(compound)
    return edges


def _split(faces, tools, fuzzy=SPLIT_FUZZIES[0]):
    splitter = BRepAlgoAPI_Splitter()
    arguments, cutters = TopTools_ListOfShape(), TopTools_ListOfShape()
    for face in faces:
        arguments.Append(face)
    for tool in tools:
        cutters.Append(tool)
    splitter.SetArguments(arguments)
    splitter.SetTools(cutters)
    splitter.SetFuzzyValue(fuzzy)
    splitter.Build()
    return faces_of(splitter.Shape()) if splitter.IsDone() else None


def _normal_speed(surface, face, u, v, d):
    """n.d at (u, v) of 'face', its orientation counted; None where the surface has no normal."""
    p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
    surface.D1(u, v, p, du, dv)
    n = du.Crossed(dv)
    if n.Magnitude() < 1e-12:
        return None
    n.Normalize()
    value = n.Dot(d)
    return -value if face.Orientation() == TopAbs_REVERSED else value


def _crossings(surface, face, inside, d, along_v, samples):
    """Where n.d changes sign along each line of 'face' at a fixed u (along_v) or v: one list per line, or None.

    Each crossing is found to a millionth of the parameter range between the
    two samples that bracket it. None where a line meets the face nowhere.
    """
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    lines = []
    for i in range(samples):
        fixed = (u0 + (u1 - u0) * (i + 0.5) / samples) if along_v else (v0 + (v1 - v0) * (i + 0.5) / samples)
        low, high = (v0, v1) if along_v else (u0, u1)

        def at(t, fixed=fixed):
            u, v = (fixed, t) if along_v else (t, fixed)
            if inside.Perform(gp_Pnt2d(u, v)) != TopAbs_IN:
                return None
            return _normal_speed(surface, face, u, v, d)

        ts = [low + (high - low) * (j + 0.5) / samples for j in range(samples)]
        values = [(t, at(t)) for t in ts]
        values = [(t, value) for t, value in values if value is not None and abs(value) >= TURNS]
        if not values:
            continue
        found = []
        for (ta, a), (tb, b) in zip(values, values[1:]):
            if (a > 0) == (b > 0):
                continue
            for _ in range(40):
                if tb - ta <= (high - low) * 1e-6:
                    break
                tm = 0.5 * (ta + tb)
                m = at(tm)
                if m is None:
                    break
                if (m > 0) == (a > 0):
                    ta, a = tm, m
                else:
                    tb, b = tm, m
            found.append(0.5 * (ta + tb))
        lines.append(found)
    return lines


# How closely the places a face turns round along each of its parameter lines
# have to agree, as a fraction of the face, for those to be where it does: on a
# cone, a cylinder or anything else swept along a line they are the same place
# to the last bisection, and on a thread's flank within a few ten-thousandths.
ISO_EXACT = 1e-5
ISO_CLOSE = 0.01


def _iso_lines(face, d, samples=SAMPLES, agree=ISO_CLOSE):
    """Edges along the parameter lines 'face' turns round on, where its outline runs along one; [] where it does not.

    A face's outline is where its normal turns square to the motion. On a
    surface drawn as a sweep - a thread's flank, a fillet, a cylinder lying
    across the motion - that is often a line of the surface's own parameters,
    and HLR, which finds it as a curve in space, can return it in pieces that
    split nothing. Asked along each parameter in turn: if every line across the
    face changes sign the same number of times, at the same place give or take
    a hundredth of the face, those places are where it turns round.
    """
    surface = BRepAdaptor_Surface(face)
    inside = BRepTopAdaptor_FClass2d(face, 1e-7)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    location = TopLoc_Location()
    geometry = BRep_Tool.Surface_s(face, location)
    for along_v in (True, False):
        lines = _crossings(surface, face, inside, d, along_v, samples)
        counts = {len(found) for found in lines}
        if not lines or len(counts) != 1 or 0 in counts:
            continue
        span = (v1 - v0) if along_v else (u1 - u0)
        places = []
        for k in range(counts.pop()):
            values = [found[k] for found in lines]
            if max(values) - min(values) > agree * span:
                places = []
                break
            places.append(sum(values) / len(values))
        if not places:
            continue
        edges = []
        for place in places:
            curve = geometry.VIso(place) if along_v else geometry.UIso(place)
            low, high = (u0, u1) if along_v else (v0, v1)
            margin = 0.01 * (high - low)
            first, last = max(low - margin, curve.FirstParameter()), min(high + margin, curve.LastParameter())
            maker = BRepBuilderAPI_MakeEdge(curve, first, last)
            if maker.IsDone():
                edges.append(maker.Edge().Moved(location))
        if edges:
            return edges
    return []


def _unit(vector):
    length = math.sqrt(sum(c * c for c in vector))
    if length == 0.0:
        raise ValueError("a motion has to go somewhere")
    return tuple(c / length for c in vector)


def split_for(shape, direction, leading=False):
    """(faces, problems): the faces of 'shape' whose prisms along 'direction' make up what it sweeps.

    The faces that sweep nothing -- a plane or a cylinder along the motion -- are
    left out: their prisms have no volume, and their edges are swept by their
    neighbours. A curved face that faces both ways along the motion is split
    along the outline it has seen along it, and only such faces are split, each
    against its own outline alone: the outline of a smooth surface lies inside
    the faces that turn round, and nowhere else is cut. One face at a time,
    because splitting them all against all their outlines at once asks every
    face about every edge: on an imported collar of 33 such faces that was 68
    seconds against 5, and cut slivers off faces that needed no cut.

    With 'leading', only the faces that lead are kept: what a solid sweeps is the
    solid where it starts and the prisms of its leading faces -- a point it
    sweeps that is not in it where it starts was last left through one of them
    -- so a caller that knows the start shares space with nothing it asks about
    needs half the prisms.

    Depends on the direction and not on how far the motion goes, so a caller
    that sweeps one item again over a shorter distance splits it once.
    'problems' is empty when every face can be trusted.
    """
    direction = _unit(direction)
    d = gp_Vec(*direction)
    wanted = (AHEAD,) if leading else (AHEAD, BEHIND)
    keep, turning, problems = [], [], []
    for face in faces_of(shape):
        facing = _facing(face, d)
        if facing in wanted:
            keep.append(face)
        elif facing == BOTH:
            turning.append(face)
        elif facing == UNKNOWN:
            problems.append("a face is too small to tell which way it faces")
    for turns in turning:
        found, facings = _split_turning(turns, direction, d)
        if found is None:
            return [], ["the faces could not be split along the outline"]
        for face, facing in zip(found, facings):
            if facing in wanted:
                keep.append(face)
            elif facing == BOTH:
                problems.append("a curved face still faces both ways along its path after the split")
            elif facing == UNKNOWN:
                problems.append("a face is too small to tell which way it faces")
    return keep, problems


def _split_turning(turns, direction, d):
    """(pieces, facings) of a face that turns round, split where it does: along its outline, else its parameter lines.

    Along its own parameter lines first where it turns round exactly along
    them -- a cone along two of its lines, a cylinder along two of its own --
    which cuts it where it turns and nowhere else: HLR's outline of a cone is a
    fit, and a split along a fit leaves slivers whose prisms OCCT does not call
    valid solids, which the ends of the worm in OpenVMP's Don1 arm were. Then
    the outline, with each give in turn; then, if a piece still faces both
    ways, the parameter lines it turns round along to a hundredth of the face,
    from the face as it was: an outline that did not cut it can still be left
    printed on it, and spoil a second split. Every piece is checked for which
    way it faces whatever split it, and one that still faces both ways is
    handed back as such, to be said.
    """
    for lines in (_iso_lines(turns, d, agree=ISO_EXACT),):
        for fuzzy in SPLIT_FUZZIES if lines else ():
            split = _split([turns], lines, fuzzy)
            if split is not None and BOTH not in [_facing(face, d) for face in split]:
                return split, [_facing(face, d) for face in split]
    outline = _outline(turns, direction)
    found, facings = None, None
    for fuzzy in SPLIT_FUZZIES if outline else (None,):
        split = _split([turns], outline, fuzzy) if outline else [turns]
        if split is None:
            continue
        these = [_facing(face, d) for face in split]
        if found is None or BOTH not in these:
            found, facings = split, these
        if BOTH not in these:
            return found, facings
    lines = _iso_lines(turns, d)
    for fuzzy in SPLIT_FUZZIES if lines else ():
        split = _split([turns], lines, fuzzy)
        if split is None:
            continue
        these = [_facing(face, d) for face in split]
        if BOTH not in these:
            return split, these
    return found, facings


# mm: the edges shorter than this a face's prism is built again without, when
# OCCT does not call the first a valid solid. The cones at the ends of an
# imported worm carry edges a thousandth of a millimetre long, where the thread
# was cut through them, and their prisms were refused for them.
SMALL_EDGES = (1e-3, 1e-2)


def _without_small_edges(face, precision):
    """'face' with its edges shorter than 'precision' merged into their neighbours, or None."""
    fix = ShapeFix_Wireframe(face)
    fix.SetPrecision(precision)
    fix.FixSmallEdges()
    fix.FixWireGaps()
    fixed = faces_of(fix.Shape())
    return fixed[0] if len(fixed) == 1 else None


def _prism(face, motion):
    """The prism of 'face' along 'motion' if OCCT calls it a valid solid, built again without tiny edges if need be."""
    piece = BRepPrimAPI_MakePrism(face, motion).Shape()
    if BRepCheck_Analyzer(piece).IsValid():
        return piece
    for precision in SMALL_EDGES:
        fixed = _without_small_edges(face, precision)
        if fixed is None:
            continue
        piece = BRepPrimAPI_MakePrism(fixed, motion).Shape()
        if BRepCheck_Analyzer(piece).IsValid():
            return piece
    return None


def prisms(faces, vector):
    """(pieces, problems): the prism of each face along 'vector', in the order of 'faces'.

    A prism OCCT does not call a valid solid is built again from the face with
    its tiny edges merged away ('SMALL_EDGES'), which moves the face by no more
    than that; one still not valid is a problem and is left out, and the caller
    cannot decide for the item then, and has to say so.
    """
    pieces, problems = [], []
    motion = gp_Vec(*vector)
    for face in faces:
        try:
            piece = _prism(face, motion)
        except Exception as e:  # pylint: disable=broad-except
            problems.append("a face could not be swept: %s" % e)
            pieces.append(None)
            continue
        if piece is None:
            problems.append("a face's prism is not a valid solid")
            pieces.append(None)
            continue
        pieces.append(piece)
    return pieces, problems


def sweep(shape, vector):
    """(pieces, problems): what 'shape', placed where the motion starts, sweeps along 'vector'."""
    faces, problems = split_for(shape, vector)
    if problems:
        return [], problems
    pieces, problems = prisms(faces, vector)
    return [piece for piece in pieces if piece is not None], problems


def sweep_rotation(shape, axis_point, axis_direction, angle_degrees):
    """(pieces, problems): what 'shape', placed where the turn starts, sweeps turning about the axis.

    One revolution per face. A planar face square to the axis turns within
    itself and is left out; a planar face the axis lies in is split along the
    axis first, or OCCT refuses it. A curved face whose speed about the axis
    changes sign inside it is reported, not guessed at: no check relies on this
    until such faces are divided until each is one-signed.
    """
    axis = gp_Ax1(gp_Pnt(*axis_point), gp_Dir(*axis_direction))
    a = gp_Vec(*axis_direction)
    o = gp_Pnt(*axis_point)

    def speed(point):
        return a.Crossed(gp_Vec(o, point))

    def turns_round(face):
        values = _speeds(face, speed, SAMPLES)
        return bool(values) and min(values) < -TURNS and max(values) > TURNS

    pieces, problems = [], []
    for face in faces_of(shape):
        surface = BRepAdaptor_Surface(face)
        planar = surface.GetType() == GeomAbs_Plane
        if planar and abs(surface.Plane().Axis().Direction().Dot(axis.Direction())) > 1 - 1e-9:
            continue
        if not planar and turns_round(face):
            problems.append("a curved face turns round inside itself as it turns")
            continue
        parts = [face]
        if planar and turns_round(face):
            normal = gp_Vec(surface.Plane().Axis().Direction())
            cutter = BRepBuilderAPI_MakeFace(gp_Pln(o, gp_Dir(normal.Crossed(a))), -1e5, 1e5, -1e5, 1e5).Face()
            parts = _split([face], [cutter]) or []
        for part in parts:
            try:
                pieces.append(BRepPrimAPI_MakeRevol(part, axis, math.radians(angle_degrees)).Shape())
            except Exception:  # pylint: disable=broad-except
                problems.append("a face could not be turned about the axis")
    return pieces, problems


def common_volume(piece, obstacle):
    """(volume, common) of what 'piece' shares with 'obstacle', or None if the boolean did not complete.

    On every core the sandbox has: a prism of a curved face through a part of a
    hundred faces can take half a minute on one, and about half that on several.
    """
    common = BRepAlgoAPI_Common()
    arguments, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
    arguments.Append(piece)
    tools.Append(obstacle)
    common.SetArguments(arguments)
    common.SetTools(tools)
    common.SetRunParallel(True)
    common.Build()
    if not common.IsDone():
        return None
    result = common.Shape()
    return assembly_tree.volume(result), result


def hits(pieces, obstacle, floor, obstacle_box=None, before=None):
    """[(index, volume, common)] of every piece sharing more than 'floor' with 'obstacle'; None if a boolean failed.

    Pieces whose box misses the obstacle's are not intersected at all.
    'before', when given, is called before each boolean: one boolean against a
    part of a thousand faces can take half a minute, and a caller with a clock
    to keep raises from it to stop between them.
    """
    target = obstacle_box if obstacle_box is not None else box_of(obstacle)
    found = []
    for index, piece in enumerate(pieces):
        if piece is None or box_of(piece).IsOut(target):
            continue
        if before is not None:
            before()
        measured = common_volume(piece, obstacle)
        if measured is None:
            return None
        volume, common = measured
        if volume > floor:
            found.append((index, volume, common))
    return found


def swept_into(pieces, obstacle, floor):
    """The largest volume any one piece shares with 'obstacle' (0.0 when none clears 'floor'); None if a boolean failed."""
    found = hits(pieces, obstacle, floor)
    if found is None:
        return None
    return max((volume for _, volume, _ in found), default=0.0)


def first_contact(faces, direction, length, obstacle, floor, resolution=0.05, iterations=16, before=None):
    """How far before the end of a motion of 'length' along 'direction' the faces first share space with 'obstacle'.

    'faces' are placed where the motion starts, already split for 'direction',
    and are known to reach the obstacle over the whole length -- only the ones
    that do need passing. A motion that stops 't' short of its end sweeps
    'prisms(faces, (length - t) * direction)'; the largest 't' that still hits
    is found by halving, to 'resolution'. None if a boolean or a prism failed.

    'obstacle' is one shape, or one per face: what that face's whole prism
    shares with the obstacle, which is all a shorter prism of the same face can
    share with it -- and is a few faces where the part it was cut from can be a
    thousand, which is the difference between a second and a minute a boolean.
    'before' is as 'hits' takes it.
    """
    targets = list(obstacle) if isinstance(obstacle, (list, tuple)) else [obstacle] * len(faces)
    if len(targets) != len(faces):
        raise ValueError("one obstacle per face, or one for all of them")
    boxes = [box_of(target) for target in targets]
    reaches, misses = 0.0, float(length)
    for _ in range(iterations):
        if misses - reaches <= resolution:
            break
        middle = 0.5 * (reaches + misses)
        pieces, problems = prisms(faces, tuple((length - middle) * c for c in direction))
        if problems:
            return None
        touches = False
        for piece, target, box in zip(pieces, targets, boxes):
            found = hits([piece], target, floor, box, before)
            if found is None:
                return None
            if found:
                touches = True
                break
        if touches:
            reaches = middle
        else:
            misses = middle
    return reaches
