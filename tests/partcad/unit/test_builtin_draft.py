#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'//builtin/draft': the drawing PartCAD ships with (docs/design/export-and-render.md, 6.1 and specification 18).

Every number a sheet draws is checked against the model it is a drawing of:
the overall width, height and depth, and one diameter per size of hole, on a
box, a plate with two sizes of hole, an assembly of the two and a sketch - each
as the text the sheet strokes, as the SVG says it ('data-text') and as the
model measures it. Then what every render owes: the same bytes under
'reproducible', the credit line or not and nothing else moving for it, and
both ways of naming the package ('-t //builtin/draft:pdf', '-e //builtin/draft
-t pdf') - in a workspace that imports nothing, with no index to import from.

The layout runs in this process, where the CAD stack is (the tests that do are
marked 'cad'); the PDF and the PNG, which need svglib and reportlab, are drawn
in the sandbox, as a user's are.
"""

import asyncio
import math
import os
import re
import textwrap

import pytest

import partcad as pc
from partcad import output

DRAFT_DIR = output.BUILTIN_PATHS[output.BUILTIN_DRAFT_PACKAGE]
WRAPPERS_DIR = os.path.join(os.path.dirname(pc.__file__), "wrappers")


@pytest.fixture
def draft(monkeypatch):
    """The draft package's modules, imported as the sandbox imports them: by bare name, the wrappers beside them."""
    for directory in (WRAPPERS_DIR, DRAFT_DIR):
        monkeypatch.syspath_prepend(directory)
    import draft_layout
    import draft_sheet
    import render_draft

    # The sheet laid out last is kept for the next file of the same object: a
    # test lays its own out.
    render_draft._LAST.clear()
    yield draft_layout, draft_sheet, render_draft
    render_draft._LAST.clear()


# --------------------------------------------------------------------------- #
# The fixtures: what is drawn                                                 #
# --------------------------------------------------------------------------- #


def _box():
    import build123d as b3d

    return b3d.Box(60, 40, 20)


def _plate():
    """80 by 50 by 10, with two holes of 8 and one of 15: two sizes of hole, one of them twice."""
    import build123d as b3d

    plate = b3d.Box(80, 50, 10)
    plate -= b3d.Pos(-25, 0, 0) * b3d.Cylinder(4, 20)
    plate -= b3d.Pos(25, 10, 0) * b3d.Cylinder(4, 20)
    plate -= b3d.Pos(10, -12, 0) * b3d.Cylinder(7.5, 20)
    return plate


def _assembly():
    """The box with the plate on it, 5 mm above: an assembly is drawn as the compound of what it places."""
    import build123d as b3d

    return b3d.Compound(children=[_box(), b3d.Pos(0, 0, 20) * _plate()])


def _sketch(plane=None):
    """70 by 30, with two holes of 10 and one of 6, flat in XY - or on 'plane'."""
    import build123d as b3d

    with b3d.BuildSketch(plane or b3d.Plane.XY) as sketch:
        b3d.Rectangle(70, 30)
        with b3d.Locations((-20, 0), (20, 0)):
            b3d.Circle(5, mode=b3d.Mode.SUBTRACT)
        b3d.Circle(3, mode=b3d.Mode.SUBTRACT)
    return sketch.sketch


def _request(shape, kind="part", name="fixture", **extra):
    return {"wrapped": shape.wrapped, "shape_kind": kind, "shape_name": name, "credit": True, **extra}


def _measured(shape):
    """The model's own extents along X, Y and Z, its surfaces measured exactly."""
    import build123d as b3d
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape.wrapped, box, False, False)
    return b3d.BoundBox(box).size


def _hole_sizes(shape):
    """Every diameter of a whole circle of the model, as build123d finds its edges."""
    import build123d as b3d

    return {
        round(2 * edge.radius, 6)
        for edge in shape.edges()
        if edge.geom_type == b3d.GeomType.CIRCLE and abs(edge.length - 2 * math.pi * edge.radius) < 1e-6
    }


def _holes(shape):
    """How many holes - cylinders, shafts and bosses alike - each diameter is, as the model's faces have them."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder

    lines = {}
    for face in shape.faces():
        surface = BRepAdaptor_Surface(face.wrapped)
        if surface.GetType() != GeomAbs_Cylinder:
            continue
        cylinder = surface.Cylinder()
        location, axis = cylinder.Location(), cylinder.Axis().Direction()
        a = [axis.X(), axis.Y(), axis.Z()]
        if next(c for c in a if abs(c) > 1e-9) < 0:
            a = [-c for c in a]
        p = [location.X(), location.Y(), location.Z()]
        along = sum(p[i] * a[i] for i in range(3))
        foot = tuple(round(p[i] - along * a[i], 6) for i in range(3))
        lines.setdefault(round(2 * cylinder.Radius(), 6), set()).add(foot + tuple(round(c, 9) for c in a))
    return {size: len(found) for size, found in lines.items()}


def _diameters(draft_layout, shape):
    """What a sheet of 'shape' ought to say of its holes, largest first: '[(text, value), ...]'."""
    counts = _holes(shape)
    return [
        (
            ("%dx " % counts[size] if counts[size] > 1 else "") + "⌀" + draft_layout.number_text(size),
            pytest.approx(size),
        )
        for size in sorted(counts, reverse=True)
    ]


def _dimensions(sheet):
    """What the sheet dimensions, as '{kind: [(text drawn, value), ...]}', each text the one its strokes spell."""
    import stroke_text

    found = {}
    for index, group in enumerate(sheet.groups):
        texts = [item for _layer, item, owner in sheet.items if owner == index and item[0] == "text"]
        assert len(texts) == 1, group
        _kind, lines, _width, text = texts[0]
        assert text == group["text"]
        # The strokes are that text, and no other: the same number of polylines
        # of the same number of points as 'stroke_text' draws it with.
        assert [len(line) for line in lines] == [len(line) for line in stroke_text.polylines(text)]
        found.setdefault(group["kind"], []).append((text, group["value"]))
    return found


# --------------------------------------------------------------------------- #
# Every number drawn is the model's                                           #
# --------------------------------------------------------------------------- #


@pytest.mark.cad
@pytest.mark.parametrize("reproducible", [False, True], ids=["polygonal", "exact"])
def test_a_box_is_dimensioned_by_its_overall_sizes(draft, reproducible):
    draft_layout, _sheet, _render = draft
    box = _box()
    sheet, warnings, _info = draft_layout.layout(_request(box, reproducible=reproducible))
    assert not warnings
    width, depth, height = _measured(box)
    assert _dimensions(sheet) == {
        "width": [(draft_layout.number_text(width), pytest.approx(width))],
        "height": [(draft_layout.number_text(height), pytest.approx(height))],
        "depth": [(draft_layout.number_text(depth), pytest.approx(depth))],
    }
    assert (width, depth, height) == pytest.approx((60, 40, 20))
    assert [text for kind in ("width", "height", "depth") for text, _ in _dimensions(sheet)[kind]] == ["60", "20", "40"]


@pytest.mark.cad
@pytest.mark.parametrize("reproducible", [False, True], ids=["polygonal", "exact"])
def test_a_plate_has_one_diameter_per_size_of_hole(draft, reproducible):
    """Two holes of 8 and one of 15: '⌀15' and '2x ⌀8', once each, whichever way the views are projected."""
    draft_layout, _sheet, _render = draft
    plate = _plate()
    sheet, warnings, _info = draft_layout.layout(_request(plate, reproducible=reproducible))
    assert not warnings
    found = _dimensions(sheet)
    sizes = _hole_sizes(plate)
    assert sizes == {8.0, 15.0}
    # Largest first, and a size of more than one hole says how many.
    assert _holes(plate) == {8.0: 2, 15.0: 1}
    assert found["diameter"] == _diameters(draft_layout, plate) == [("⌀15", 15.0), ("2x ⌀8", 8.0)]
    width, depth, height = _measured(plate)
    assert [(kind, found[kind][0][0]) for kind in ("width", "height", "depth")] == [
        ("width", draft_layout.number_text(width)),
        ("height", draft_layout.number_text(height)),
        ("depth", draft_layout.number_text(depth)),
    ]
    # A centre mark on each hole where it is seen end on - three, in the top view.
    centre = [item for layer, item, _ in sheet.items if layer == "Centre"]
    assert len(centre) == 2 * 3


@pytest.mark.cad
def test_an_assembly_is_dimensioned_over_everything_it_places(draft):
    draft_layout, _sheet, _render = draft
    assembly = _assembly()
    sheet, warnings, _info = draft_layout.layout(_request(assembly, kind="assembly"))
    assert not warnings
    found = _dimensions(sheet)
    width, depth, height = _measured(assembly)
    assert (width, depth, height) == pytest.approx((80, 50, 35))
    assert {kind: sorted(text for text, _ in found[kind]) for kind in found} == {
        "width": ["80"],
        "height": ["35"],
        "depth": ["50"],
        "diameter": sorted(["2x ⌀8", "⌀15"]),
    }
    # An assembly's sheet is A2 unless it says otherwise.
    assert (sheet.width, sheet.height) == (594.0, 420.0)


@pytest.mark.cad
@pytest.mark.parametrize("plane", ["XY", "XZ", "YZ"])
def test_a_sketch_is_one_view_dimensioned_in_its_own_plane(draft, plane):
    """Flat in XY or standing in another plane, the same sketch is the same drawing: 70 by 30, '2x ⌀10' and '⌀6'."""
    import build123d as b3d

    draft_layout, _sheet, _render = draft
    sketch = _sketch(getattr(b3d.Plane, plane))
    sheet, warnings, _info = draft_layout.layout(_request(sketch, kind="sketch"))
    assert not warnings
    found = _dimensions(sheet)
    assert {kind: sorted(text for text, _ in found[kind]) for kind in found} == {
        "width": ["70"],
        "height": ["30"],
        "diameter": sorted(["⌀6", "2x ⌀10"]),
    }
    assert _hole_sizes(sketch) == {6.0, 10.0}
    # One view, and nothing hidden in it.
    assert not [item for layer, item, _ in sheet.items if layer == "Hidden"]


@pytest.mark.cad
@pytest.mark.parametrize("turned", [(30, 20, 0), (0, 0, 35), (45, 0, 60)])
def test_a_sketch_on_any_plane_is_drawn_at_its_true_size(draft, turned):
    """Looked at along its plane's normal: 70 by 30 on a plane turned any way, not its shadow on XY."""
    import build123d as b3d

    draft_layout, _sheet, _render = draft
    sketch = _sketch(b3d.Plane.XY.rotated(turned))
    sheet, warnings, _info = draft_layout.layout(_request(sketch, kind="sketch"))
    assert not warnings
    found = _dimensions(sheet)
    assert [text for text, _ in found["width"]] == ["70"]
    assert [text for text, _ in found["height"]] == ["30"]
    assert sorted(text for text, _ in found["diameter"]) == sorted(["2x ⌀10", "⌀6"])


