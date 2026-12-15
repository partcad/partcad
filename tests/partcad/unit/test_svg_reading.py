#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""An SVG read as a sketch: every element where it is drawn, and the outlines joined into faces with holes.

'wrappers/svg_reading.py' replaces ocpsvg's 'wires_from_svg_element', which
applies the transform of a '<rect>' that svgelements could not fold into its
coordinates twice (and misplaces a skewed circle), and builds the sketch out of
what the elements draw as the DXF reader does ('wrappers/outlines.py'): lines
that touch or cross are one group whatever element drew them, each group is the
face its outer boundary encloses, a group inside another is a hole in it, and
the lines that bound no face are kept as wires.

These run the module in this process with the real kernel, ocpsvg and
build123d; the trip through the sandbox is 'test_convert_sketch.py''s.
"""

import io
import os
import sys

import pytest

import partcad as pc

WRAPPERS_DIR = os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "wrappers")
sys.path.append(WRAPPERS_DIR)
import svg_reading  # noqa: E402

build123d = pytest.importorskip("build123d")
ocpsvg_svg = pytest.importorskip("ocpsvg.svg")


@pytest.fixture
def read():
    """Read an SVG as the wrapper does: through build123d, within 'svg_reading.reading', the file's own coordinates kept."""

    def read(svg):
        with svg_reading.reading():
            return build123d.import_svg(io.StringIO(svg), flip_y=False, align=None)

    return read


def _svg(body, view_box="-50 -50 100 100"):
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="%s">%s</svg>' % (view_box, body)


def _bounds(shape):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    x0, y0, _z0, x1, y1, _z1 = box.Get()
    return (x0, y0, x1, y1)


def _count(shape, kind):
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer

    explorer = TopExp_Explorer(shape, getattr(TopAbs_ShapeEnum, "TopAbs_" + kind))
    found = 0
    while explorer.More():
        found += 1
        explorer.Next()
    return found


def _area(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    properties = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, properties)
    return properties.Mass()


@pytest.mark.parametrize(
    "element, bounds",
    [
        # The 'scale(1,-1)' every drawing PartCAD writes is wrapped in: ocpsvg
        # applied it to a '<rect>' twice, and the rectangle landed elsewhere.
        ('<g transform="scale(1,-1)"><rect x="10" y="10" width="20" height="5"/></g>', (10, -15, 30, -10)),
        ('<rect transform="rotate(90)" x="10" y="0" width="20" height="5"/>', (-5, 10, 0, 30)),
        ('<rect transform="skewX(45)" x="0" y="0" width="10" height="10"/>', (0, 0, 20, 10)),
        # A circle and an ellipse under a turn and a flip, which ocpsvg took
        # for skews (it compares two angles for exact equality) and moved.
        ('<circle transform="rotate(180)" cx="10" cy="5" r="2"/>', (-12, -7, -8, -3)),
        ('<ellipse transform="scale(2,-1)" cx="10" cy="5" rx="3" ry="1"/>', (14, -6, 26, -4)),
        # A skewed circle, whose shift ocpsvg wrote into the horizontal place
        # twice and lost the vertical one: an ellipse at (3, 7).
        (
            '<circle transform="translate(3,7) skewX(30)" cx="0" cy="0" r="2"/>',
            (3 - 2 * (4 / 3) ** 0.5, 5, 3 + 2 * (4 / 3) ** 0.5, 9),
        ),
        # What svgelements folds into its coordinates by itself was right
        # before, and still is.
        ('<path transform="scale(1,-1)" d="M 10 10 H 30 V 15 H 10 Z"/>', (10, -15, 30, -10)),
        ('<circle transform="translate(5,6) scale(2)" cx="1" cy="1" r="1"/>', (5, 6, 9, 10)),
    ],
)
def test_an_element_is_where_it_is_drawn(read, element, bounds):
    (shape,) = read(_svg('<g fill="none" stroke="black">%s</g>' % element))
    assert _bounds(shape.wrapped) == pytest.approx(bounds, abs=1e-6)


def test_a_circle_under_a_turn_and_a_flip_is_still_a_circle(read):
    (shape,) = read(_svg('<circle transform="rotate(30) scale(1,-1)" cx="10" cy="0" r="2" fill="none"/>'))
    (edge,) = shape.edges()
    assert edge.geom_type.name == "CIRCLE"
    assert edge.radius == pytest.approx(2)


