#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

# The region of a route's joint in which its cable may share space with the part
# it is joined to (issue #975, D13), for the interference wrapper. Runs in the
# sandbox, with OCP, on the cable's solid in the frame its route was given in.
#
# A joint is an end or a 'through' entry of the route. Its region is a cylinder
# on the joint's axis, as deep as the joint goes and as wide as the cable there,
# and within it only the joint's own stretch of the cable: the piece of the solid
# between the cable's own sections at either end of that stretch, measured along
# the path. Another stretch of the same cable passing through the cylinder, far
# along the path, is not the joint's.
#
# What it works out decides verdicts 'wrapper_interference.py' gives: raise that
# wrapper's CACHE_VERSION with any change here that changes a region.

import math

# Added to the cable's radius to make the cylinder's, in millimetres: room for
# the tessellation the radius of a built solid is measured on, and for a sweep
# that is a hair wider than its profile.
MARGIN = 0.1

# How far into the cable from an end its section there is taken, in millimetres:
# the section at the end face itself lies on that face.
END_INSET = 1e-3

# How finely a solid is tessellated to find how far it reaches from an axis.
DEFLECTION = 0.01


class JointError(Exception):
    """The joint's region could not be worked out from the cable's solid."""


def _sub(a, b):
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _unit(v):
    length = math.sqrt(_dot(v, v))
    return [c / length for c in v] if length > 0 else [0.0, 0.0, 1.0]


def arc_lengths(points):
    """The distance along the path to each sample."""
    lengths = [0.0]
    for a, b in zip(points, points[1:]):
        lengths.append(lengths[-1] + math.dist(a, b))
    return lengths


def point_at(path, lengths, s):
    """(point, tangent) at 's' along the path, interpolated between its samples."""
    points, tangents = path["points"], path["z"]
    s = min(max(s, 0.0), lengths[-1])
    for i in range(1, len(lengths)):
        if lengths[i] >= s or i == len(lengths) - 1:
            span = lengths[i] - lengths[i - 1]
            t = 0.0 if span <= 0 else (s - lengths[i - 1]) / span
            point = [a + t * (b - a) for a, b in zip(points[i - 1], points[i])]
            tangent = _unit([a + t * (b - a) for a, b in zip(tangents[i - 1], tangents[i])])
            return point, tangent
    return list(points[0]), _unit(tangents[0])


def _faces(shape):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        yield TopoDS.Face_s(explorer.Current())
        explorer.Next()


def _solids(shape):
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        yield explorer.Current()
        explorer.Next()


def _area(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, props)
    return props.Mass()


def _reach(shape):
    """Half the diagonal of the box around 'shape': no point of it is further from any point of the box."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, True)
    x0, y0, z0, x1, y1, z1 = box.Get()
    return math.dist((x0, y0, z0), (x1, y1, z1))


def _encloses(face, point):
    """Whether the outer outline of 'face' encloses 'point', which lies in its plane: in its bore counts."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON

    outline = BRepBuilderAPI_MakeFace(BRep_Tool.Surface_s(face), BRepTools.OuterWire_s(face)).Face()
    state = BRepClass_FaceClassifier(outline, gp_Pnt(*point), 1e-6).State()
    return state in (TopAbs_IN, TopAbs_ON)


def local_section(cable, point, normal):
    """The cable's own section at 'point' of its path, square to 'normal' (D9, step 1).

    The face of the solid cut by that plane whose outer outline encloses the
    point: a hollow cable's annular face counts, the point lying in its bore.
    Another stretch crossing the same plane is a face of its own, which does not
    enclose the point.
    """
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

    size = _reach(cable) * 2.0
    plane = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*point), gp_Dir(*normal)), -size, size, -size, size).Face()
    cut = BRepAlgoAPI_Common(cable, plane)
    if not cut.IsDone():
        raise JointError("the cable could not be sectioned at %s" % _at(point))
    for face in _faces(cut.Shape()):
        if _area(face) > 0 and _encloses(face, point):
            return face
    raise JointError("the cable has no section around its path at %s" % _at(point))


def _at(point):
    return "(%s)" % ", ".join("%.3f" % c for c in point)