@pytest.mark.cad
@pytest.mark.parametrize(
    "make, length",
    [
        (lambda b3d: b3d.Line((0, 0), (31.25, 0)), 31.25),
        (lambda b3d: b3d.Line((0, 0, 0), (10, 20, 5)), math.sqrt(525)),
        (
            lambda b3d: b3d.Compound(children=[b3d.Line((0, 0), (10, 10)), b3d.Line((10, 10), (25, 25))]),
            25 * math.sqrt(2),
        ),
    ],
    ids=["line", "line-in-space", "collinear"],
)
def test_a_sketch_that_is_a_line_is_one_view_of_its_length(draft, make, length):
    import build123d as b3d

    draft_layout, _sheet, _render = draft
    sheet, warnings, _info = draft_layout.layout(_request(make(b3d), kind="sketch"))
    assert not warnings
    assert _dimensions(sheet) == {"width": [(draft_layout.number_text(length), pytest.approx(length))]}


@pytest.mark.cad
def test_more_sizes_of_hole_than_it_dimensions_are_said(draft):
    import build123d as b3d

    draft_layout, _sheet, _render = draft
    plate = b3d.Box(200, 40, 5)
    for index in range(draft_layout.MAX_HOLE_DIMENSIONS + 2):
        plate -= b3d.Pos(-90 + 13 * index, 0, 0) * b3d.Cylinder(2 + 0.25 * index, 10)
    sheet, warnings, info = draft_layout.layout(_request(plate))
    found = _dimensions(sheet)["diameter"]
    assert len(found) == draft_layout.MAX_HOLE_DIMENSIONS
    # The twelve largest, largest first; the sheet itself says the rest, and so
    # does the warning, naming them.
    assert [value for _text, value in found] == sorted((4 + 0.5 * index for index in range(14)), reverse=True)[:12]
    assert info["left_out"] == [4.5, 4.0]
    assert warnings == ["2 more sizes of hole are not dimensioned, as the sheet says: ⌀4.5, ⌀4, past the 12 largest"]
    assert "2 more sizes of hole are not dimensioned" in _notes(sheet)


def _notes(sheet):
    """What the sheet says in words of its own, beside the title block's cells."""
    return [item[3] for layer, item, _ in sheet.items if layer == "Title block" and item[0] == "text"]


@pytest.mark.cad
def test_the_count_left_out_is_of_sizes_not_of_holes(draft):
    """Thirteen sizes of three holes each: one size is left out, not three holes."""
    import build123d as b3d

    draft_layout, _sheet, _render = draft
    plate = b3d.Box(300, 80, 5)
    for index in range(draft_layout.MAX_HOLE_DIMENSIONS + 1):
        for row in (-25, 0, 25):
            plate -= b3d.Pos(-140 + 22 * index, row, 0) * b3d.Cylinder(2 + 0.25 * index, 10)
    sheet, warnings, info = draft_layout.layout(_request(plate))
    found = _dimensions(sheet)["diameter"]
    assert len(found) == 12 and all(text.startswith("3x ") for text, _ in found)
    assert info["left_out"] == [4.0]
    assert "1 more size of hole is not dimensioned" in _notes(sheet)
    assert warnings == ["1 more size of hole is not dimensioned, as the sheet says: ⌀4, past the 12 largest"]


@pytest.mark.cad
def test_a_hole_no_view_sees_end_on_is_said_as_the_rest_are(draft):
    import build123d as b3d

    draft_layout, _sheet, _render = draft
    block = b3d.Box(60, 40, 30) - b3d.Rot(0, 35, 0) * b3d.Cylinder(4, 100) - b3d.Pos(20, 10, 0) * b3d.Cylinder(3, 40)
    sheet, warnings, info = draft_layout.layout(_request(block))
    assert [text for text, _ in _dimensions(sheet)["diameter"]] == ["⌀6"]
    assert info["left_out"] == [8.0]
    assert "1 more size of hole is not dimensioned" in _notes(sheet)
    assert warnings == ["1 more size of hole is not dimensioned, as the sheet says: ⌀8, which no view sees end on"]


@pytest.mark.cad
def test_a_size_is_the_end_of_a_cylinder_and_not_a_fillet_s_ring(draft):
    """A filleted R10 cylinder is '⌀20'; the ring where its fillet meets its top is no size."""
    import build123d as b3d

    draft_layout, _sheet, _render = draft
    cylinder = b3d.Cylinder(10, 30)
    cylinder = b3d.fillet(cylinder.edges().sort_by(b3d.Axis.Z)[-1], 2)
    sheet, _warnings, _info = draft_layout.layout(_request(cylinder))
    assert [text for text, _ in _dimensions(sheet)["diameter"]] == ["⌀20"]
    assert 16.0 in _hole_sizes(cylinder)


# --------------------------------------------------------------------------- #
# The layout                                                                  #
# --------------------------------------------------------------------------- #


def _views_of(sheet):
    """The bounding box of each run of visible lines on the sheet, top-down."""
    import draft_sheet

    return draft_sheet.bounds([item for layer, item, _ in sheet.items if layer == "Visible"])


@pytest.mark.cad
@pytest.mark.parametrize("asked", [{"angle": "first"}, {"projection": "first"}])
def test_first_angle_puts_the_top_view_under_the_front_one(draft, asked):
    """And 'projection: first' says so as the three drawing packages of the index spell it."""
    draft_layout, _sheet, _render = draft
    third, _, _ = draft_layout.layout(_request(_plate(), iso=False, dimensions=False))
    first, _, info = draft_layout.layout(_request(_plate(), iso=False, dimensions=False, **asked))
    assert info["angle"] == "first"

    def top_view_centre(sheet):
        # The top view is the one the holes are seen end on in: where their centre marks are.
        marks = [point[1] for layer, item, _ in sheet.items if layer == "Centre" for point in item[1]]
        return sum(marks) / len(marks)

    def front_view_centre(sheet):
        _x0, y0, _x1, y1 = _views_of(sheet)
        return (y0 + y1) / 2

    assert top_view_centre(third) > front_view_centre(third)
    assert top_view_centre(first) < front_view_centre(first)


@pytest.mark.cad
def test_the_scale_is_the_largest_iso_scale_the_views_fit_at(draft):
    draft_layout, _sheet, _render = draft
    _, _, small = draft_layout.layout(_request(_box()))
    _, warnings, large = draft_layout.layout(_request(_box(), scale="1:10"))
    assert small["scale"] in draft_layout.SCALES and small["scale"] > large["scale"] == 0.1
    assert not warnings
    import build123d as b3d

    # Nine metres on an upright A4: at 1:100 the front view (90 mm), the gap
    # and the isometric view beside it (some 78 mm) are wider than the 180 mm
    # inside the frame, dimensions and margin included; at 1:200 they fit.
    _, warnings, huge = draft_layout.layout(_request(b3d.Box(9000, 40, 20), page="a4"))
    assert huge["scale"] == 1 / 200 and not warnings
    # A scale they do not fit at is refused, naming the largest they do: it
    # used to be drawn off the paper with a warning.
    with pytest.raises(ValueError) as refused:
        draft_layout.layout(_request(b3d.Box(9000, 40, 20), page="a4", scale="1:100"))
    assert "at 1:100 the views need" in str(refused.value)
    assert str(refused.value).endswith("the largest scale they fit at is 1:200")
    _, _, fit = draft_layout.layout(_request(b3d.Box(20, 20, 20), page="a3"))
    with pytest.raises(ValueError) as refused:
        draft_layout.layout(_request(b3d.Box(20, 20, 20), page="a3", scale=100))
    assert str(refused.value).endswith("the largest scale they fit at is %s" % draft_layout.scale_text(fit["scale"]))


