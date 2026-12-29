#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How an SVG is read as a sketch: what ocpsvg gets wrong, and what PartCAD makes of what it reads.

Two things, each fixing a way an SVG used to come back as something other than
what it draws.

**Where an element is** ('wires_from_svg_element', put in ocpsvg's place for
as long as a drawing is read, by 'reading()', which holds svgelements' lengths
exact meanwhile too). svgelements, which ocpsvg parses with, applies an element's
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
itself; once the release 'sandbox_versions.OCPSVG' pins has it, 'reading' has
that much less to do.

**What the elements make** ('sketch'). Each element is one or more wires, and a
drawing is seldom one wire: PartCAD draws a rectangle as four '<line>' elements
and a plate with a hole as five, and an editor draws an outline and the holes
in it as paths of their own. The wires used to be poured into one and made into
one face, which kept a single outline and lost everything else. What the
unfilled elements draw is now read by the rule the DXF reader follows too
('outlines'): lines that touch or cross are one group whichever elements drew
them, each group encloses what its outer boundary does, a group inside another
is a hole in it, and the lines that bound no face stay wires beside the faces,
and are said to. A filled element is a face already, as ocpsvg makes it.

Imports OCP, svgelements and ocpsvg, which the sandbox has, and the wrappers'
own 'outlines'; nothing else of PartCAD's.
"""

import contextlib
import math
import threading

# How far apart two ends of lines may be and still meet, in the drawing's
# units -- millimetres, for a drawing PartCAD made. svgelements reads lengths
# through a unit conversion that can leave an end a few nanometres from where
# it was written, and the end it meets went through the same conversion; a
# micron is far above that and far below anything a drawing means.
JOIN_TOLERANCE = 1e-3


def _wire(shape):
    from OCP.TopoDS import TopoDS

    return TopoDS.Wire_s(shape)  # pyright: ignore[reportAttributeAccessIssue]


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
        rx, ry = float(element.rx), float(element.ry)  # pyright: ignore[reportArgumentType]
        center = svg.gp_Pnt(float(element.cx), float(element.cy), 0)  # pyright: ignore[reportArgumentType]
        curve = svg.circle_curve(rx, center=center) if rx == ry else svg.ellipse_curve(rx, ry, center=center)
        yield _transformed(element.transform, svg.wire_from_continuous_edges((svg.edge_from_curve(curve),)))
    else:
        # 'svg_element_to_path' copies the element's transform onto the path
        # and reifies it there, which applies it: the wires are where the
        # element draws them, and nothing is left to apply.
        path = svg.svg_element_to_path(element)
        if path:
            yield from svg.wires_from_svg_path(path)


# An inch, in millimetres: exactly, by definition.
MM_PER_INCH = 25.4


# What a physical length is in millimetres: exactly, by definition. svgelements
# converts between them through 0.0393701 inches to the millimetre and 0.393701
# to the centimetre - 1/25.4 and 1/2.54 rounded to seven places - wherever it
# meets two of them: a length's value, its inches, the sum and the quotient of
# two lengths, and a length said again in mm or cm.
_PHYSICAL = {"mm": 1.0, "cm": 10.0, "in": MM_PER_INCH}
# Lengths in these units and no others, by how many millimetres each one is.
_METRIC = {"mm": 1.0, "cm": 10.0}


def _in_inches(length):
    """'svgelements.Length.in_inches', with the millimetre and the centimetre exact."""
    if length.amount is None:
        return None
    if length.units == "in":
        return length.amount
    if length.units in _METRIC:
        return length.amount * _METRIC[length.units] / MM_PER_INCH
    return None


def _exact_value(original):
    """'svgelements.Length.value', with a length in millimetres or centimetres converted exactly.

    ocpsvg reads a drawing at 25.4 units to the inch so that a unit is a
    millimetre; through 0.0393701 every drawing whose size is said in 'mm' came
    out 1.00000054 times its size - 120 mm wide read as 120.0000648 - and a
    sketch written back over its source and read again grew by that every time.
    Every other unit is converted as svgelements converts it.
    """

    def value(length, ppi=None, *args, **kwargs):
        if length.amount is not None and ppi is not None and length.units in _METRIC:
            return length.amount * _METRIC[length.units] * ppi / MM_PER_INCH
        return original(length, ppi, *args, **kwargs)

    return value


def _both_physical(one, other):
    return (
        one.units != other.units
        and one.units in _PHYSICAL
        and other.units in _PHYSICAL
        and one.amount is not None
        and other.amount is not None
    )


def _exact_iadd(original, length_type):
    """'Length.__iadd__' - which '+', '-' and '-=' go through - with two physical units added exactly."""

    def iadd(self, other):
        theirs = other if isinstance(other, length_type) else length_type(other)
        if _both_physical(self, theirs):
            self.amount += theirs.amount * _PHYSICAL[theirs.units] / _PHYSICAL[self.units]
            return self
        return original(self, other)

    return iadd


def _exact_truediv(original, length_type):
    """'Length.__truediv__' (and '//'), with the quotient of two physical lengths exact."""

    def truediv(self, other):
        theirs = length_type(other) if isinstance(other, str) else other
        if isinstance(theirs, length_type) and self.amount != 0.0 and _both_physical(self, theirs):
            return self.amount * _PHYSICAL[self.units] / (theirs.amount * _PHYSICAL[theirs.units])
        return original(self, other)

    return truediv


def _exact_to(units, length_type, default_ppi):
    """'Length.to_mm' or 'Length.to_cm': the value in pixels said again in 'units', exactly."""

    def to(self, ppi=default_ppi, relative_length=None, font_size=None, font_height=None, viewbox=None):
        value = self.value(
            ppi=ppi, relative_length=relative_length, font_size=font_size, font_height=font_height, viewbox=viewbox
        )
        return length_type("%s%s" % (length_type.str(value * MM_PER_INCH / _METRIC[units] / ppi), units))

    return to


# One read at a time holds the lengths exact: what is replaced is a class's, and
# so every thread's while it lasts.
_READING = threading.RLock()


@contextlib.contextmanager
def reading():
    """Read SVGs within this as PartCAD does: every element where it is drawn, and every length exact.

    'wires_from_svg_element' in place of ocpsvg's own - ocpsvg looks it up in its
    module each time it reads an element, and build123d's 'import_svg' reads
    through ocpsvg - and every one of svgelements' conversions between
    millimetres, centimetres and inches exact. Put back as they were when it
    ends: the sandbox this runs in may be the daemon's own process (the 'none'
    sandbox), and what reads an SVG there afterwards - or ran before - is not to
    depend on whether a sketch was read meanwhile. While it lasts it holds for
    every thread of the process, and one read holds it at a time.
    """
    import svgelements
    from ocpsvg import svg

    length = svgelements.Length
    replaced = {
        "in_inches": _in_inches,
        "value": _exact_value(length.value),
        "__iadd__": _exact_iadd(length.__iadd__, length),
        "__truediv__": _exact_truediv(length.__truediv__, length),
        "to_mm": _exact_to("mm", length, svgelements.DEFAULT_PPI),
        "to_cm": _exact_to("cm", length, svgelements.DEFAULT_PPI),
    }
    replaced["__floordiv__"] = replaced["__div__"] = replaced["__truediv__"]
    with _READING:
        saved = {name: length.__dict__[name] for name in replaced if name in length.__dict__}
        reader = svg.wires_from_svg_element
        try:
            for name, function in replaced.items():
                setattr(length, name, function)
            svg.wires_from_svg_element = wires_from_svg_element
            yield
        finally:
            svg.wires_from_svg_element = reader
            for name in replaced:
                if name in saved:
                    setattr(length, name, saved[name])
                else:
                    delattr(length, name)


# What a drawing PartCAD wrote says of itself, in a '<metadata>' element
# ('render_svg.METADATA_NAMESPACE', whose twin this is: a wrapper cannot import
# the renderer), and the attribute that says where its (0, 0) is.
METADATA_NAMESPACE = "https://partcad.org/xmlns/drawing/1"
ORIGIN_ATTRIBUTE = "origin"


def stated_origin(path):
    """Where the drawing at 'path' says its (0, 0) is - 'drawing', for one PartCAD wrote - or None for one that says nothing.

    A drawing exported by PartCAD is the object at its own coordinates, with a
    page laid around what is drawn: its page's corner is wherever the half of a
    line's width beyond the drawing put it, and means nothing.
    """
    import xml.etree.ElementTree as ElementTree

    try:
        for _event, element in ElementTree.iterparse(path, events=("start",)):
            if element.tag == "{%s}object" % METADATA_NAMESPACE:
                return element.get(ORIGIN_ATTRIBUTE)
    except (OSError, ElementTree.ParseError):
        return None
    return None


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
    # The faces are merged, and the edges left as they were drawn: an edge
    # merged with the next one along is an edge no line weight is recorded for.
    unify = ShapeUpgrade_UnifySameDomain(fuse.Shape(), False, True, False)
    unify.Build()
    return unify.Shape()


def sketch(wires, faces):
    """What an SVG draws as a sketch, as '(shape, warning)'.

    'wires' are what its unfilled elements draw, and 'faces' what its filled
    ones are (ocpsvg makes a face of each, with its holes). The wires are read
    by 'outlines': the faces their lines bound, each with its holes, and the
    lines that bound none, which stay wires beside the faces -- and are said
    to, because the other way to arrive there is an outline with a gap in it.
    Filled faces are one region with whatever they overlap, as they always
    were.

    Lines that close an outline but are not flat are the one case where the
    whole drawing comes back as the wires it draws, as the DXF reader does too.
    """
    import outlines

    faces = list(faces)
    try:
        bounded, loose = outlines.faces_and_wires(outlines.edges_of(wires), JOIN_TOLERANCE)
    except outlines.NotFlat as e:
        return outlines.compound(faces + list(wires)), (
            "no face could be built from the outlines of the SVG file (%s); imported the wires it draws instead" % e
        )

    every_face = bounded + faces
    if not every_face and not loose:
        raise ValueError("the SVG file draws nothing")
    region = None
    if len(every_face) == 1:
        region = every_face[0]
    elif faces:
        # A filled element can overlap anything; what the lines bound cannot
        # overlap itself, and is handed over as it is.
        region = _fused(every_face)
    elif every_face:
        region = outlines.compound(every_face)
    if not loose:
        return region, None
    shapes = ([region] if region is not None else []) + loose
    return outlines.compound(shapes), "%d wire(s) of the SVG file bound no face, and were imported as wires%s" % (
        len(loose),
        " beside the %d face(s) the rest bound" % len(every_face) if every_face else "",
    )
