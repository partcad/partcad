#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How an SVG is read as a sketch: what ocpsvg gets wrong, and what PartCAD makes of what it reads.

Two things, each fixing a way an SVG used to come back as something other than
what it draws.

**Where an element is** ('wires_from_svg_element', installed into ocpsvg by
'install()'). svgelements, which ocpsvg parses with, applies an element's
transform to its coordinates as it reads it ("reifies" it) where it can, and
leaves the transform on the element where it cannot: a '<rect>', '<circle>' or
'<ellipse>' under a flip, a turn or a skew. ocpsvg 0.6.0 then applies that
transform twice to a '<rect>' -- once by turning it into a path and reifying
that, and once more by hand -- so a rectangle under the 'scale(1,-1)' every
drawing PartCAD writes is wrapped in lands somewhere else. Its circles and
ellipses take a branch of their own that applies it once, but writes the
vertical shift of a skewed one into the horizontal one's place, and treats a
transform as a skew unless two angles compare exactly equal. ocpsvg 0.7.0 and
its main branch have the same code. The replacement here applies the transform
once: a path reifies itself, and a circle or an ellipse is placed by a
similarity exactly -- staying a circle, or an ellipse -- and by any other affine
map as the curve that map makes of it. The same fix is offered to ocpsvg
itself; once the release 'sandbox_versions.OCPSVG' pins has it, 'install' has
nothing left to do and can go.

**What the elements make** ('sketch'). Each element is one or more wires, and a
drawing is seldom one wire: PartCAD draws a rectangle as four '<line>' elements
and a plate with a hole as five, and an editor draws an outline and the holes
in it as paths of their own. The wires used to be poured into one and made into
one face, which kept a single outline and lost everything else. They are now
joined end to end, across elements, into outlines -- as the lines of a DXF are
('dxf_drawing.sketch') -- and each closed outline becomes a face, with the
outlines inside it as its holes; what does not close is kept as the wire it is,
beside the faces, and said so. A filled element is a face already, as ocpsvg
makes it.