@pytest.mark.cad
@pytest.mark.parametrize(
    "asked, said",
    [
        ({"page": "b5"}, "'page' is 'b5'"),
        ({"orientation": "sideways"}, "'orientation' is 'sideways'"),
        ({"scale": "abc"}, "'scale' is 'abc'"),
        ({"scale": 0}, "'scale' is 0"),
        ({"angle": "second"}, "'angle' is 'second'"),
        ({"projection": "oblique"}, "'projection' is 'oblique'"),
    ],
)
def test_a_parameter_that_is_none_of_its_values_is_refused_by_name(draft, asked, said):
    draft_layout, _sheet, render_draft = draft
    result = render_draft.process(os.devnull + ".svg", _request(_box(), **asked))
    assert result["success"] is False and said in result["exception"]


@pytest.mark.cad
def test_the_title_block_says_what_it_is_given(draft):
    draft_layout, _sheet, _render = draft
    sheet, _, _ = draft_layout.layout(
        _request(_box(), name="bracket", number="PC-42", revision="B", material="AlMg3", drawn_by="A. Engineer")
    )
    texts = [item[3] for layer, item, _ in sheet.items if layer == "Title block" and item[0] == "text"]
    for value in ("bracket", "PC-42", "B", "AlMg3", "A. Engineer", "A3", "1/1", "Third angle"):
        assert value in texts
    titled, _, _ = draft_layout.layout(_request(_box(), name="bracket", title="Mounting bracket"))
    assert "Mounting bracket" in [item[3] for layer, item, _ in titled.items if item[0] == "text"]


# --------------------------------------------------------------------------- #
# What every render owes                                                      #
# --------------------------------------------------------------------------- #


def _write(render_draft, path, request):
    render_draft._LAST.clear()
    result = render_draft.process(str(path), dict(request))
    assert result["success"], result.get("exception")
    with open(path, "rb") as f:
        return f.read()


@pytest.mark.cad
@pytest.mark.parametrize("extension", ["svg", "dxf"])
@pytest.mark.parametrize("make, kind", [(_assembly, "assembly"), (_sketch, "sketch")], ids=["assembly", "sketch"])
def test_the_same_sheet_is_the_same_bytes_under_reproducible(draft, tmp_path, extension, make, kind):
    """Laid out twice from scratch, written twice: one file. (The PDF and the PNG: see the sandbox test below.)"""
    _layout, _sheet, render_draft = draft
    request = _request(make(), kind=kind, reproducible=True)
    one = _write(render_draft, tmp_path / ("one." + extension), request)
    other = _write(render_draft, tmp_path / ("other." + extension), _request(make(), kind=kind, reproducible=True))
    assert one == other


@pytest.mark.cad
def test_the_credit_line_is_in_the_margin_and_nothing_else_moves_for_it(draft, tmp_path):
    """Decision 24 and 5.3: on the sheet when asked for, in the margin under the frame, the paper the paper's size."""
    import credit

    draft_layout, _sheet, render_draft = draft
    with_line = _write(render_draft, tmp_path / "with.svg", _request(_plate())).decode()
    without = _write(render_draft, tmp_path / "without.svg", _request(_plate(), credit=False)).decode()
    assert '<g id="credit"' in with_line and 'id="credit"' not in without
    start = with_line.index('  <g id="credit"')
    end = with_line.index("  </g>\n", start) + len("  </g>\n")
    assert with_line[:start] + with_line[end:] == without
    # Under the frame, which is 10 mm in from the bottom edge, and in grey.
    ys = [float(y) for y in re.findall(r"[0-9.]+,([0-9.]+)", with_line[start:end])]
    assert min(ys) > 297.0 - draft_layout.MARGIN and max(ys) < 297.0
    assert credit.COLOR_HEX in with_line[start:end]


@pytest.mark.cad
def test_the_dxf_is_the_svg_s_drawing_on_layers_of_its_own(draft, tmp_path):
    import ezdxf

    draft_layout, _sheet, render_draft = draft
    _write(render_draft, tmp_path / "plate.dxf", _request(_plate(), reproducible=True))
    document = ezdxf.readfile(str(tmp_path / "plate.dxf"))
    layers = {entity.dxf.layer for entity in document.modelspace()}
    assert layers == {"Visible", "Hidden", "Centre", "Dimensions", "Frame", "Title block", "Credit"}
    visible = [entity.dxftype() for entity in document.modelspace() if entity.dxf.layer == "Visible"]
    # The holes seen end on are circles, and seen at an angle, ellipses: curves, not sampled points.
    assert visible.count("CIRCLE") == 3 and visible.count("ELLIPSE") >= 3
    assert document.header["$INSUNITS"] == 4
    # Read from the text: 'ezdxf.readfile' stamps its own clock on what it reads.
    lines = (tmp_path / "plate.dxf").read_text(encoding="utf-8").splitlines()
    assert float(lines[lines.index("$TDCREATE") + 2]) == 2451545.0
    # The layer table holds what is drawn and nothing else (M8).
    assert {layer.dxf.name for layer in document.layers} - {"0", "Defpoints"} == layers


@pytest.mark.cad
def test_a_sheet_drawn_without_the_credit_has_no_credit_layer(draft, tmp_path):
    """M8: an exported sheet DXF (no credit, as every export) kept an empty "Credit" layer in its table."""
    import ezdxf

    _draft_layout, _sheet, render_draft = draft
    _write(render_draft, tmp_path / "plate.dxf", _request(_plate(), credit=False))
    document = ezdxf.readfile(str(tmp_path / "plate.dxf"))
    assert "Credit" not in {layer.dxf.name for layer in document.layers}
    assert "Credit" not in {entity.dxf.layer for entity in document.modelspace()}
    assert {layer.dxf.name for layer in document.layers} >= {"Visible", "Frame", "Title block"}


# --------------------------------------------------------------------------- #
# Through PartCAD: no index, both spellings, the PDF and the PNG              #
# --------------------------------------------------------------------------- #


PACKAGE = """\
name: //nothing_imported
render:
  # The drawing under names of the package's own, one per extension it writes
  # (Z6 of the review of stage 7): each gets what the script needs for it.
  sheet_svg: {package: //builtin/draft, path: render_draft.py, extension: own.svg}
  sheet_pdf: {package: //builtin/draft, path: render_draft.py, extension: own.pdf}
  sheet_png: {package: //builtin/draft, path: render_draft.py, extension: own.png}
  sheet_dxf: {package: //builtin/draft, path: render_draft.py, extension: own.dxf}
parts:
  plate:
    type: build123d
    path: plate.py
sketches:
  outline:
    type: build123d
    path: outline.py
assemblies:
  pair:
    type: assy
    path: pair.assy
"""

PAIR = """\
links:
  - part: plate
  - part: plate
    location: [[0, 0, 30], [0, 0, 1], 0]
"""

PLATE = """\
from build123d import *
plate = Box(80, 50, 10)
plate -= Pos(-25, 0, 0) * Cylinder(4, 20)
plate -= Pos(25, 10, 0) * Cylinder(4, 20)
plate -= Pos(10, -12, 0) * Cylinder(7.5, 20)
show_object(plate)
"""

OUTLINE = """\
from build123d import *
with BuildSketch() as s:
    Rectangle(70, 30)
    with Locations((-20, 0), (20, 0)):
        Circle(5, mode=Mode.SUBTRACT)
    Circle(3, mode=Mode.SUBTRACT)
show_object(s.sketch)
"""


@pytest.fixture
def nothing_imported(tmp_path, monkeypatch):
    """A workspace that imports nothing, and an index nobody can reach: specification 18's "no index at all"."""
    for name, text in (("partcad.yaml", PACKAGE), ("plate.py", PLATE), ("outline.py", OUTLINE), ("pair.assy", PAIR)):
        (tmp_path / name).write_text(textwrap.dedent(text), encoding="utf-8")
    # Any attempt at the index is a failure of this test rather than a download.
    monkeypatch.setenv("PC_DEVEL_INDEX", "false")
    from partcad import project_factory_git

    def refused(*_args, **_kwargs):
        raise AssertionError("the index was asked for")

    monkeypatch.setattr(project_factory_git, "_clone", refused)
    return pc.Context(str(tmp_path))