def farthest(shape, origin, axis):
    """How far 'shape' reaches from the line through 'origin' along 'axis', measured on a fine tessellation."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopLoc import TopLoc_Location

    BRepMesh_IncrementalMesh(shape, DEFLECTION, False, 0.1, True)
    axis = _unit(axis)
    reach = 0.0
    for face in _faces(shape):
        location = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face, location)
        if mesh is None:
            continue
        transform = location.Transformation()
        for i in range(1, mesh.NbNodes() + 1):
            node = mesh.Node(i).Transformed(transform)
            offset = _sub([node.X(), node.Y(), node.Z()], origin)
            along = _dot(offset, axis)
            reach = max(reach, math.sqrt(max(0.0, _dot(offset, offset) - along * along)))
    return reach


def stretch_piece(cable, path, lengths, low, high, joint_section):
    """The piece of the cable between 'low' and 'high' along its path (D9, step 3).

    Cut at each end of the stretch that is not an end of the cable with the
    cable's own section there, which severs it however wide it is at that point
    and touches no other stretch, and kept by connection: the piece that holds
    the joint's own section.
    """
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Splitter
    from OCP.TopTools import TopTools_ListOfShape

    tools = TopTools_ListOfShape()
    for s, inside in ((low, low > 0.0), (high, high < lengths[-1])):
        if inside:
            point, tangent = point_at(path, lengths, s)
            tools.Append(local_section(cable, point, tangent))
    if tools.Size() == 0:
        return cable
    arguments = TopTools_ListOfShape()
    arguments.Append(cable)
    splitter = BRepAlgoAPI_Splitter()
    splitter.SetArguments(arguments)
    splitter.SetTools(tools)
    splitter.Build()
    if not splitter.IsDone():
        raise JointError("the cable could not be cut at the ends of the joint's stretch")
    best, best_area = None, 0.0
    for solid in _solids(splitter.Shape()):
        common = BRepAlgoAPI_Common(solid, joint_section)
        area = _area(common.Shape()) if common.IsDone() else 0.0
        if area > best_area:
            best, best_area = solid, area
    if best is None:
        raise JointError("no piece of the cable holds the joint's own section")
    return best


def region(cable, path, joint):
    """The solid in which the cable may share space with the part at 'joint', in the cable's frame.

    'joint' is {'kind': 'first' | 'last' | 'through', 'index': its sample,
    'depth': the push distance or None, 'radius': the profile's outer radius,
    or None where only the built solid can say}.

    The cylinder is as wide as the joint's own stretch reaches from the axis,
    which is the profile's radius where the stretch is straight; the stretch,
    cut from the cable by connection, is what keeps another stretch of the
    cable passing through the cylinder from being excused.
    """
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    lengths = arc_lengths(path["points"])
    kind = joint["kind"]
    at = {"first": 0.0, "last": lengths[-1]}.get(kind)
    if at is None:
        at = lengths[joint["index"]]
    origin, tangent = point_at(path, lengths, at)
    # Into the cable: along the path from the first end, against it from the
    # last, and the path's own way at a 'through' entry, which runs both ways.
    axis = [-c for c in tangent] if kind == "last" else tangent
    inset = {"first": END_INSET, "last": lengths[-1] - END_INSET}.get(kind, at)
    section_point, section_normal = point_at(path, lengths, inset)
    section = local_section(cable, section_point, section_normal)

    depth = joint.get("depth")
    if depth is None or depth <= 0:
        declared = joint.get("radius")
        depth = 2.0 * (declared if declared else farthest(section, section_point, section_normal))
    if kind == "first":
        low, high = 0.0, depth
    elif kind == "last":
        low, high = lengths[-1] - depth, lengths[-1]
    else:
        low, high = at - depth, at + depth
    piece = stretch_piece(cable, path, lengths, max(0.0, low), min(lengths[-1], high), section)

    # As far as the joint's own stretch reaches from its axis, and never less
    # than the profile's radius: a cable that bends on its way into a grommet
    # strays off the axis within the joint, and is still the joint's.
    radius = max(joint.get("radius") or 0.0, farthest(piece, origin, axis))
    back = depth if kind == "through" else MARGIN
    base = [o - back * a for o, a in zip(origin, axis)]
    cylinder = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*base), gp_Dir(*axis)), radius + MARGIN, back + depth).Shape()
    common = BRepAlgoAPI_Common(cylinder, piece)
    if not common.IsDone():
        raise JointError("the joint's region could not be cut from the cable")
    return common.Shape()
