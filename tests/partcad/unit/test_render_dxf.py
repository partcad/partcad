#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Unit tests for rendering 2D projections to DXF.

A DXF is the SVG renderer's drawing ('render_svg.draw'), written with
build123d's DXF exporter from the projected edges themselves -- so a circle is a
CIRCLE and an arc an ARC. It used to be the SVG file, converted, with every
curve flattened into twenty lines.

What is specific to DXF besides is that a written file is not a function of the
drawing alone. ezdxf stamps every save with the time it happened and a fresh
pair of GUIDs, and it derives the order of the CLASSES section from a 'set' of
type names, whose iteration order follows a per-process hash seed. Both make
two saves of one drawing differ, which would cost PartCAD a checked-in DXF: the
examples are a regression canary only because rendering them twice produces
the same bytes. 'reproducible' settles both, and rounds every measurement as an
SVG's are. It is 'false' unless asked for, like every other file type's -- it
used to be on here and here alone (see 'output.REPRODUCIBLE_KEY').

These run the renderer in this process with the real kernel, as the sandbox
runs it.
"""

import collections
import importlib.util
import os
import sys

import pytest

import partcad as pc
from partcad import output

RENDER_DIR = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
WRAPPERS_DIR = os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "wrappers")


@pytest.fixture(scope="module")
def render_dxf():
    """'render_dxf.py', imported as the sandbox imports it: beside 'render_svg.py' and the wrappers."""
    saved_path = list(sys.path)
    saved_modules = {name: sys.modules.get(name) for name in ("render_svg", "render_dxf")}
    sys.path.append(RENDER_DIR)
    sys.path.append(WRAPPERS_DIR)
    try:
        spec = importlib.util.spec_from_file_location("render_dxf", os.path.join(RENDER_DIR, "render_dxf.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.path[:] = saved_path
        for name, saved in saved_modules.items():
            if saved is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = saved


@pytest.fixture(autouse=True)
def ezdxf_options(monkeypatch):
    """The fixed-metadata switch is a global of the ezdxf module: put back whatever a test leaves it as."""
    import ezdxf

    monkeypatch.setattr(
        ezdxf.options, "write_fixed_meta_data_for_testing", ezdxf.options.write_fixed_meta_data_for_testing
    )
    return ezdxf.options


def _plate():
    """A plate with a round hole through it, off the origin: what a drawing of lines and a circle is made of."""
    import build123d as bd

    plate = bd.Pos(50, 20, 0) * bd.Box(40, 30, 5)
    return (plate - bd.Pos(50, 20, 0) * bd.Cylinder(6, 5)).wrapped


def _render(render_dxf, path, reproducible, **request):
    request = {"wrapped": _plate(), "shape_kind": "part", "reproducible": reproducible, **request}
    request.setdefault("viewport_origin", [0, 0, 100])
    request.setdefault("viewport_up", [0, 1, 0])
    result = render_dxf.process(str(path), request)
    assert result["success"] is True, result
    return result


def _read(path):
    import ezdxf

    return ezdxf.readfile(str(path))


def test_the_builtin_dxf_declares_the_flag_and_leaves_it_off():
    """Off, like every other built-in file type, and stated rather than implied.

    It was on here until 'reproducible' became a field of the protocol. One file
    type whose default answer differed from every other file type's is one place
    where the word did not mean what it says everywhere else, and a package
    could not turn it on for its SVG and have its DXF follow.
    """
    ctx = pc.init("examples")
    declared = output.builtin_formats(ctx, output.RENDER)["dxf"]
    assert declared["reproducible"] is False


def test_a_circle_is_written_as_a_circle_where_it_is(render_dxf, tmp_path):
    """The exact projection keeps a circle a circle, and the DXF keeps what the projection drew."""
    _render(render_dxf, tmp_path / "plate.dxf", reproducible=True)

    space = _read(tmp_path / "plate.dxf").modelspace()
    kinds = collections.Counter(entity.dxftype() for entity in space)
    assert kinds["CIRCLE"] == 1, kinds
    assert set(kinds) <= {"LINE", "CIRCLE"}, kinds
    (circle,) = space.query("CIRCLE")
    assert circle.dxf.radius == pytest.approx(6)
    assert (circle.dxf.center.x, circle.dxf.center.y) == pytest.approx((50, 20))


def test_asked_for_the_exact_projection_a_circle_is_a_circle_without_being_reproducible(render_dxf, tmp_path):
    """What the built-in 'dxf' is asked for ('projection: exact'): the curves, without fixing the bytes."""
    _render(render_dxf, tmp_path / "plate.dxf", reproducible=False, projection="exact")

    kinds = collections.Counter(entity.dxftype() for entity in _read(tmp_path / "plate.dxf").modelspace())
    assert kinds["CIRCLE"] == 1, kinds


def test_asked_for_the_polygonal_projection_a_circle_is_a_chain_of_lines(render_dxf, tmp_path):
    """What a DXF is when the exact projection crashed, or when the file type asks for the fast one."""
    _render(render_dxf, tmp_path / "plate.dxf", reproducible=True, projection="polygonal")

    kinds = collections.Counter(entity.dxftype() for entity in _read(tmp_path / "plate.dxf").modelspace())
    assert set(kinds) == {"LINE"}, kinds
    assert kinds["LINE"] > 12, kinds


def test_a_projection_that_is_neither_is_refused_by_name(render_dxf, tmp_path):
    result = render_dxf.process(
        str(tmp_path / "plate.dxf"),
        {"wrapped": _plate(), "shape_kind": "part", "projection": "hidden", "viewport_origin": [0, 0, 100]},
    )
    assert result["success"] is False
    assert "'projection' is one of 'exact', 'polygonal', not 'hidden'" in result["exception"]


def test_the_drawing_says_it_is_in_millimetres(render_dxf, tmp_path):
    """'$INSUNITS' is millimetres, which is what every number in the file is.

    ezdxf declares metres unless told otherwise, and PartCAD's own DXF reader
    honours the declaration: a drawing it rendered, read back as a sketch, would
    otherwise come back a thousand times the size it was drawn.
    """
    _render(render_dxf, tmp_path / "plate.dxf", reproducible=False)

    document = _read(tmp_path / "plate.dxf")
    assert document.header["$INSUNITS"] == 4
    assert document.dxfversion == "AC1024"


def test_its_lines_are_on_the_layer_the_svg_draws_them_on_in_its_colour(render_dxf, tmp_path):
    """A part that states no colour is drawn in goldenrod, on 'Visible', as in an SVG.

    In the drawing as data ('flatten: false', what 'pc design export -t dxf'
    writes), whose hidden edges are on a layer of their own. The picture of it
    is one layer, its lines in the colour they were drawn in.
    """
    _render(render_dxf, tmp_path / "plate.dxf", reproducible=False, flatten=False)

    document = _read(tmp_path / "plate.dxf")
    assert tuple(document.layers.get("Visible").rgb) == (218, 165, 32)
    assert {entity.dxf.layer for entity in document.modelspace()} - {"Hidden"} == {"Visible"}

    _render(render_dxf, tmp_path / "picture.dxf", reproducible=False)
    picture = _read(tmp_path / "picture.dxf")
    assert {entity.dxf.layer for entity in picture.modelspace()} == {"0"}
    assert {tuple(entity.rgb) for entity in picture.modelspace()} == {(218, 165, 32)}


def test_a_layer_colour_is_the_colour_meant(render_dxf, tmp_path):
    """'line_color' hands a channel over half a step above what it means, and the layer gets what it means."""
    drawing = render_dxf.DrawingDXF()
    for channel in range(256):
        name = "L%d" % channel
        drawing.add_layer(name, line_color=render_dxf.render_svg.line_color((channel, 255 - channel, 165)))
        assert tuple(drawing._document.layers.get(name).rgb) == (channel, 255 - channel, 165)


def test_the_timestamp_and_the_guids_are_fixed_only_when_asked(render_dxf, ezdxf_options, tmp_path):
    """ezdxf writes fixed metadata behind one option; it is set when, and only when, the request says so."""
    _render(render_dxf, tmp_path / "fixed.dxf", reproducible=True)
    assert ezdxf_options.write_fixed_meta_data_for_testing is True

    _render(render_dxf, tmp_path / "real.dxf", reproducible=False)
    assert ezdxf_options.write_fixed_meta_data_for_testing is False


def test_a_reproducible_drawing_is_the_same_bytes_twice(render_dxf, tmp_path):
    """The whole point of the flag; within one process, which is what a unit test can show.

    That it holds across processes and machines is the "Examples (PartCAD)" CI
    job's to show, which renders the checked-in drawings again.
    """
    _render(render_dxf, tmp_path / "one.dxf", reproducible=True)
    _render(render_dxf, tmp_path / "two.dxf", reproducible=True)

    assert (tmp_path / "one.dxf").read_bytes() == (tmp_path / "two.dxf").read_bytes()


def test_the_classes_section_is_in_a_settled_order(render_dxf, tmp_path):
    """The order ezdxf would pick comes out of a set, so it is registered sorted before the save."""
    _render(render_dxf, tmp_path / "plate.dxf", reproducible=True)

    names = [entry.dxf.name for entry in _read(tmp_path / "plate.dxf").classes]
    in_use = [name for name in names if name in {"LINE", "CIRCLE", "LAYOUT", "DICTIONARY", "ACDBPLACEHOLDER"}]
    assert in_use == sorted(in_use)


def test_only_measurements_are_rounded(render_dxf, tmp_path):
    """A coordinate is rounded and a negative zero is a zero; a handle that looks like a number is left alone.

    So are the header's settings, and a number already as short as the
    precision: rewriting either would only change how it looks.
    """
    header = "  0\nSECTION\n  2\nHEADER\n  9\n$DIMALTF\n 40\n0.03937007874\n  0\nENDSEC\n"
    entities = "  0\nSECTION\n  2\nENTITIES\n  0\nLINE\n  5\n1E5\n  8\nVisible\n"
    path = tmp_path / "pairs.dxf"
    path.write_text(
        header + entities + " 10\n20.000000000000004\n 20\n-0.0\n 30\n1e+20\n 40\n1e-17\n  0\nENDSEC\n  0\nEOF\n"
    )

    render_dxf.normalize(str(path), 10)

    assert path.read_text() == (
        header + entities + " 10\n20.0\n 20\n0.0\n 30\n1e+20\n 40\n0.0\n  0\nENDSEC\n  0\nEOF\n"
    )


def test_an_overlay_is_a_layer_of_its_own(render_dxf, tmp_path):
    """What is drawn over the object -- here, an annotation -- lands on its own layer, dashed, as in an SVG."""
    # An annotation is a pair of points in the shape's coordinates.
    _render(
        render_dxf,
        tmp_path / "plate.dxf",
        reproducible=True,
        annotations=[[[30, 5, 2.5], [70, 35, 2.5]]],
        # The drawing as data, which keeps its layers: the picture is one.
        flatten=False,
    )

    document = _read(tmp_path / "plate.dxf")
    (line,) = document.modelspace().query('LINE[layer=="Annotations"]')
    assert (line.dxf.start.x, line.dxf.start.y, line.dxf.end.x, line.dxf.end.y) == pytest.approx((30, 5, 70, 35))
    # ISO 128's dash, under the name DXF gives it.
    assert document.layers.get("Annotations").dxf.linetype == "ACAD_ISO02W100"


@pytest.mark.cad
def test_a_layer_every_dxf_has_takes_the_line_type_it_is_asked_for(render_dxf):
    """'0' and 'Defpoints' exist from the start; asked for dashed lines, '0' is dashed, as a layer added afresh is."""
    import build123d as b3d

    drawing = render_dxf.DrawingDXF(flatten=False)
    drawing.add_layer("0", line_type=b3d.LineType.ISO_DASH)
    drawing.add_layer("Fresh", line_type=b3d.LineType.ISO_DASH)

    layers = drawing._document.layers
    assert layers.get("0").dxf.linetype == layers.get("Fresh").dxf.linetype != "Continuous"