@pytest.mark.slow
def test_with_no_index_the_design_tabs_and_the_drawing_are_written(nothing_imported, tmp_path):
    """Specification 18: the 2D tab's picture types and the Draft tab's drawing, in a workspace with nothing to import."""
    ctx = nothing_imported
    plate = ctx.get_part("//nothing_imported:plate")
    outline = ctx.get_sketch("//nothing_imported:outline")
    written = []
    for shape, kind in ((plate, "plate"), (outline, "outline")):
        for format_name, extension in (
            ("svg", "svg"),
            ("png", "png"),
            ("jpeg", "jpg"),
            ("//builtin/draft:svg", "svg"),
            ("//builtin/draft:pdf", "pdf"),
            ("//builtin/draft:png", "png"),
            ("//builtin/draft:dxf", "dxf"),
        ):
            path = tmp_path / "out" / ("%s-%s.%s" % (kind, format_name.replace("/", "").replace(":", "-"), extension))
            asyncio.run(shape.render_async(ctx, format_name, filepath=str(path)))
            assert path.exists() and path.stat().st_size > 0, path
            written.append(path)
    assert not any(name.startswith("//pub") for name in ctx.projects)
    with open(tmp_path / "out" / "plate-builtindraft-pdf.pdf", "rb") as f:
        assert f.read(5) == b"%PDF-"
    with open(tmp_path / "out" / "outline-builtindraft-png.png", "rb") as f:
        assert f.read(8) == b"\x89PNG\r\n\x1a\n"
    drawing = (tmp_path / "out" / "plate-builtindraft-svg.svg").read_text(encoding="utf-8")
    assert sorted(re.findall(r'data-text="([^"]+)"', drawing)) == sorted(["80", "10", "50", "2x ⌀8", "⌀15"])


@pytest.mark.slow
def test_a_type_of_one_s_own_name_writes_each_extension(nothing_imported, tmp_path):
    """Z6: 'x.png' and 'x.pdf' under names of one's own were a bare "No module named 'reportlab'"."""
    ctx = nothing_imported
    plate = ctx.get_part("//nothing_imported:plate")
    project = ctx.get_project("//nothing_imported")
    magic = {"svg": b"<?xml", "pdf": b"%PDF-", "png": b"\x89PNG", "dxf": b"  0\r\nSECTION"}
    for extension in ("svg", "pdf", "png", "dxf"):
        results = asyncio.run(plate.render_async(ctx, "sheet_" + extension, project=project, output_dir=str(tmp_path)))
        assert results["sheet_" + extension]["success"], results
        written = tmp_path / ("plate.own." + extension)
        data = written.read_bytes()
        assert data.startswith(magic[extension]) or (extension == "dxf" and b"SECTION" in data[:40]), extension


@pytest.mark.slow
def test_the_package_is_reached_by_either_spelling_and_gives_the_same_file(nothing_imported, tmp_path):
    """'-t //builtin/draft:pdf' and '-e //builtin/draft -t pdf' (decision 21): the same implementation, the same bytes."""
    ctx = nothing_imported
    plate = ctx.get_part("//nothing_imported:plate")
    named = tmp_path / "named.pdf"
    asyncio.run(plate.render_async(ctx, "//builtin/draft:pdf", filepath=str(named), reproducible=True))
    options = tmp_path / "options.pdf"
    asyncio.run(
        plate.render_async(ctx, "pdf", filepath=str(options), options_package="//builtin/draft", reproducible=True)
    )
    assert named.read_bytes() == options.read_bytes()
    assert named.read_bytes()[:5] == b"%PDF-"


@pytest.mark.slow
@pytest.mark.parametrize("extension", ["pdf", "png"])
def test_a_pdf_and_a_png_are_the_same_bytes_under_reproducible(nothing_imported, tmp_path, extension):
    """Drawn twice in the sandbox: the reportlab half of 'reproducible'.

    Each run carries a parameter of its own that nothing reads, so that the
    second is drawn rather than handed back by the cache, which keys on every
    parameter.
    """
    ctx = nothing_imported
    plate = ctx.get_part("//nothing_imported:plate")
    files = []
    for name in ("one", "other"):
        path = tmp_path / ("%s.%s" % (name, extension))
        asyncio.run(
            plate.render_async(ctx, "//builtin/draft:" + extension, filepath=str(path), reproducible=True, run=name)
        )
        files.append(path.read_bytes())
    assert files[0] == files[1]
    assert files[0][:5] == b"%PDF-" if extension == "pdf" else files[0][:8] == b"\x89PNG\r\n\x1a\n"


@pytest.mark.slow
def test_a_png_is_rasterized_at_the_dpi_asked_for(nothing_imported, tmp_path):
    """Z8 and Z14: the pixels are the paper's size at 'dpi', and the pHYs chunk says that 'dpi'.

    50 dots per inch: an A4 sheet across is 585 by 413 pixels, an A3 one 827
    by 585 - and 1969 dots a metre either way. At the 150 the package defaults
    to, it would be three times as many.
    """
    import struct

    ctx = nothing_imported
    plate = ctx.get_part("//nothing_imported:plate")
    path = tmp_path / "coarse.png"
    asyncio.run(plate.render_async(ctx, "//builtin/draft:png", filepath=str(path), dpi=50))
    data = path.read_bytes()
    assert data[12:16] == b"IHDR"
    assert struct.unpack(">II", data[16:24]) in {(585, 413), (827, 585)}
    at = data.index(b"pHYs")
    assert struct.unpack(">IIB", data[at + 4 : at + 13]) == (1969, 1969, 1)


def test_the_package_declares_the_four_drawings_with_their_nicknames():
    ctx = pc.Context(".")
    project = ctx.get_project(output.BUILTIN_DRAFT_PACKAGE)
    assert project is not None
    section = project.config_obj[output.RENDER]
    assert {name: section[name]["nickname"] for name in output.format_names(section)} == {
        "svg": "Drawing, SVG",
        "pdf": "Drawing, PDF",
        "png": "Drawing, PNG",
        "dxf": "Drawing, DXF",
    }
    assert all(section[name]["path"] == "render_draft.py" for name in section)
    assert all(section[name]["reads"] == ["reproducible", "credit"] for name in section)


def test_naming_nothing_draws_nothing_differently():
    """Not a layer under anything: '-t pdf' with no package named is still the instruction book, '-t svg' the projection."""
    ctx = pc.Context(".")
    assert output.builtin_project(ctx, output.RENDER, "svg").name == output.BUILTIN_PACKAGES[output.RENDER]
    assert output.BUILTIN_DRAFT_PACKAGE not in output.BUILTIN_PACKAGES.values()


@pytest.mark.slow
@pytest.mark.parametrize(
    "name, kind, figures",
    [
        ("plate", "part", ["80", "10", "50", "2x ⌀8", "⌀15"]),
        # Two plates one over the other, 30 apart: dimensioned over everything placed.
        ("pair", "assembly", ["80", "50", "40", "2x ⌀8", "⌀15"]),
        ("outline", "sketch", ["70", "30", "⌀6", "2x ⌀10"]),
    ],
)
def test_the_draft_tab_draws_a_part_an_assembly_and_a_sketch_with_nothing_imported(
    nothing_imported, name, kind, figures
):
    """What the Draft tab asks the daemon (section 10.2, item 2): the built-in drawing, as an SVG.

    As 'renderInlineRequest' in the extension sends it for the tab: the package
    '//builtin/draft', no visuals, the fast drawing - and, for a sketch, one view
    of its plane. No list of packages is asked first any more (10.1): the tab
    shows one drawing, and which package a file is written by is chosen in
    "Save to ...".
    """
    from partcad_service_json_rpc.core import operations
    from partcad_service_json_rpc.core.session import Session

    session = Session()
    session.partcad = pc
    session.partcad_ctx = nothing_imported
    answer = operations.render_inline(
        session,
        {
            "package": "//nothing_imported",
            "object": name,
            "kind": kind,
            "format": "svg",
            "options_package": output.BUILTIN_DRAFT_PACKAGE,
            "visuals": False,
            "reproducible": False,
            **({"single_view": "top"} if kind == "sketch" else {}),
        },
    )
    drawing = answer["content"].decode("utf-8")
    assert answer["extension"] == "svg" and drawing.startswith("<?xml")
    assert sorted(re.findall(r'data-text="([^"]+)"', drawing)) == sorted(figures)
    # Nothing here is left undimensioned, so there is nothing to say beside it.
    assert "warnings" not in answer


