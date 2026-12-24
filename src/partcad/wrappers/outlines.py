#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which faces a drawing's lines bound, and which of its lines bound none: the rule both drawing readers follow.

A drawing is lines -- the entities of a DXF layer, the unfilled elements of an
SVG -- and a sketch is faces, so a reader has to decide what the lines enclose.
The rule here is the one a person reading the drawing applies:

* lines are taken together wherever they **touch or cross**, whichever entity or
  element drew them, and each such connected group of lines encloses what its
  **outer boundary** encloses. Four lines meeting end to end enclose a
  rectangle; an outline drawn in pieces that stop where a bend line meets it
  encloses the whole plate, not the part on one side of the bend; a drawing of
  a cylinder -- an ellipse on top, half of one below, two lines between them,
  the hidden half of the bottom crossing the top -- encloses its silhouette;
* a group inside the area another group encloses is a **hole** in it, a group
  inside that hole is an island in it again, and so on, alternately: a plate
  and the circles drawn inside it are a plate with holes;
* the lines of a group that are not on its outer boundary -- a bend line across
  a plate, the near edge of the cylinder's top, a line that ends inside the
  area or sticks out of it -- bound no face, and stay the **wires** they are,
  beside the faces; so do the lines of a group that encloses nothing at all,
  such as an outline with a gap in it.

Lines are joined end to end the way the drawing joins them (within 'tolerance'
of each other), and crossings are found by OpenCASCADE's general fuse, so a line
drawn twice is one line. The lines of one call are in one plane, the drawing's;
lines that are not, and close, are an error ('NotFlat'), for the reader to
report.

This used to be done by joining lines end to end, first come first served
('ShapeAnalysis_FreeBounds.ConnectEdgesToWires', as CadQuery's DXF importer
does) and making a face of each wire that happened to close. Where three lines
meet -- an outline and a bend line that ends on it, the corner of a drawing of
a solid -- that join goes whichever way it met first, and a closed outline came
out open, or a hole as the only face of the drawing.

Imports OCP and nothing of PartCAD's: it runs in the sandbox, beside the
reader that calls it.
"""


class NotFlat(ValueError):
    """The lines close an outline but are not in one plane, so nothing can be the face they bound."""


def _shapes(shape, kind):
    from OCP.TopExp import TopExp_Explorer

    explorer = TopExp_Explorer(shape, kind)
    found = []
    while explorer.More():
        found.append(explorer.Current())
        explorer.Next()
    return found


def edges_of(shapes):
    """Every edge of 'shapes', in order."""
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopoDS import TopoDS

    return [
        TopoDS.Edge_s(edge)  # pyright: ignore[reportAttributeAccessIssue]
        for shape in shapes
        for edge in _shapes(shape, TopAbs_ShapeEnum.TopAbs_EDGE)
    ]


def compound(shapes):
    """'shapes' as one compound."""
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    result = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(result)
    for shape in shapes:
        builder.Add(result, shape)
    return result


def joined(edges, tolerance):
    """'edges' joined end to end into as few wires as they make: for lines that bound no face."""
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_HSequenceOfShape

    sequence = TopTools_HSequenceOfShape()
    for edge in edges:
        sequence.Append(edge)
    if sequence.Length() == 0:
        return []
    out = TopTools_HSequenceOfShape()
    ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(sequence, tolerance, False, out)
    return [
        TopoDS.Wire_s(out.Value(index))  # pyright: ignore[reportAttributeAccessIssue]
        for index in range(1, out.Length() + 1)
    ]


def _split(edges, tolerance):
    """'edges' cut where they touch or cross one another, and sharing a vertex wherever they meet."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_BuilderAlgo
    from OCP.TopTools import TopTools_ListOfShape

    if len(edges) == 1:
        # Nothing to meet: the general fuse wants two things to fuse.
        return compound(edges)
    arguments = TopTools_ListOfShape()
    for edge in edges:
        arguments.Append(edge)
    fuse = BRepAlgoAPI_BuilderAlgo()
    fuse.SetArguments(arguments)
    # Ends within 'tolerance' of each other are one end, as the reader's own
    # joining always took them to be.
    fuse.SetFuzzyValue(tolerance)
    fuse.SetNonDestructive(True)
    fuse.Build()
    if not fuse.IsDone():
        raise ValueError("the lines of the drawing could not be intersected with each other")
    return fuse.Shape()


