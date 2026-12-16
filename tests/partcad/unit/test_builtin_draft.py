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
    """Two holes of 8 and one of 15: '⌀8' once and '⌀15' once, whichever way the views are projected."""
    draft_layout, _sheet, _render = draft
    plate = _plate()
    sheet, warnings, _info = draft_layout.layout(_request(plate, reproducible=reproducible))
    assert not warnings
    found = _dimensions(sheet)
    sizes = _hole_sizes(plate)
    assert sizes == {8.0, 15.0}
    assert sorted(found["diameter"], key=lambda pair: pair[1]) == [
        ("⌀" + draft_layout.number_text(size), pytest.approx(size)) for size in sorted(sizes)
    ]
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
        "diameter": sorted(["⌀8", "⌀15"]),
    }
    # An assembly's sheet is A2 unless it says otherwise.
    assert (sheet.width, sheet.height) == (594.0, 420.0)


@pytest.mark.cad
@pytest.mark.parametrize("plane", ["XY", "XZ", "YZ"])
def test_a_sketch_is_one_view_dimensioned_in_its_own_plane(draft, plane):
    """Flat in XY or standing in another plane, the same sketch is the same drawing: 70 by 30, '⌀6' and '⌀10'."""
    import build123d as b3d

    draft_layout, _sheet, _render = draft
    sketch = _sketch(getattr(b3d.Plane, plane))
    sheet, warnings, _info = draft_layout.layout(_request(sketch, kind="sketch"))
    assert not warnings
    found = _dimensions(sheet)
    assert {kind: sorted(text for text, _ in found[kind]) for kind in found} == {
        "width": ["70"],
        "height": ["30"],
        "diameter": sorted(["⌀6", "⌀10"]),
    }
    assert _hole_sizes(sketch) == {6.0, 10.0}
    # One view, and nothing hidden in it.
    assert not [item for layer, item, _ in sheet.items if layer == "Hidden"]


@pytest.mark.cad
def test_more_sizes_of_hole_than_it_dimensions_are_said(draft):
    import build123d as b3d

    draft_layout, _sheet, _render = draft
    plate = b3d.Box(200, 40, 5)
    for index in range(draft_layout.MAX_HOLE_DIMENSIONS + 2):
        plate -= b3d.Pos(-90 + 13 * index, 0, 0) * b3d.Cylinder(2 + 0.25 * index, 10)
    sheet, warnings, _info = draft_layout.layout(_request(plate))
    assert len(_dimensions(sheet)["diameter"]) == draft_layout.MAX_HOLE_DIMENSIONS
    assert warnings == ["2 more sizes of hole than the 12 dimensioned are not dimensioned"]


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
    _, warnings, forced = draft_layout.layout(_request(b3d.Box(9000, 40, 20), page="a4", scale="1:100"))
    assert forced["scale"] == 1 / 100
    assert warnings == ["the views do not fit an A4 sheet at 1:100; name a larger 'page' or a smaller 'scale'"]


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


# --------------------------------------------------------------------------- #
# Through PartCAD: no index, both spellings, the PDF and the PNG              #
# --------------------------------------------------------------------------- #


PACKAGE = """\
name: //nothing_imported
parts:
  plate:
    type: build123d
    path: plate.py
sketches:
  outline:
    type: build123d
    path: outline.py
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
    for name, text in (("partcad.yaml", PACKAGE), ("plate.py", PLATE), ("outline.py", OUTLINE)):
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
    assert sorted(re.findall(r'data-text="([^"]+)"', drawing)) == sorted(["80", "10", "50", "⌀8", "⌀15"])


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
def test_the_draft_tab_s_two_requests_are_answered_with_nothing_imported(nothing_imported, tmp_path):
    """What the Draft tab asks the daemon, starting on '//builtin/draft': its formats, then a sketch's drawing.

    The tab names the package it starts on ('DRAFT_PLUGINS' in the extension),
    asks what it draws ('render.formats') and has the SVG drawn ('render.inline',
    with what it sends for a sketch: one view, and no visuals).
    """
    from partcad_service_json_rpc.core import operations
    from partcad_service_json_rpc.core.session import Session

    session = Session()
    session.partcad = pc
    session.partcad_ctx = nothing_imported
    formats = operations.render_formats(session, {"package": output.BUILTIN_DRAFT_PACKAGE})
    assert formats["package"] == output.BUILTIN_DRAFT_PACKAGE
    assert [entry["name"] for entry in formats["formats"]] == ["svg", "pdf", "png", "dxf"]

    answer = operations.render_inline(
        session,
        {
            "package": "//nothing_imported",
            "object": "outline",
            "kind": "sketch",
            "format": "svg",
            "options_package": output.BUILTIN_DRAFT_PACKAGE,
            "visuals": False,
            "single_view": "top",
        },
    )
    drawing = answer["content"].decode("utf-8")
    assert answer["extension"] == "svg" and drawing.startswith("<?xml")
    assert sorted(re.findall(r'data-text="([^"]+)"', drawing)) == sorted(["70", "30", "⌀6", "⌀10"])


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


@pytest.mark.cad
@pytest.mark.parametrize("page", ["a3", "a4"])
def test_no_figures_lie_on_each_other_or_on_a_hole(draft, page):
    """Small views (the plate at 1:2 on an upright A4) crowd the leaders: none crosses another, no figures overlap.

    The arrowheads of a dimension too short for them go outside, pointing in.
    """
    draft_layout, draft_sheet, _render = draft
    sheet, _warnings, _info = draft_layout.layout(_request(_plate(), page=page, reproducible=True))

    def box_of(index):
        points = [
            p
            for _l, item, owner in sheet.items
            if owner == index and item[0] == "text"
            for line in item[1]
            for p in line
        ]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        return min(xs), min(ys), max(xs), max(ys)

    boxes = [box_of(index) for index in range(len(sheet.groups))]
    for one in range(len(boxes)):
        for other in range(one + 1, len(boxes)):
            assert not draft_layout._overlaps(boxes[one], boxes[other], slack=0.0), (
                sheet.groups[one],
                sheet.groups[other],
            )
    # The holes seen end on, drawn as circles by the exact projection: no figures on any of them.
    holes = [item for layer, item, _ in sheet.items if layer == "Visible" and item[0] == "circle"]
    assert len(holes) == 3
    for index, group in enumerate(sheet.groups):
        for _kind, (x, y), radius in holes:
            assert not draft_layout._overlaps(
                boxes[index], (x - radius, y - radius, x + radius, y + radius), slack=0.0
            ), group
    leaders = [
        item[1]
        for _layer, item, owner in sheet.items
        if owner is not None and sheet.groups[owner]["kind"] == "diameter" and item[0] == "polyline"
    ]
    for one in range(len(leaders)):
        for other in range(one + 1, len(leaders)):
            a, b = leaders[one]
            c, d = leaders[other]
            assert not draft_layout._crosses(a, b, c, d)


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