def test_the_package_imports_nothing_a_sandbox_sent_files_is_not_sent():
    """Its own modules and the wrappers', and no other built-in package's.

    A sandbox that is sent files ('remote', 'docker' with 'useDockerRemote') is
    sent the wrappers and the directory of the script it runs, and a package's
    cache key covers its own directory: a module of '//builtin/render' imported
    from here would be missing there, and stale here. That is why the projection
    lives in the wrappers ('projection').
    """
    import ast

    own = {name[:-3] for name in os.listdir(DRAFT_DIR) if name.endswith(".py")}
    wrappers = {name[:-3] for name in os.listdir(WRAPPERS_DIR) if name.endswith(".py")}
    builtin_root = os.path.dirname(DRAFT_DIR)
    siblings = {
        name[:-3]
        for directory in os.listdir(builtin_root)
        if os.path.isdir(os.path.join(builtin_root, directory)) and directory != "draft"
        for name in os.listdir(os.path.join(builtin_root, directory))
        if name.endswith(".py")
    }
    imported = set()
    for name in own:
        with open(os.path.join(DRAFT_DIR, name + ".py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                imported.add(node.module.split(".")[0])
    assert {"draft_layout", "draft_sheet", "projection", "stroke_text", "wrapper_common"} <= imported
    assert not (imported & siblings) - own - wrappers


def _figure_box(sheet, index):
    """The box the strokes of a dimension's figures take on paper."""
    points = [
        p for _l, item, owner in sheet.items if owner == index and item[0] == "text" for line in item[1] for p in line
    ]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _assert_figures_clear(draft_layout, sheet, warnings):
    """Every figure on the sheet, measured on paper: on no line of any view, seen or hidden, no centre mark, no
    other figure, and no extension line, dimension line, leader or arrowhead - its own included; no leader across
    another, or past another hole - neither its leg nor its shoulder - unless a warning names it; and every leader
    ends where no other does (review P8).
    """
    boxes = {index: _figure_box(sheet, index) for index in range(len(sheet.groups))}
    struck = set()
    for index, box in boxes.items():
        for layer, item, owner in sheet.items:
            if layer in ("Title block", "Frame", "Credit") or (owner == index and item[0] == "text"):
                continue
            # A figure's own leader and shoulder stand off it, and are measured too.
            if any(draft_layout._box_meets(box, a, b, slack=0.25) for a, b in draft_layout.segments_of(item)):
                struck.add(index)
        for other, other_box in boxes.items():
            if other != index and draft_layout._overlaps(box, other_box, slack=0.25):
                struck.add(index)
    for index in struck:
        assert any(sheet.groups[index]["text"] in warning for warning in warnings), sheet.groups[index]
    assert not struck, [sheet.groups[index]["text"] for index in struck]
    leaders = {
        index: [item[1] for _l, item, owner in sheet.items if owner == index and item[0] == "polyline"]
        for index, group in enumerate(sheet.groups)
        if group["kind"] == "diameter"
    }
    holes = [item for layer, item, _ in sheet.items if layer == "Visible" and item[0] == "circle"]
    for index, lines in leaders.items():
        for other, other_lines in leaders.items():
            if other <= index:
                continue
            for a, b in lines:
                for c, d in other_lines:
                    assert not draft_layout._crosses(a, b, c, d), (sheet.groups[index], sheet.groups[other])
        tip = lines[0][0]
        said = any("'%s'" % sheet.groups[index]["text"] in warning for warning in warnings)
        for _kind, centre, radius in holes:
            if math.dist(centre, tip) > radius + 1e-6 and not said:
                for a, b in lines:
                    assert not draft_layout._near_segment(centre, radius, a, b), sheet.groups[index]
    _assert_leaders_end_apart(draft_layout, sheet)


def _assert_leaders_end_apart(draft_layout, sheet):
    """Review P8: no two leaders end on one point - and two diameters of one stepped hole on rays SPREAD apart."""
    holes = [item[1:] for layer, item, _ in sheet.items if layer == "Visible" and item[0] == "circle"]
    ends = []
    for index, group in enumerate(sheet.groups):
        if group["kind"] != "diameter":
            continue
        tip = next(item[1][0] for _l, item, owner in sheet.items if owner == index and item[0] == "polyline")
        # Its hole: the circle the arrow's tip is on.
        centre, _radius = min(holes, key=lambda hole: abs(math.dist(hole[0], tip) - hole[1]))
        ends.append((group["text"], centre, tip))
    for i, (text, centre, tip) in enumerate(ends):
        for other_text, other_centre, other_tip in ends[i + 1 :]:
            if math.dist(centre, other_centre) < draft_layout.CONCENTRIC:
                assert draft_layout._rays_apart(centre, tip, other_tip) >= draft_layout.SPREAD - 1e-6, (
                    text,
                    other_text,
                )
            else:
                assert math.dist(tip, other_tip) >= draft_layout.TIPS_APART - 1e-6, (text, other_text)


def _stepped():
    """A block with a step, and a hole of 6 through the low side of it, near the step's edge."""
    import build123d as b3d

    block = b3d.Box(60, 40, 10) + b3d.Pos(-15, 0, 10) * b3d.Box(30, 40, 10)
    return block - b3d.Pos(15, 0, 0) * b3d.Cylinder(3, 40)


def _stepped_hole():
    """A hole stepped three times from 6.6 to 9 - the logo's bolt through its brackets - and a counterbored 6."""
    import build123d as b3d

    part = b3d.Box(80, 60, 20)
    for radius, depth in ((3.3, 40), (3.6, 10), (4.0, 5), (4.5, 2)):
        part -= b3d.Pos(-15, 0, 10 - depth / 2) * b3d.Cylinder(radius, depth)
    part -= b3d.Pos(20, 10, 0) * b3d.Cylinder(3, 40)
    return part - b3d.Pos(20, 10, 7) * b3d.Cylinder(5.5, 6)


def _crowded():
    """Thirteen sizes of three holes each, in a plate 300 by 80: forty-four circles in the top view."""
    import build123d as b3d

    plate = b3d.Box(300, 80, 5)
    for index in range(13):
        for row in (-25, 0, 25):
            plate -= b3d.Pos(-140 + 22 * index, row, 0) * b3d.Cylinder(2 + 0.25 * index, 10)
    return plate


@pytest.mark.cad
@pytest.mark.parametrize(
    "make, kind, asked",
    [
        (_plate, "part", {"page": "a3"}),
        (_plate, "part", {"page": "a4"}),
        # The plate upright on A4 at 1:5: its holes are under two millimetres
        # of paper, its leaders crowd each other.
        (_plate, "part", {"page": "a4", "scale": "1:5"}),
        (_stepped, "part", {}),
        (_stepped_hole, "part", {}),
        (_stepped_hole, "part", {"scale": "1:5"}),
        (_assembly, "assembly", {}),
        (_crowded, "part", {}),
    ],
    ids=["plate-a3", "plate-a4", "plate-a4-1:5", "stepped", "stepped-hole", "stepped-hole-1:5", "assembly", "crowded"],
)
def test_no_figure_is_drawn_over_anything(draft, make, kind, asked):
    draft_layout, _sheet, _render = draft
    sheet, warnings, _info = draft_layout.layout(_request(make(), kind=kind, reproducible=True, **asked))
    _assert_figures_clear(draft_layout, sheet, warnings)
    assert not [warning for warning in warnings if "found no place" in warning]


def _twenty():
    """Twenty sizes of hole, from 3 to 12.5, in two staggered rows along a plate 240 by 60: eight more than are drawn."""
    import build123d as b3d

    plate = b3d.Box(240, 60, 6)
    for index in range(20):
        plate -= b3d.Pos(-114 + 12 * index, (index % 2) * 14 - 7, 0) * b3d.Cylinder(1.5 + 0.25 * index, 12)
    return plate


@pytest.mark.cad
@pytest.mark.parametrize(
    "make, asked",
    [(_crowded, {"page": "a3", "scale": "1:5"}), (_twenty, {"page": "a3", "scale": "1:5"}), (_twenty, {})],
    ids=["13x3-a3-1:5", "20-a3-1:5", "20"],
)
def test_every_hole_figure_is_legible_while_the_sheet_has_room(draft, make, asked):
    """M6: on a sheet that is mostly empty, '3x ⌀7' was printed over '3x ⌀6' and five figures said they were drawn
    over the drawing. Measured on paper: no figure over another figure, or over any line - of a view, a centre mark, a
    dimension, a leader, its own included; no leader across another; and a figure set in a column beside its view,
    whose leader passes other holes, is one the sheet's warnings name."""
    draft_layout, _sheet, _render = draft
    sheet, warnings, _info = draft_layout.layout(_request(make(), reproducible=True, **asked))
    diameters = [index for index, group in enumerate(sheet.groups) if group["kind"] == "diameter"]
    assert len(diameters) == draft_layout.MAX_HOLE_DIMENSIONS
    boxes = {index: _figure_box(sheet, index) for index in range(len(sheet.groups))}
    for index in diameters:
        text = sheet.groups[index]["text"]
        for other, box in boxes.items():
            assert other == index or not draft_layout._overlaps(boxes[index], box, slack=0.25), (text, other)
        for layer, item, owner in sheet.items:
            if layer in ("Title block", "Frame", "Credit") or (owner == index and item[0] == "text"):
                continue
            assert not any(
                draft_layout._box_meets(boxes[index], a, b, slack=0.25) for a, b in draft_layout.segments_of(item)
            ), (text, layer, item[0])
    leaders = {
        index: [item[1] for _l, item, owner in sheet.items if owner == index and item[0] == "polyline"]
        for index in diameters
    }
    for index in diameters:
        for other in diameters:
            if other > index:
                assert not any(
                    draft_layout._crosses(a[0], a[1], b[0], b[1]) for a in leaders[index] for b in leaders[other]
                ), (sheet.groups[index]["text"], sheet.groups[other]["text"])
    holes = [item for layer, item, _ in sheet.items if layer == "Visible" and item[0] == "circle"]
    beside = [warning for warning in warnings if "is set beside the" in warning]
    for index in diameters:
        tip = leaders[index][0][0]
        # Its leg or its shoulder (review P8: a shoulder ran over the hole another arrow ended on).
        past = [
            centre
            for _kind, centre, radius in holes
            for a, b in leaders[index]
            if math.dist(centre, tip) > radius + 1e-6 and draft_layout._near_segment(centre, radius, a, b)
        ]
        if past:
            assert any("'%s'" % sheet.groups[index]["text"] in warning for warning in beside), sheet.groups[index]
    _assert_leaders_end_apart(draft_layout, sheet)
    assert not [warning for warning in warnings if "found no place" in warning]


@pytest.mark.cad
@pytest.mark.parametrize("scale", [None, "1:5"])
def test_each_diameter_of_a_stepped_hole_is_by_it_on_a_ray_of_its_own(draft, scale):
    """Review P8: the logo's bolt hole, four diameters about one centre, had its four leaders set beside the view and
    fanned onto one point - each diameter counted the others as holes its leader passed. Each is by its hole now, and
    nothing is said."""
    draft_layout, _sheet, _render = draft
    sheet, warnings, _info = draft_layout.layout(_request(_stepped_hole(), reproducible=True, scale=scale))
    texts = {group["text"] for group in sheet.groups if group["kind"] == "diameter"}
    assert {"\u23006.6", "\u23007.2", "\u23008", "\u23009", "\u23006", "\u230011"} == texts
    assert not [warning for warning in warnings if "beside" in warning or "no place" in warning], warnings
    _assert_leaders_end_apart(draft_layout, sheet)


def test_a_column_leader_comes_from_another_hole_of_its_size_before_it_breaks_a_rule(draft):
    """Review P8: a size set in a column took its leader from the hole nearest an edge of its view, through whatever
    was in the way. Another hole of the size that offers a leader keeping every rule is taken first."""
    draft_layout, _sheet, _render = draft
    view = (0.0, 0.0, 100.0, 50.0)
    boxed_in, free = (90.0, 25.0), (10.0, 40.0)
    # Eight small holes round the one nearest the edge: every straight leader
    # from it passes one of them.
    ring = [
        ((boxed_in[0] + 5 * math.cos(math.radians(a)), boxed_in[1] + 5 * math.sin(math.radians(a))), 1.0)
        for a in range(0, 360, 45)
    ]
    circles = [(boxed_in, 1.5), (free, 1.5)] + ring
    holes = [(boxed_in, 1.5, view, "top"), (free, 1.5, view, "top")]
    answer = draft_layout.place_columns(
        [(0, "2x \u23003", holes)], draft_layout.Room(), (-300, -300, 400, 400), circles
    )
    geometry, broken, hole = answer[0]
    assert hole[0] == free and broken == 0, (hole, broken)


def test_a_leader_keeps_off_other_holes_and_other_leaders_ends(draft):
    """Review P8, the rule itself: a leader is broken where its shoulder runs over another hole, where it ends on
    the point another leader ends on, and - for a diameter of a stepped hole - where it runs along the ray of
    another of the hole's diameters; crossing the rims of that hole's other diameters breaks nothing."""
    draft_layout, _sheet, _render = draft

    class Room:
        def __init__(self, tips=()):
            self.leaders, self.tips = [], list(tips)

        def boxes_met(self, a, b):
            return False

    def geometry(tip, knee, shoulder):
        # Its figures in a box by the knee, clear of every hole here: only the lines are asked.
        return tip, knee, shoulder, knee, (knee[0], knee[1] + 0.5, knee[0] + 3, knee[1] + 3)

    # A hole of 4 at the origin, its leader up and right, its shoulder running right
    # - over a hole of 2 at (20, 10), where it is broken, and clear of one at (20, 30).
    clear = geometry((1.41, 1.41), (6.4, 10.0), (26.0, 10.0))
    assert draft_layout.leader_broken((0, 0), 2, clear, [((0, 0), 2), ((20, 30), 1)], Room()) == 0
    assert draft_layout.leader_broken((0, 0), 2, clear, [((0, 0), 2), ((20, 10), 1)], Room()) == 1
    # Another hole's leader ended where this one ends.
    elsewhere = ((3.0, 0.0), (1.6, 1.6))
    assert draft_layout.leader_broken((0, 0), 2, clear, [], Room([elsewhere])) == 1
    assert draft_layout.leader_broken((0, 0), 2, clear, [], Room([((3.0, 0.0), (9.0, 9.0))])) == 0
    # A larger diameter about the same centre: its rim is crossed, which is no fault ...
    assert draft_layout.leader_broken((0, 0), 2, clear, [((0, 0), 2), ((0, 0), 4)], Room()) == 0
    # ... but its leader leaving along the same ray is, and one SPREAD round is not.
    along = (2.83, 2.83)
    assert draft_layout.leader_broken((0, 0), 2, clear, [((0, 0), 4)], Room([((0, 0), along)])) == 1
    turned = math.radians(45 + draft_layout.SPREAD + 1)
    round_ = (4 * math.cos(turned), 4 * math.sin(turned))
    assert draft_layout.leader_broken((0, 0), 2, clear, [((0, 0), 4)], Room([((0, 0), round_)])) == 0


@pytest.mark.cad
@pytest.mark.parametrize(
    "size, scale, where",
    [((12.25, 30, 20), 1, "outside"), ((2, 2, 200), "1:5", "outside"), ((60, 40, 20), 1, "between")],
)
def test_a_figure_that_does_not_fit_between_its_extension_lines_goes_beside_them(draft, size, scale, where):
    """'12.25' is 14.6 mm of figures over 12.25 mm; a 2 mm rod's '2' at 1:5 is 2.9 mm over 0.4 mm (ISO 129-1)."""
    import build123d as b3d

    draft_layout, _sheet, _render = draft
    sheet, warnings, _info = draft_layout.layout(_request(b3d.Box(*size), scale=scale, iso=False))
    _assert_figures_clear(draft_layout, sheet, warnings)
    index = next(i for i, group in enumerate(sheet.groups) if group["kind"] == "width")
    x0, _y0, x1, _y1 = _figure_box(sheet, index)
    ends = sorted(
        line[0][0]
        for _l, item, owner in sheet.items
        if owner == index and item[0] == "polyline"
        for line in [item[1]]
        if abs(line[0][0] - line[1][0]) < 1e-9
    )
    between = ends[0] < x0 and x1 < ends[-1]
    assert between is (where == "between")
    if where == "outside":
        # Beside the dimension line, which runs on under the figures.
        line = next(
            item[1]
            for _l, item, owner in sheet.items
            if owner == index and item[0] == "polyline" and abs(item[1][0][1] - item[1][1][1]) < 1e-9
        )
        assert max(p[0] for p in line) >= x1 or min(p[0] for p in line) <= x0


@pytest.mark.cad
def test_an_arrowhead_is_no_larger_than_the_hole_it_points_at(draft):
    draft_layout, _sheet, _render = draft
    sheet, _warnings, info = draft_layout.layout(_request(_plate(), page="a4", scale="1:5", reproducible=True))
    for index, group in enumerate(sheet.groups):
        if group["kind"] != "diameter":
            continue
        (head,) = [item[1] for _l, item, owner in sheet.items if owner == index and item[0] == "fill"]
        length = max(math.dist(head[0], head[1]), math.dist(head[0], head[2]))
        assert length <= max(1.0, group["value"] * info["scale"]) / math.cos(math.radians(15)) + 1e-9


@pytest.mark.cad
@pytest.mark.parametrize("page, outside", [("a3", False), ("a4", True)])
def test_a_dimension_too_short_for_its_arrows_has_them_outside(draft, page, outside):
    """The plate's 10 mm is 10 mm of paper at 1:1 on A3, room for both arrowheads; at 1:2 on A4, 5 mm, which is not."""
    draft_layout, _sheet, _render = draft
    sheet, _warnings, info = draft_layout.layout(_request(_plate(), page=page, reproducible=True))
    assert info["scale"] == (1 if page == "a3" else 0.5)
    index = next(i for i, group in enumerate(sheet.groups) if group["kind"] == "height")
    arrows = [item[1] for _layer, item, owner in sheet.items if owner == index and item[0] == "fill"]
    lines = [item[1] for _layer, item, owner in sheet.items if owner == index and item[0] == "polyline"]
    # The two extension lines are horizontal; the dimension line between them upright.
    ends = sorted(line[0][1] for line in lines if abs(line[0][1] - line[1][1]) < 1e-9)
    low, high = ends[0], ends[-1]
    inner = [p for arrow in arrows for p in arrow if low + 1e-6 < p[1] < high - 1e-6]
    assert (not inner) is outside


# --------------------------------------------------------------------------- #
# The review of stage 7: what each finding asked for, pinned                  #
# --------------------------------------------------------------------------- #


@pytest.mark.cad
def test_the_credit_line_is_as_high_as_the_labels_and_centred_in_the_margin(draft):
    """Z10: capitals 1.8 mm high, the title block's labels' height, in the middle of the 10 mm under the frame."""
    import credit

    draft_layout, _sheet, render_draft = draft
    sheet, _warnings = render_draft.sheet_of(_request(_plate()))
    lines = [item for layer, item, _ in sheet.items if layer == "Credit"][0][1]
    ys = [p[1] for line in lines for p in line]
    cap = draft_layout.LABEL_HEIGHT
    baseline = min(ys)
    assert baseline == pytest.approx((draft_layout.MARGIN - cap) / 2)
    assert max(ys) <= baseline + cap + 1e-9
    assert (credit.on_sheet(20, 0, 420, 297, 10, cap)[1]) == pytest.approx(credit.STROKE * cap)


@pytest.mark.cad
@pytest.mark.parametrize("bad", ["nul\0title", "esc\x1btitle", "bel\x07title", "￾"])
def test_nothing_xml_cannot_hold_is_written_into_the_svg(draft, tmp_path, bad):
    """Z5: a control character in what the sheet writes is left out, and said once; the SVG parses as XML."""
    import xml.dom.minidom

    _layout, _sheet, render_draft = draft
    render_draft._LAST.clear()
    path = tmp_path / "sheet.svg"
    result = render_draft.process(str(path), _request(_box(), title=bad, company=bad))
    assert result["success"], result.get("exception")
    xml.dom.minidom.parse(str(path))
    said = [warning for warning in result.get("warnings", []) if "which XML cannot hold" in warning]
    assert len(said) == 1


def test_render_s_own_svg_description_leaves_out_what_xml_cannot_hold(monkeypatch):
    """Z5, '//builtin/render''s writer: the object's name and package in a drawing's metadata."""
    monkeypatch.syspath_prepend(WRAPPERS_DIR)
    import xml_text

    left_out = []
    assert xml_text.allowed("a\0b\x1bc\td", left_out) == "abc\td"
    assert left_out == ["\0", "\x1b"]
    assert xml_text.said(left_out).endswith("U+0000 U+001B")
    assert xml_text.allowed("\U0001f600�", []) == "\U0001f600�"


@pytest.mark.cad
def test_hidden_lines_are_dashed_and_centre_lines_chain_dotted(draft):
    """Z8: the SVG's hidden group is dashed, its centre group long-dash-dot; the DXF's layers carry the same."""
    _layout, draft_sheet, render_draft = draft
    sheet, _warnings = render_draft.sheet_of(_request(_plate()))
    text = draft_sheet.svg(sheet)
    hidden = re.search(r'<g id="hidden"[^>]*>', text).group(0)
    centre = re.search(r'<g id="centre"[^>]*>', text).group(0)
    assert 'stroke-dasharray="3 0.75"' in hidden
    assert 'stroke-dasharray="6 0.75 0.125 0.75"' in centre
    assert "stroke-dasharray" not in re.search(r'<g id="visible"[^>]*>', text).group(0)


@pytest.mark.cad
def test_the_views_line_up_as_projection_lines_carry_them(draft):
    """Z8: in third angle the top view is right above the front one, the right view level with it."""
    draft_layout, _sheet, _render = draft
    views, _sizes, _holes = draft_layout.views_of(_request(_plate()), False)
    draft_layout.arrange(views, "third", 1.0)
    front, top, right = (views[name].box() for name in ("front", "top", "right"))
    assert (top[0], top[2]) == pytest.approx((front[0], front[2]), abs=1e-9)
    assert (right[1], right[3]) == pytest.approx((front[1], front[3]), abs=1e-9)
    assert top[1] > front[3] and right[0] > front[2]


@pytest.mark.cad
def test_figures_say_what_the_model_measures_to_a_thousandth(draft):
    """Z8: '12.25' is written so, and a size of 12.125 as '12.125' - not rounded to one place."""
    import build123d as b3d

    draft_layout, _sheet, _render = draft
    assert [draft_layout.number_text(v) for v in (12.25, 12.125, 80.0, 0.3)] == ["12.25", "12.125", "80", "0.3"]
    sheet, _warnings, _info = draft_layout.layout(_request(b3d.Box(12.125, 30, 20), scale=1))
    assert [text for text, _ in _dimensions(sheet)["width"]] == ["12.125"]


@pytest.mark.cad
def test_the_title_block_says_the_scale_drawn_at_the_date_and_the_material(draft):
    """Z8 and Z11: the scale is the one drawn at, the date of issue is written, the material defaults to none given."""
    draft_layout, _sheet, _render = draft
    sheet, _warnings, info = draft_layout.layout(_request(_plate(), page="a4", scale="1:5", date="2026-12-16"))
    assert info["scale"] == 0.2
    texts = _notes(sheet)
    assert "1:5" in texts and "1:1" not in texts
    assert "2026-12-16" in texts


@pytest.mark.cad
def test_an_open_arc_is_no_hole(draft):
    """Z8: half a hole cut by the part's edge is no size; nor is a fillet's quarter cylinder; the whole one is."""
    import build123d as b3d

    draft_layout, _sheet, _render = draft
    half = b3d.Box(60, 40, 10) - b3d.Pos(30, 0, 0) * b3d.Cylinder(5, 20)
    assert draft_layout.cylinders(half.wrapped) == []
    filleted = b3d.fillet(b3d.Box(60, 40, 10).edges().filter_by(b3d.Axis.Z), 4)
    assert draft_layout.cylinders(filleted.wrapped) == []
    whole = half - b3d.Cylinder(3, 20)
    assert [round(2 * radius, 6) for _p, _a, radius, _l in draft_layout.cylinders(whole.wrapped)] == [6.0]
    arc = b3d.Edge.make_circle(5, start_angle=0, end_angle=180)
    assert draft_layout.whole_circles(arc.wrapped) == []
    assert len(draft_layout.whole_circles(b3d.Edge.make_circle(5).wrapped)) == 1


@pytest.mark.cad
def test_numbers_in_the_svg_are_written_to_a_thousandth(draft):
    """Z8: every coordinate to PRECISION places and no more - what makes the same sheet the same bytes."""
    _layout, draft_sheet, render_draft = draft
    sheet, _warnings = render_draft.sheet_of(_request(_assembly(), kind="assembly"))
    text = draft_sheet.svg(sheet)
    decimals = {len(number.split(".")[1]) for number in re.findall(r"-?\d+\.\d+", text)}
    assert max(decimals) <= draft_sheet.PRECISION == 3


@pytest.mark.cad
@pytest.mark.parametrize("angle", ["third", "first"])
def test_the_depth_is_dimensioned_across_the_side_view(draft, angle):
    """Z8: under the right view in third angle, over it in first - not under the front view."""
    draft_layout, _sheet, _render = draft
    sheet, _warnings, _info = draft_layout.layout(_request(_box(), angle=angle, iso=False))
    width = _figure_box(sheet, next(i for i, g in enumerate(sheet.groups) if g["kind"] == "width"))
    depth = _figure_box(sheet, next(i for i, g in enumerate(sheet.groups) if g["kind"] == "depth"))
    side_x = (depth[0] + depth[2]) / 2
    front_x = (width[0] + width[2]) / 2
    assert (side_x > front_x) is (angle == "third")


@pytest.mark.cad
def test_the_frame_leaves_the_filing_margin_on_the_left(draft):
    """Z8: ISO 5457's 20 mm on the edge the sheet is filed by, 10 mm on the others."""
    draft_layout, _sheet, _render = draft
    sheet, _warnings, _info = draft_layout.layout(_request(_box()))
    (frame,) = [item[1] for layer, item, _ in sheet.items if layer == "Frame"]
    xs, ys = [p[0] for p in frame], [p[1] for p in frame]
    assert (min(xs), min(ys), max(xs), max(ys)) == (20.0, 10.0, 410.0, 287.0)


@pytest.mark.cad
@pytest.mark.parametrize("reproducible", [False, True], ids=["polygonal", "exact"])
def test_centre_marks_cross_where_the_holes_are_drawn(draft, reproducible):
    """Z8: each centre mark crosses at the middle of the hole the view draws, whichever projection drew it."""
    draft_layout, draft_sheet, _render = draft
    sheet, _warnings, _info = draft_layout.layout(_request(_plate(), reproducible=reproducible, dimensions=False))
    marks = [item[1] for layer, item, _ in sheet.items if layer == "Centre"]
    centres = {(round((a[0] + b[0]) / 2, 3), round((a[1] + b[1]) / 2, 3)) for a, b in (mark for mark in marks)}
    visible = [item for layer, item, _ in sheet.items if layer == "Visible"]
    drawn = []
    for item in visible:
        if item[0] == "circle":
            drawn.append((round(item[1][0], 3), round(item[1][1], 3)))
        elif item[0] == "polyline" and item[2] and len(item[1]) > 8:
            x0, y0, x1, y1 = draft_sheet.bounds([item])
            if abs((x1 - x0) - (y1 - y0)) < 0.05:
                drawn.append((round((x0 + x1) / 2, 3), round((y0 + y1) / 2, 3)))
    assert len(centres) == 3
    for centre in centres:
        assert any(math.dist(centre, hole) < 0.05 for hole in drawn), (centre, drawn)


@pytest.mark.cad
def test_the_diameter_sign_is_not_the_font_s_zero(draft, monkeypatch):
    """Z9: a ring a little over half the cap height, struck through past it on both sides; the zero unchanged."""
    monkeypatch.syspath_prepend(WRAPPERS_DIR)
    import stroke_text

    ring, stroke = stroke_text._GLYPHS["⌀"]
    ys = [p[1] for p in ring]
    assert (max(ys) - min(ys)) / stroke_text.CAP_HEIGHT == pytest.approx(3.4 / 6.0, abs=0.01)
    (sx0, sy0), (sx1, sy1) = stroke
    assert sy0 < min(ys) - 0.5 and sy1 > max(ys) + 0.5
    zero = stroke_text._GLYPHS["0"]
    assert zero[0][0] == (1, 6) and zero[1] == [(0.6, 1.2), (3.4, 4.8)]


@pytest.mark.cad
def test_the_dxf_says_its_extents_and_draws_each_hole_once(draft, tmp_path):
    """Z13: $EXTMIN and $EXTMAX are the paper's corners, and the exact projection's far rim is not drawn on the near one."""
    _layout, _sheet, render_draft = draft
    # ezdxf writes in text mode, so a DXF has the platform's line ends, as every
    # DXF '//builtin/render' writes does: on Windows each line ends in "\r\n".
    data = _write(render_draft, tmp_path / "plate.dxf", _request(_plate(), reproducible=True)).decode()
    data = data.replace("\r\n", "\n")

    def header(name):
        at = data.index("$" + name)
        values = re.findall(r"\n ?(1[0-9]|2[0-9]|3[0-9])\n([^\n]+)", data[at : at + 200])
        return [float(value) for _code, value in values[:2]]

    assert header("EXTMIN") == [0.0, 0.0]
    assert header("EXTMAX") == [420.0, 297.0]
    import ezdxf

    document = ezdxf.readfile(str(tmp_path / "plate.dxf"))
    circles = [
        (e.dxf.layer, tuple(round(c, 3) for c in e.dxf.center)[:2], round(e.dxf.radius, 3))
        for e in document.modelspace().query("CIRCLE")
    ]
    seen = {(centre, radius) for layer, centre, radius in circles if layer == "Visible"}
    assert not [c for c in circles if c[0] == "Hidden" and (c[1], c[2]) in seen]
    assert len(seen) == 3


def test_a_png_says_its_resolution(draft, tmp_path):
    """Z14: a pHYs chunk with the dots per inch drawn at, after the header and before the image data."""
    import struct
    import zlib

    _layout, _sheet, render_draft = draft
    path = tmp_path / "plain.png"

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"\x00\xff\xff\xff\xff\xff\xff")
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"pHYs", b"\x00" * 9)
        + chunk(b"IDAT", pixels)
        + chunk(b"IEND", b"")
    )
    render_draft.with_resolution(str(path), 300)
    data = path.read_bytes()
    kinds = []
    at = 8
    while at < len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        kinds.append((data[at + 4 : at + 8], data[at + 8 : at + 8 + length]))
        at += 12 + length
    assert [kind for kind, _ in kinds] == [b"IHDR", b"pHYs", b"IDAT", b"IEND"]
    assert struct.unpack(">IIB", kinds[1][1]) == (11811, 11811, 1)