def test_reading_replaces_what_ocpsvg_reads_elements_with_while_it_lasts_and_no_longer():
    """Q10 (b): the patch was for the life of the process - the daemon's own, under the 'none' sandbox."""
    import svgelements

    before = (ocpsvg_svg.wires_from_svg_element, dict(svgelements.Length.__dict__))
    with svg_reading.reading():
        assert ocpsvg_svg.wires_from_svg_element is svg_reading.wires_from_svg_element
        assert svgelements.Length.in_inches is not before[1]["in_inches"]
    assert ocpsvg_svg.wires_from_svg_element is before[0]
    assert dict(svgelements.Length.__dict__) == before[1]
    # Read as svgelements reads it outside: what ran before does not change it.
    assert svgelements.Length("10mm").in_inches() == 10 * 0.0393701


@pytest.mark.parametrize(
    "length, inches",
    [("10mm", 10 / 25.4), ("2.54cm", 1.0), ("3in", 3.0), ("12px", None)],
)
def test_o3_a_length_s_inches_are_exact_while_a_drawing_is_read(length, inches):
    import svgelements

    with svg_reading.reading():
        assert svgelements.Length(length).in_inches() == inches


def test_every_conversion_between_millimetres_centimetres_and_inches_is_exact_while_a_drawing_is_read():
    """'value' and 'in_inches' were made exact; addition, division and 'to_mm' went on through 0.0393701."""
    from svgelements import Length

    with svg_reading.reading():
        assert Length("120mm").value(ppi=25.4) == 120.0
        assert Length("12cm").value(ppi=25.4) == 120.0
        assert (Length("1in") + Length("25.4mm")).amount == 2.0
        assert (Length("25.4mm") + Length("1in")).amount == 50.8
        assert (Length("1in") - Length("12.7mm")).amount == 0.5
        assert (Length("1cm") + Length("1in")).amount == pytest.approx(3.54, abs=1e-15)
        assert Length("254mm") / Length("1in") == 10.0
        assert Length("1in") / Length("2.54cm") == 1.0
        assert Length("96px").to_mm(ppi=96) == Length("25.4mm")
        assert Length("96px").to_cm(ppi=96) == Length("2.54cm")
        # Every other unit as svgelements has it.
        assert Length("12pt").value(ppi=96) == 16.0


def test_a_millimetre_drawing_with_no_viewbox_is_where_it_is_drawn():
    """Q10 (b): it moved 2.2e-5 in Y against the reading before: the page's height was read 1.00000054 times its size.

    With no viewBox a page is flipped about its height, which svgelements read
    through 0.0393701 - 40.0000216 for 40 mm - so every point was that much
    off. Now the height, and so every point, is exact.
    """
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm">'
        '<path d="M 10 5 L 50 5 L 50 25 L 10 25 Z" fill="none" stroke="black"/></svg>'
    )
    # Read from its page, as a drawing an editor made is: flipped about the page's height.
    (before,) = build123d.import_svg(io.StringIO(svg), flip_y=True, align=build123d.Align.MIN)
    with svg_reading.reading():
        (shape,) = build123d.import_svg(io.StringIO(svg), flip_y=True, align=build123d.Align.MIN)

    assert _bounds(shape.wrapped) == pytest.approx((10, 15, 50, 35), abs=1e-12)
    # What svgelements alone makes of it, which is what was read before: 40 mm through 0.0393701.
    assert _bounds(before.wrapped)[1] == pytest.approx(15 + 40 * (25.4 * 0.0393701 - 1), abs=1e-9)


# A plate as PartCAD draws one: its outline as four lines, a hole and a pocket
# drawn inside it, and a bend line that is not an outline of anything.
PLATE = _svg(
    '<g transform="scale(1,-1)"><g fill="none" stroke="black">'
    '<line x1="0" y1="0" x2="40" y2="0"/><line x1="40" y1="0" x2="40" y2="30"/>'
    '<line x1="40" y1="30" x2="0" y2="30"/><line x1="0" y1="30" x2="0" y2="0"/>'
    '<circle cx="20" cy="15" r="5"/><rect x="30" y="20" width="5" height="5"/>'
    '<line x1="5" y1="5" x2="15" y2="5"/>'
    "</g></g>",
    view_box="-1 -31 42 32",
)


def _wires(shapes):
    return [shape.wrapped for shape in shapes if isinstance(shape, build123d.Wire)]


def test_the_lines_of_a_drawing_are_joined_into_a_face_with_its_holes_and_the_rest_kept(read):
    """Every outline used to be poured into one wire and made one face: of this, a face of nothing in particular."""
    shape, warning = svg_reading.sketch(_wires(read(PLATE)), [])

    assert _count(shape, "FACE") == 1
    assert _area(shape) == pytest.approx(40 * 30 - 3.141592653589793 * 25 - 25, abs=1e-6)
    # The face's outline and its two holes, and the bend line beside them.
    assert _count(shape, "WIRE") == 4
    assert (
        warning
        == "1 wire(s) of the SVG file bound no face, and were imported as wires beside the 1 face(s) the rest bound"
    )


