#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A shape as the distinct pieces it is made of, and each of them meshed once however many times it is placed.

An assembly is mostly repeats: a wood is a few trees placed a hundred times, a
castle nine bricks placed seven hundred times. 'ocp_serialize.decode_shape'
gives every placement of one part the same 'TShape', and a triangulation lives on
the 'TShape' - so one triangulation is all a part placed a hundred times needs.
OCCT's mesher does not see that. 'BRepMesh_IncrementalMesh' over a compound of a
thousand placements of a sphere meshes the sphere a thousand times, each time
into the one face they share (15 s, where one sphere takes 0.07 s), and
'BRepBuilderAPI_Copy' of that compound makes a thousand spheres of it, which are
then meshed a thousand times for good.

So whatever meshes a shape asks this module what the shape is made of
('pieces'), and meshes each distinct piece once ('mesh'). A piece is meshed
where it has no location, and its triangulation is kept in its own frame. On
x86-64 that is the triangulation it gets placed, to the last few digits; on
arm64 a few quads of a curved face come out split along their other diagonal
when it is meshed placed instead.

Stdlib and OCP only, so that every sandbox that draws a shape can import it.
"""


def _unplaced(shape):
    """'shape' at no location and forward: what every placement of it has in common."""
    from OCP.TopAbs import TopAbs_FORWARD
    from OCP.TopLoc import TopLoc_Location

    return shape.Located(TopLoc_Location()).Oriented(TopAbs_FORWARD)


class Pieces:
    """'shape' as distinct pieces and where each one is: what 'pieces' answers.

    'shapes' are the distinct pieces, each at no location and forward. 'placed'
    is '[(index into shapes, location, orientation)]', one entry per placement,
    in the order a 'TopExp_Explorer' over the shape meets them - so the faces of
    the placements, in that order, are the faces of the shape in its order.

    'repeats' is whether any piece is placed more than once. Where none is, the
    one piece is the shape itself, and a caller can go on treating the shape as
    it always did.
    """

    def __init__(self, shapes, placed, repeats):
        self.shapes = shapes
        self.placed = placed
        self.repeats = repeats


def pieces(shape):
    """'shape' as the distinct pieces it is made of, each with every place it is in: a 'Pieces'.

    The shape is walked down its compounds. A compound none of whose children
    is placed twice - anywhere under it - is one piece, however large: a part's
    thousands of faces are one piece, meshed in one go. A compound that holds a
    repeat is opened, and each child is taken the same way. So a piece is the
    largest part of the shape that holds no repeat, and a part placed a hundred
    times is one piece with a hundred placements.

    Pieces are told apart by their 'TShape': two placements of one part are the
    same piece, and two parts built from the same file but decoded apart are
    not. That is what sharing means to OCCT too.
    """
    from OCP.TopAbs import TopAbs_COMPOUND
    from OCP.TopoDS import TopoDS_Iterator
    from OCP.TopTools import TopTools_IndexedMapOfShape

    seen = TopTools_IndexedMapOfShape()
    counts = []
    children = []

    # How many times each distinct node is met, its subtree walked the first
    # time only: a part's faces are counted once whatever places it, so what
    # repeats is what repeats within one placement of whatever holds it.
    def count(node):
        unplaced = _unplaced(node)
        index = seen.FindIndex(unplaced)
        if index:
            counts[index - 1] += 1
            return index
        index = seen.Add(unplaced)
        counts.append(1)
        children.append(())
        if node.ShapeType() == TopAbs_COMPOUND:
            found = []
            iterator = TopoDS_Iterator(unplaced)
            while iterator.More():
                found.append(count(iterator.Value()))
                iterator.Next()
            children[index - 1] = tuple(found)
        return index

    holds = {}

    def holds_repeat(index):
        if index not in holds:
            holds[index] = any(counts[child - 1] > 1 or holds_repeat(child) for child in children[index - 1])
        return holds[index]

    root = count(shape)
    if not holds_repeat(root):
        return Pieces([_unplaced(shape)], [(0, shape.Location(), shape.Orientation())], False)

    shapes, placed, slots = [], [], {}

    # The placements, in the order the faces are met: a 'TopoDS_Iterator'
    # composes each child's location and orientation with its parent's, as
    # 'TopExp_Explorer' does, so each placement is where the piece is in 'shape'.
    def place(node):
        index = seen.FindIndex(_unplaced(node))
        if node.ShapeType() == TopAbs_COMPOUND and holds_repeat(index):
            iterator = TopoDS_Iterator(node)
            while iterator.More():
                place(iterator.Value())
                iterator.Next()
            return
        if index not in slots:
            slots[index] = len(shapes)
            shapes.append(seen.FindKey(index))
        placed.append((slots[index], node.Location(), node.Orientation()))

    place(shape)
    return Pieces(shapes, placed, True)


def mesh(shape, tolerance, angular_tolerance, relative=False, parallel=True):
    """Triangulate 'shape' as 'BRepMesh_IncrementalMesh' does, each distinct piece of it once.

    The triangulation of a piece is kept on its faces, which every placement of
    it shares, so afterwards every face of 'shape' carries one - what anything
    reading the faces of 'shape' needs - and a part placed a hundred times was
    meshed once. The pieces go to the mesher together, so it works on them in
    parallel as it would have on the shape.
    """
    from OCP.BRepMesh import BRepMesh_IncrementalMesh

    found = pieces(shape)
    if not found.repeats:
        BRepMesh_IncrementalMesh(shape, tolerance, relative, angular_tolerance, parallel)
        return
    BRepMesh_IncrementalMesh(compound_of(found.shapes), tolerance, relative, angular_tolerance, parallel)


def compound_of(shapes):
    """A compound holding 'shapes', each as it is."""
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    builder = BRep_Builder()
    compound = TopoDS_Compound()
    builder.MakeCompound(compound)
    for shape in shapes:
        builder.Add(compound, shape)
    return compound