def _plane(shape, tolerance):
    """The plane every line of 'shape' lies in, facing up where it can, or None where there is none."""
    from OCP.BRepLib import BRepLib_FindSurface
    from OCP.Geom import Geom_Plane
    from OCP.gp import gp_Dir, gp_Pln

    found = BRepLib_FindSurface(shape, max(tolerance, 1e-7), True, True)
    if not found.Found():
        return None
    plane = found.Surface()
    if not isinstance(plane, Geom_Plane):
        return None
    pln = plane.Pln()
    normal = pln.Axis().Direction()
    # Faces facing up, so that a sketch is extruded upwards from it, as it
    # always was; of a plane on edge, towards +Y or +X.
    key = (normal.Z(), normal.Y(), normal.X())
    if next((value for value in key if abs(value) > 1e-9), 0.0) < 0:
        normal = gp_Dir(-normal.X(), -normal.Y(), -normal.Z())
    return gp_Pln(pln.Location(), normal)


def _groups(split):
    """The edges of 'split' in groups that connect, each in the order they were found, and whether each closes.

    A group of lines that connect encloses something exactly when it has as
    many lines as points where they meet, or more: a tree of lines -- a line,
    a fork -- has one point more than it has lines, and every line beyond that
    closes a loop.
    """
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape, TopTools_IndexedMapOfShape

    edges = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(split, TopAbs_ShapeEnum.TopAbs_EDGE, edges)
    ends = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(split, TopAbs_ShapeEnum.TopAbs_VERTEX, TopAbs_ShapeEnum.TopAbs_EDGE, ends)
    parent = list(range(edges.Extent() + 1))

    def root(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for vertex in range(1, ends.Extent() + 1):
        meeting = [edges.FindIndex(edge) for edge in ends.FindFromIndex(vertex)]
        for index in meeting[1:]:
            parent[root(index)] = root(meeting[0])
    groups = {}
    for index in range(1, edges.Extent() + 1):
        groups.setdefault(root(index), []).append(
            TopoDS.Edge_s(edges.FindKey(index))  # pyright: ignore[reportAttributeAccessIssue]
        )
    points = {}
    for vertex in range(1, ends.Extent() + 1):
        first = ends.FindFromIndex(vertex).First()
        group = root(edges.FindIndex(first))
        points[group] = points.get(group, 0) + 1
    return [(group, len(group) >= points.get(key, 0)) for key, group in groups.items()]


def _uv_bounds(pln, shapes):
    """The bounds, in 'pln''s own coordinates, of what 'shapes' draw."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.ElSLib import ElSLib
    from OCP.gp import gp_Pnt

    box = Bnd_Box()
    for shape in shapes:
        BRepBndLib.Add_s(shape, box)
    x0, y0, z0, x1, y1, z1 = box.Get()
    us, vs = [], []
    for x in (x0, x1):
        for y in (y0, y1):
            for z in (z0, z1):
                u, v = ElSLib.Parameters_s(pln, gp_Pnt(x, y, z))
                us.append(u)
                vs.append(v)
    return min(us), max(us), min(vs), max(vs)


def _enclosed(group, pln, tolerance):
    """What 'group' encloses, as '(faces on pln, the edges bounding them, the splitter that found them)'.

    A face as large as the plane around the group is split by its lines: the
    piece that reaches the face's own border is what lies outside them, and
    what that piece has holes for is what they enclose -- each hole one area,
    bounded by the group's outer boundary there, whatever lines the group draws
    inside it. A line that ends inside an area, or outside them all, is
    INTERNAL to the piece it lies in, and bounds nothing.
    """
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_Orientation, TopAbs_ShapeEnum
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape, TopTools_ListOfShape

    u0, u1, v0, v1 = _uv_bounds(pln, group)
    margin = max(u1 - u0, v1 - v0, 1.0)
    around = BRepBuilderAPI_MakeFace(pln, u0 - margin, u1 + margin, v0 - margin, v1 + margin).Face()
    splitter = BRepAlgoAPI_Splitter()
    arguments = TopTools_ListOfShape()
    arguments.Append(around)
    tools = TopTools_ListOfShape()
    for edge in group:
        tools.Append(edge)
    splitter.SetArguments(arguments)
    splitter.SetTools(tools)
    splitter.SetFuzzyValue(tolerance)
    splitter.Build()
    if not splitter.IsDone():
        raise ValueError("the lines of the drawing could not be made into faces")

    outside = None
    for piece in _shapes(splitter.Shape(), TopAbs_ShapeEnum.TopAbs_FACE):
        piece = TopoDS.Face_s(piece)  # pyright: ignore[reportAttributeAccessIssue]
        pu0, pu1, pv0, pv1 = BRepTools.UVBounds_s(piece)
        if pu0 < u0 - margin / 2 or pu1 > u1 + margin / 2 or pv0 < v0 - margin / 2 or pv1 > v1 + margin / 2:
            outside = piece
            break
    faces = []
    bounding = TopTools_IndexedMapOfShape()
    if outside is None:
        return faces, bounding, splitter
    border = BRepTools.OuterWire_s(outside)
    for wire in _shapes(outside, TopAbs_ShapeEnum.TopAbs_WIRE):
        if wire.IsSame(border):
            continue
        edges = _shapes(wire, TopAbs_ShapeEnum.TopAbs_EDGE)
        if any(edge.Orientation() == TopAbs_Orientation.TopAbs_INTERNAL for edge in edges):
            continue
        # The wire is the hole's in the piece outside; reversed, it is the
        # outer boundary of what it encloses, and 'Inside' makes the face of
        # the area inside it, facing as the plane does.
        maker = BRepBuilderAPI_MakeFace(
            pln, TopoDS.Wire_s(wire.Reversed()), True  # pyright: ignore[reportAttributeAccessIssue]
        )
        if not maker.IsDone():
            continue
        faces.append(maker.Face())
        for edge in edges:
            bounding.Add(edge)
    return faces, bounding, splitter


def _point_of(face):
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopoDS import TopoDS

    return BRep_Tool.Pnt_s(
        TopoDS.Vertex_s(_shapes(face, TopAbs_ShapeEnum.TopAbs_VERTEX)[0])  # pyright: ignore[reportAttributeAccessIssue]
    )


def _box(shape):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    return box


def _nested(areas, tolerance):
    """'areas' -- what each group encloses -- as faces: a hole where one is inside another, alternately.

    Areas of different groups do not cross: lines that crossed would be one
    group. So each is inside another or outside it, and a point of its outline
    tells which.
    """
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.TopAbs import TopAbs_ShapeEnum, TopAbs_State
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_ListOfShape

    boxes = [_box(area) for area in areas]
    inside = []
    for index, area in enumerate(areas):
        point = _point_of(area)
        containing = []
        for other, candidate in enumerate(areas):
            if other == index or boxes[other].IsOut(point):
                continue
            state = BRepClass_FaceClassifier(candidate, point, tolerance).State()
            if state == TopAbs_State.TopAbs_IN:
                containing.append(other)
        inside.append(containing)
    depth = [len(containing) for containing in inside]
    faces = []
    for index, area in enumerate(areas):
        if depth[index] % 2:
            continue
        holes = [other for other in range(len(areas)) if depth[other] == depth[index] + 1 and index in inside[other]]
        if not holes:
            faces.append(area)
            continue
        arguments = TopTools_ListOfShape()
        arguments.Append(area)
        tools = TopTools_ListOfShape()
        for hole in holes:
            tools.Append(areas[hole])
        cut = BRepAlgoAPI_Cut()
        cut.SetArguments(arguments)
        cut.SetTools(tools)
        cut.Build()
        if not cut.IsDone():
            raise ValueError("the holes of the drawing could not be cut out of the outline around them")
        faces.extend(
            TopoDS.Face_s(face)  # pyright: ignore[reportAttributeAccessIssue]
            for face in _shapes(cut.Shape(), TopAbs_ShapeEnum.TopAbs_FACE)
        )
    return faces


def faces_and_wires(edges, tolerance):
    """What 'edges' draw, as '(faces, wires)': the faces they bound, and the lines that bound none (see the module).

    Raises NotFlat when the lines close an outline but lie in no one plane.
    """
    edges = list(edges)
    if not edges:
        return [], []
    split = _split(edges, tolerance)
    groups = _groups(split)
    closing = [edge for group, closes in groups if closes for edge in group]
    if not closing:
        # Nothing closes, so nothing is enclosed, in whatever plane the lines are.
        return [], joined(edges_of([split]), tolerance)
    # The plane of what closes: a line that bounds nothing bounds nothing
    # wherever it is, and one beside a flat outline but out of its plane does
    # not stop the outline being a face.
    pln = _plane(compound(closing), tolerance)
    if pln is None:
        raise NotFlat("its lines close an outline, but do not lie in one plane")
    areas = []
    loose = []
    for group, closes in groups:
        if not closes:
            loose.extend(group)
            continue
        faces, bounding, splitter = _enclosed(group, pln, tolerance)
        if not faces:
            loose.extend(group)
            continue
        areas.extend(faces)
        for edge in group:
            # The splitter hands back the group's edges as they were -- it cuts
            # the face around them, not them -- unless it had to cut one again.
            images = list(splitter.Modified(edge)) or [edge]
            if not any(bounding.Contains(image) for image in images):
                loose.append(edge)
    return _nested(areas, tolerance), joined(loose, tolerance)
