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
in the prism of the face that point lies on. The caller starts the motion where
the solid shares nothing with what it is tested against, so the prisms alone
decide.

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
from OCP.BRep import BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Splitter
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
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
from OCP.TopoDS import TopoDS, TopoDS_Compound
from OCP.TopTools import TopTools_ListOfShape

sys.path.append(os.path.dirname(__file__))
import assembly_tree

# Normals sampled per face, in each parameter direction; and the finer grid a
# face is sampled on again when none of the first lands inside it.
SAMPLES = 15
SAMPLES_FINE = 61
# mm: a torus's outline is an approximation, and splits the torus only with this.
SPLIT_FUZZY = 1e-3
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


def _facing(face, d):
    """How 'face' faces along 'd': 'none' (along it), 'one' (one way), 'both' (it turns round), or 'unknown'."""
    if _is_plane(face):
        return "none" if abs(_plane_speed(face, d)) < TURNS else "one"
    values = _speeds(face, d, SAMPLES) or _speeds(face, d, SAMPLES_FINE)
    if not values:
        return "unknown"
    if max(abs(value) for value in values) < TURNS:
        return "none"
    if min(values) < -TURNS and max(values) > TURNS:
        return "both"
    return "one"


def _compound(shapes):
    compound = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(compound)
    for shape in shapes:
        builder.Add(compound, shape)
    return compound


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


def _split(faces, tools):
    splitter = BRepAlgoAPI_Splitter()
    arguments, cutters = TopTools_ListOfShape(), TopTools_ListOfShape()
    for face in faces:
        arguments.Append(face)
    for tool in tools:
        cutters.Append(tool)
    splitter.SetArguments(arguments)
    splitter.SetTools(cutters)
    splitter.SetFuzzyValue(SPLIT_FUZZY)
    splitter.Build()
    return faces_of(splitter.Shape()) if splitter.IsDone() else None


def _unit(vector):
    length = math.sqrt(sum(c * c for c in vector))
    if length == 0.0:
        raise ValueError("a motion has to go somewhere")
    return tuple(c / length for c in vector)


def split_for(shape, direction):
    """(faces, problems): the faces of 'shape' whose prisms along 'direction' make up what it sweeps.

    The faces that sweep nothing -- a plane or a cylinder along the motion -- are
    left out: their prisms have no volume, and their edges are swept by their
    neighbours. A curved face that faces both ways along the motion is split
    along the outline the solid has seen along it, and only such faces are
    split, against the outline of only those faces: the outline of a smooth
    surface lies inside the faces that turn round, and nowhere else is cut.

    Depends on the direction and not on how far the motion goes, so a caller
    that sweeps one item again over a shorter distance splits it once.
    'problems' is empty when every face can be trusted.
    """
    direction = _unit(direction)
    d = gp_Vec(*direction)
    keep, turning, problems = [], [], []
    for face in faces_of(shape):
        facing = _facing(face, d)
        if facing == "one":
            keep.append(face)
        elif facing == "both":
            turning.append(face)
        elif facing == "unknown":
            problems.append("a face is too small to tell which way it faces")
    if turning:
        split = _split(turning, _outline(_compound(turning), direction))
        if split is None:
            return [], ["the faces could not be split along the outline"]
        for face in split:
            facing = _facing(face, d)
            if facing == "one":
                keep.append(face)
            elif facing == "both":
                problems.append("a curved face still faces both ways along its path after the split")
            elif facing == "unknown":
                problems.append("a face is too small to tell which way it faces")
    return keep, problems


def prisms(faces, vector):
    """(pieces, problems): the prism of each face along 'vector', in the order of 'faces'.

    A prism OCCT does not call a valid solid is a problem and is left out; the
    caller cannot decide for the item then, and has to say so.
    """
    pieces, problems = [], []
    motion = gp_Vec(*vector)
    for face in faces:
        try:
            piece = BRepPrimAPI_MakePrism(face, motion).Shape()
        except Exception as e:  # pylint: disable=broad-except
            problems.append("a face could not be swept: %s" % e)
            pieces.append(None)
            continue
        if not BRepCheck_Analyzer(piece).IsValid():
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
    """(volume, common) of what 'piece' shares with 'obstacle', or None if the boolean did not complete."""
    common = BRepAlgoAPI_Common(piece, obstacle)
    if not common.IsDone():
        return None
    result = common.Shape()
    return assembly_tree.volume(result), result


def hits(pieces, obstacle, floor, obstacle_box=None):
    """[(index, volume, common)] of every piece sharing more than 'floor' with 'obstacle'; None if a boolean failed.

    Pieces whose box misses the obstacle's are not intersected at all.
    """
    target = obstacle_box if obstacle_box is not None else box_of(obstacle)
    found = []
    for index, piece in enumerate(pieces):
        if piece is None or box_of(piece).IsOut(target):
            continue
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


def first_contact(faces, direction, length, obstacle, floor, resolution=0.05, iterations=16):
    """How far before the end of a motion of 'length' along 'direction' the faces first share space with 'obstacle'.

    'faces' are placed where the motion starts, already split for 'direction',
    and are known to reach the obstacle over the whole length -- only the ones
    that do need passing. A motion that stops 't' short of its end sweeps
    'prisms(faces, (length - t) * direction)'; the largest 't' that still hits
    is found by halving, to 'resolution'. None if a boolean or a prism failed.
    """
    target = box_of(obstacle)
    reaches, misses = 0.0, float(length)
    for _ in range(iterations):
        if misses - reaches <= resolution:
            break
        middle = 0.5 * (reaches + misses)
        pieces, problems = prisms(faces, tuple((length - middle) * c for c in direction))
        if problems:
            return None
        found = hits(pieces, obstacle, floor, target)
        if found is None:
            return None
        if found:
            reaches = middle
        else:
            misses = middle
    return reaches