Imports OCP, svgelements and ocpsvg, which the sandbox has, and nothing of
PartCAD's.
"""

import math

# How far apart two ends of lines may be and still be joined, in the drawing's
# units -- millimetres, for a drawing PartCAD made. svgelements reads lengths
# through a unit conversion that can leave an end a few nanometres from where
# it was written, and the end it meets went through the same conversion; a
# micron is far above that and far below anything a drawing means.
JOIN_TOLERANCE = 1e-3


def _wire(shape):
    from OCP.TopoDS import TopoDS

    return TopoDS.Wire_s(shape)


def _transformed(matrix, wire):
    """'wire' under the SVG transform 'matrix' ('a b c d e f'), applied once.

    A similarity -- a turn, a flip, a uniform scale, a move -- by 'gp_Trsf',
    which keeps a circle a circle; any other affine map by 'gp_GTrsf', which
    makes the curve the map makes of it. The 3D matrix of a similarity scales
    'z' as it scales 'x' and 'y', which is what makes it one in three
    dimensions as well: the wire lies at z = 0, where that scales nothing.
    """
    from OCP.BRepBuilderAPI import BRepBuilderAPI_GTransform, BRepBuilderAPI_Transform
    from OCP.gp import gp_GTrsf, gp_Trsf

    if matrix.is_identity():
        return wire
    a, b, c, d, e, f = (float(value) for value in (matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f))
    scale = math.hypot(a, b)
    similar = scale > 0 and math.isclose(a * c + b * d, 0.0, abs_tol=1e-12 * scale * scale)
    similar = similar and math.isclose(math.hypot(c, d), scale, rel_tol=1e-12)
    if similar:
        trsf = gp_Trsf()
        trsf.SetValues(a, c, 0.0, e, b, d, 0.0, f, 0.0, 0.0, scale, 0.0)
        return _wire(BRepBuilderAPI_Transform(wire, trsf, True).Shape())
    gtrsf = gp_GTrsf()
    gtrsf.SetValue(1, 1, a)
    gtrsf.SetValue(2, 1, b)
    gtrsf.SetValue(1, 2, c)
    gtrsf.SetValue(2, 2, d)
    gtrsf.SetValue(1, 4, e)
    gtrsf.SetValue(2, 4, f)
    return _wire(BRepBuilderAPI_GTransform(wire, gtrsf, True).Shape())


def wires_from_svg_element(element):
    """The wires of one SVG element, where the element draws them: ocpsvg's, with its transform applied once.

    A drop-in for 'ocpsvg.svg.wires_from_svg_element' (see the module's
    docstring for what that one does twice).
    """
    import svgelements
    from ocpsvg import svg

    if isinstance(element, (svgelements.Circle, svgelements.Ellipse)):
        # What svgelements could not reify is still in 'element.transform', and
        # the centre and the radii are as the element wrote them.
        rx, ry = float(element.rx), float(element.ry)
        center = svg.gp_Pnt(float(element.cx), float(element.cy), 0)
        curve = svg.circle_curve(rx, center=center) if rx == ry else svg.ellipse_curve(rx, ry, center=center)
        yield _transformed(element.transform, svg.wire_from_continuous_edges((svg.edge_from_curve(curve),)))
    else:
        # 'svg_element_to_path' copies the element's transform onto the path
        # and reifies it there, which applies it: the wires are where the
        # element draws them, and nothing is left to apply.
        path = svg.svg_element_to_path(element)
        if path:
            yield from svg.wires_from_svg_path(path)


def install():
    """Read every SVG from here on with 'wires_from_svg_element' rather than ocpsvg's own.

    ocpsvg looks the function up in its module each time it reads an element,
    so replacing it there is all it takes; build123d's 'import_svg' reads
    through ocpsvg. For this process alone, which is a sandbox reading one
    file.
    """
    from ocpsvg import svg

    svg.wires_from_svg_element = wires_from_svg_element


def _edges(wires):
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    for wire in wires:
        explorer = TopExp_Explorer(wire, TopAbs_ShapeEnum.TopAbs_EDGE)
        while explorer.More():
            yield TopoDS.Edge_s(explorer.Current())
            explorer.Next()


def joined(wires, tolerance=JOIN_TOLERANCE):
    """'wires' joined end to end into as few wires as they make, whichever elements drew them.

    What CadQuery's DXF importer does with the lines of a layer, and what
    makes the four lines PartCAD draws a rectangle as one closed outline.
    """
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    from OCP.TopTools import TopTools_HSequenceOfShape

    edges = TopTools_HSequenceOfShape()
    for edge in _edges(wires):
        edges.Append(edge)
    if edges.Length() == 0:
        return []
    out = TopTools_HSequenceOfShape()
    ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(edges, tolerance, False, out)
    return [_wire(out.Value(index)) for index in range(1, out.Length() + 1)]


def _compound(shapes):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    compound = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(compound)
    for shape in shapes:
        builder.Add(compound, shape)
    return compound


def _fused(faces):
    """Several faces as the one region they cover together, which is what a drawing of them shows.

    Faces that do not touch stay the faces they are, side by side; the edges a
    fuse leaves where two faces met are merged away again.
    """
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.TopTools import TopTools_ListOfShape

    # A fuse is of its arguments with its tools, and does nothing without both.
    arguments = TopTools_ListOfShape()
    arguments.Append(faces[0])
    tools = TopTools_ListOfShape()
    for face in faces[1:]:
        tools.Append(face)
    fuse = BRepAlgoAPI_Fuse()
    fuse.SetArguments(arguments)
    fuse.SetTools(tools)
    fuse.Build()
    if not fuse.IsDone():
        raise ValueError("the faces of the SVG file could not be joined into one region")
    unify = ShapeUpgrade_UnifySameDomain(fuse.Shape(), True, True, True)
    unify.Build()
    return unify.Shape()


def sketch(wires, faces):
    """What an SVG draws as a sketch, as '(shape, warning)'.

    'wires' are what its unfilled elements draw, and 'faces' what its filled
    ones are (ocpsvg makes a face of each, with its holes). The wires are joined
    end to end ('joined'): each closed outline becomes a face, with the
    outlines inside it as its holes, and what does not close stays a wire beside
    the faces -- which is said, because the other way to arrive there is an
    outline with a gap in it. The faces, of both kinds, are one region where
    they overlap, as they always were.

    A closed outline that still makes no face -- one that is not flat, or that
    crosses itself -- is the one case where the whole drawing comes back as the
    wires it draws, as the DXF reader does too.
    """
    from ocpsvg import svg
    from OCP.BRep import BRep_Tool

    outlines = joined(wires)
    closed = [wire for wire in outlines if BRep_Tool.IsClosed_s(wire)]
    open_wires = [wire for wire in outlines if not BRep_Tool.IsClosed_s(wire)]
    try:
        bounded = list(svg.faces_from_wire_soup(closed)) if closed else []
    except Exception as e:
        if not outlines and not faces:
            raise ValueError("the SVG file draws nothing")
        return _compound(list(faces) + outlines), (
            "no face could be built from the outlines of the SVG file (%s); imported the wires it draws instead" % e
        )

    every_face = bounded + list(faces)
    if not every_face and not open_wires:
        raise ValueError("the SVG file draws nothing")
    region = None
    if len(every_face) == 1:
        region = every_face[0]
    elif every_face:
        region = _fused(every_face)
    if not open_wires:
        return region, None
    shapes = ([region] if region is not None else []) + open_wires
    return _compound(shapes), "%d wire(s) of the SVG file do not close, and were imported as wires%s" % (
        len(open_wires),
        " beside the %d face(s) the rest bound" % len(every_face) if every_face else "",
    )