@pytest.mark.cad
def test_a_refused_parameter_is_answered_once_and_written_nowhere_else(draft, tmp_path, capsys):
    """Review P10: a refused 'dpi' was said three times - on the script's standard error, which the core warned of
    with the sandbox's whole command line, as the failure, and again as its 'exception'. Through the wrapper that runs
    the drawing, the answer carries it once, with the line it was raised on for '--verbose', and nothing is written to
    standard error."""
    import wrapper_export

    script = os.path.join(DRAFT_DIR, "render_draft.py")
    result = wrapper_export.process(script, str(tmp_path / "box.png"), _request(_box(), dpi=5))
    assert result["success"] is False
    assert result["exception"] == (
        "'dpi' is 5; an A3 sheet is rasterized at 10 to 719 dots per inch, "
        "the most at which it is no more than a hundred million pixels"
    )
    assert result["where"].startswith("render_draft.py, line ")
    assert capsys.readouterr().err == ""


@pytest.mark.cad
@pytest.mark.parametrize(
    "asked, said",
    [
        ({"dpi": "abc"}, "'dpi' is 'abc'; it is a number of dots per inch"),
        ({"dpi": [150]}, "'dpi' is [150]; it is a number of dots per inch"),
        ({"dpi": True}, "'dpi' is True; it is a number of dots per inch"),
        # The range said is the page's (M8): A3 stops at 719, where its pixels pass a
        # hundred million - said in words, not as the constant's name (P10).
        (
            {"dpi": 5},
            "'dpi' is 5; an A3 sheet is rasterized at 10 to 719 dots per inch, "
            "the most at which it is no more than a hundred million pixels",
        ),
        ({"dpi": 1200}, "'dpi' is 1200; an A3 sheet is rasterized at 10 to 719 dots per inch"),
        ({"dpi": 720}, "'dpi' is 720; an A3 sheet is rasterized at 10 to 719 dots per inch"),
        ({"dpi": 1200, "page": "A4"}, "'dpi' is 1200; an A4 sheet is rasterized at 10 to 1017 dots per inch"),
        ({"dpi": 300, "page": "A0"}, "'dpi' is 300; an A0 sheet is rasterized at 10 to 254 dots per inch"),
        ({"iso": "nonsense"}, "'iso' is 'nonsense'; it is true or false"),
        ({"hidden_lines": [1]}, "'hidden_lines' is [1]; it is true or false"),
    ],
)
def test_a_parameter_is_refused_by_name_in_words(draft, asked, said):
    """Z15: no raw Python message - and a raster bounded by its pixels, by name."""
    _layout, _sheet, render_draft = draft
    render_draft._LAST.clear()
    result = render_draft.process(os.devnull + ".png", _request(_box(), **asked))
    assert result["success"] is False
    assert said in result["exception"], result["exception"]