def test_a_line_drawn_across_an_outline_does_not_split_the_face(read):
    """A flat pattern: its outline drawn as two pieces that meet a bend line drawn across it.

    The outline used to be joined end to end in the order it was drawn, and
    the first piece took the bend line for its continuation: no outline closed
    and nothing was a face. Now the lines that touch are one group, the group
    encloses the plate, and the bend line inside it bounds none of it.
    """
    shapes = read(
        _svg(
            '<g fill="none" stroke="black">'
            '<path d="M 20 0 H 0 V 30 H 20"/><path d="M 20 0 H 40 V 30 H 20"/>'
            '<line x1="20" y1="0" x2="20" y2="30"/><circle cx="10" cy="15" r="3"/>'
            "</g>",
            view_box="-1 -1 42 32",
        )
    )

    shape, warning = svg_reading.sketch(_wires(shapes), [])

    assert _count(shape, "FACE") == 1
    assert _area(shape) == pytest.approx(40 * 30 - 3.141592653589793 * 9, abs=1e-6)
    assert (
        warning
        == "1 wire(s) of the SVG file bound no face, and were imported as wires beside the 1 face(s) the rest bound"
    )


def test_an_island_in_a_hole_is_a_face_of_its_own(read):
    shapes = read(
        _svg(
            '<g fill="none" stroke="black"><rect width="100" height="100"/>'
            '<rect x="20" y="20" width="60" height="60"/><rect x="40" y="40" width="20" height="20"/></g>',
            view_box="-1 -1 102 102",
        )
    )

    shape, warning = svg_reading.sketch(_wires(shapes), [])

    assert _count(shape, "FACE") == 2
    assert _area(shape) == pytest.approx(100 * 100 - 60 * 60 + 20 * 20)
    assert warning is None


def test_outlines_side_by_side_are_faces_side_by_side(read):
    shapes = read(
        _svg('<g fill="none" stroke="black"><rect width="10" height="10"/><rect x="20" width="10" height="10"/></g>')
    )

    shape, warning = svg_reading.sketch(_wires(shapes), [])

    assert _count(shape, "FACE") == 2 and _area(shape) == pytest.approx(200)
    assert warning is None


def test_outlines_that_overlap_are_one_region_and_the_lines_inside_it_are_kept(read):
    """What two crossing outlines enclose is one face; the two lines drawn across it bound none of it."""
    shapes = read(
        _svg('<g fill="none" stroke="black"><rect width="10" height="10"/><rect x="5" width="10" height="10"/></g>')
    )

    shape, warning = svg_reading.sketch(_wires(shapes), [])

    assert _count(shape, "FACE") == 1 and _area(shape) == pytest.approx(150)
    assert (
        warning
        == "2 wire(s) of the SVG file bound no face, and were imported as wires beside the 1 face(s) the rest bound"
    )


def test_a_filled_element_is_the_face_it_fills(read):
    shapes = read(_svg('<path fill="black" fill-rule="evenodd" d="M0,0 H40 V30 H0 Z M10,10 H20 V20 H10 Z"/>'))
    faces = [shape.wrapped for shape in shapes if isinstance(shape, build123d.Face)]

    shape, warning = svg_reading.sketch([], faces)

    assert _area(shape) == pytest.approx(1100) and warning is None


def test_lines_that_close_nothing_are_wires_and_said_to_be(read):
    shapes = read(_svg('<g fill="none" stroke="black"><line x2="10"/><line x1="10" x2="10" y2="10"/></g>'))

    shape, warning = svg_reading.sketch(_wires(shapes), [])

    # Joined into one wire, where they meet.
    assert _count(shape, "FACE") == 0 and _count(shape, "WIRE") == 1 and _count(shape, "EDGE") == 2
    assert warning == "1 wire(s) of the SVG file bound no face, and were imported as wires"


def test_a_drawing_of_nothing_is_an_error():
    with pytest.raises(ValueError, match="draws nothing"):
        svg_reading.sketch([], [])


def test_the_faces_point_up(read):
    """A sketch extruded goes up from it: the face the old reader made of the examples' cylinder pointed down."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopAbs import TopAbs_Orientation, TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    shape, _warning = svg_reading.sketch(_wires(read(PLATE)), [])
    explorer = TopExp_Explorer(shape, TopAbs_ShapeEnum.TopAbs_FACE)
    face = TopoDS.Face_s(explorer.Current())
    normal = BRepAdaptor_Surface(face).Plane().Axis().Direction().Z()
    if face.Orientation() == TopAbs_Orientation.TopAbs_REVERSED:
        normal = -normal
    assert normal == pytest.approx(1)