@pytest.mark.cad
def test_the_most_dpi_is_the_page_s_and_is_taken(draft):
    """M8: the bound said is the one this page has; at it, nothing is refused; a small sheet keeps 1200."""
    from types import SimpleNamespace

    _layout, _sheet, render_draft = draft
    caps = {name: render_draft.most_dpi(SimpleNamespace(width=w, height=h)) for name, (w, h) in _layout.PAGES.items()}
    assert caps == {"a0": 254, "a1": 359, "a2": 508, "a3": 719, "a4": 1017}
    a3 = SimpleNamespace(width=420.0, height=297.0)
    assert render_draft.dpi_of({"dpi": 719}, a3) == 719.0 and render_draft.dpi_of({}, a3) == render_draft.DPI
    small = SimpleNamespace(width=100.0, height=50.0)
    with pytest.raises(ValueError) as refused:
        render_draft.dpi_of({"dpi": 1201}, small)
    assert str(refused.value) == "'dpi' is 1201; a sheet 100 by 50 mm is rasterized at 10 to 1200 dots per inch"
    # Upright A4 is named as A4 too.
    assert render_draft.sheet_named(SimpleNamespace(width=210.0, height=297.0)) == "an A4 sheet"


@pytest.mark.cad
def test_a_parameter_the_sheet_has_none_of_is_drawn_past_and_said_by_partcad(draft, tmp_path):
    """Z15, as review P5 has it: 'titel' is said by PartCAD, which knows what was written for the sheet
    ('shape._say_no_parameter', tested in test_output_named_implementation.py), and the sheet draws past it - it
    cannot tell a misspelling from a default another package's layer gave its type."""
    _layout, _sheet, render_draft = draft
    render_draft._LAST.clear()
    result = render_draft.process(
        str(tmp_path / "s.svg"), _request(_box(), titel="Bracket", views=["top"], shape_type="build123d")
    )
    assert result["success"], result.get("exception")
    assert not [w for w in result.get("warnings", []) if "titel" in w]
