#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A drawing written to be read back is the export: docs/design/export-and-render.md, 3.1 and specification 4.

Every path that writes an SVG or a DXF of an object in order to read it back, or
as the object's own data, asks for the export - every layer, at the object's
size, and no credit line - and never the render, which is a picture: its "Rendered
by PartCAD" read back would be geometry. `pc adhoc convert sketch` is one such
path; `pc ide open` is two of them, a sketch converted for the application and
the edit converted back over its source. These run them for real, in the sandbox.
"""

import asyncio
import collections
import os
import shutil
import xml.etree.ElementTree as ET

import pytest

import partcad as pc
from partcad.adhoc.convert import convert_sketch_file

pytestmark = pytest.mark.slow

EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "..", "..", "examples")
PANEL = os.path.join(EXAMPLES, "produce_part_sheet_metal", "panel.dxf")


def _entities(path):
    import ezdxf

    return collections.Counter((entity.dxftype(), entity.dxf.layer) for entity in ezdxf.readfile(path).modelspace())


def _extents(path):
    import ezdxf
    from ezdxf import bbox

    box = bbox.extents(ezdxf.readfile(path).modelspace())
    return round(box.size.x, 3), round(box.size.y, 3)


def _custom_vars(path):
    import ezdxf

    return {name for name, _ in ezdxf.readfile(path).header.custom_vars}


def test_a_layered_dxf_converted_and_converted_again_keeps_its_layers_and_gains_nothing(tmp_path):
    """'pc adhoc convert sketch panel.dxf out.dxf', twice: OUTLINE, BEND_UP, BEND_DOWN each time, and nothing more.

    The render it used to write put everything on layer '0' and added the
    credit line as 28 polylines, which the next conversion read as 26 wires of
    a sketch that bound no face.
    """
    source = str(tmp_path / "panel.dxf")
    shutil.copyfile(PANEL, source)
    once, twice = str(tmp_path / "once.dxf"), str(tmp_path / "twice.dxf")

    convert_sketch_file(source, "dxf", once, "dxf")
    convert_sketch_file(once, "dxf", twice, "dxf")

    layers = {"OUTLINE", "BEND_UP", "BEND_DOWN"}
    assert {layer for _, layer in _entities(once)} == layers
    assert _entities(twice) == _entities(once)
    assert not any(kind == "LWPOLYLINE" for kind, _ in _entities(once))
    # At the object's size, and saying what it is.
    assert _extents(once) == _extents(source)
    assert any(name.startswith("PARTCAD_") for name in _custom_vars(once))


def _drawn_on_the_layers_every_dxf_has(path):
    import ezdxf

    document = ezdxf.new("R2010")
    document.header["$INSUNITS"] = 4
    document.layers.add("BEND")
    space = document.modelspace()
    space.add_lwpolyline([(0, 0), (80, 0), (80, 30), (0, 30)], close=True, dxfattribs={"layer": "0"})
    space.add_line((40, 0), (40, 30), dxfattribs={"layer": "BEND"})
    space.add_line((20, 0), (20, 30), dxfattribs={"layer": "Defpoints"})
    document.saveas(path)


def test_a_sketch_drawn_on_layer_0_and_defpoints_is_exported_on_them(tmp_path):
    """'LAYER '0' already exists!': the two layers a DXF has from the start are the sketch's too."""
    source, exported = str(tmp_path / "plate.dxf"), str(tmp_path / "exported.dxf")
    _drawn_on_the_layers_every_dxf_has(source)

    convert_sketch_file(source, "dxf", exported, "dxf")

    assert {layer for _, layer in _entities(exported)} == {"0", "BEND", "Defpoints"}


def _weighed(path):
    import ezdxf

    document = ezdxf.new("R2010")
    document.header["$INSUNITS"] = 4
    space = document.modelspace()
    space.add_lwpolyline([(0, 0), (60, 0), (60, 20), (0, 20)], close=True, dxfattribs={"lineweight": 50})
    space.add_circle((30, 10), 4)
    document.saveas(path)


def test_a_dxf_with_line_weights_converted_to_svg_keeps_them_at_its_size(tmp_path):
    """The weights a drawing states are the export's to keep ('data-partcad-line-weight'); the render shows them."""
    source, converted = str(tmp_path / "slot.dxf"), str(tmp_path / "slot.svg")
    _weighed(source)

    convert_sketch_file(source, "dxf", converted, "svg")

    root = ET.parse(converted).getroot()
    stated = {group.get("data-partcad-line-weight") for group in root.iter("{http://www.w3.org/2000/svg}g")}
    assert "0.5" in stated
    # 60 mm across, and half a line beyond the drawing on either side.
    assert 60 <= float(root.get("width")[: -len("mm")]) <= 61
    assert "partcad-credit" not in open(converted, encoding="utf-8").read()


SVG_SKETCH = """<?xml version="1.0" encoding="utf-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="120mm" height="40mm" viewBox="0 0 120 40">
  <rect x="0" y="0" width="120" height="40" fill="none" stroke="black" stroke-width="0.5"/>
  <circle cx="30" cy="20" r="6" fill="none" stroke="black" stroke-width="0.5"/>
  <circle cx="90" cy="20" r="6" fill="none" stroke="black" stroke-width="0.5"/>
</svg>
"""

# The same plate drawn about the origin of its file, on a page that starts at
# (-60, -20): read from its page it is where the one above is, and read in its
# own coordinates it straddles both axes.
SVG_SKETCH_ABOUT_THE_ORIGIN = """<?xml version="1.0" encoding="utf-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="120mm" height="40mm" viewBox="-60 -20 120 40">
  <rect x="-60" y="-20" width="120" height="40" fill="none" stroke="black" stroke-width="0.5"/>
  <circle cx="-30" cy="0" r="6" fill="none" stroke="black" stroke-width="0.5"/>
  <circle cx="30" cy="0" r="6" fill="none" stroke="black" stroke-width="0.5"/>
</svg>
"""


def _sketch_of(directory, name, path, origin=None):
    """The sketch PartCAD reads 'path' as, declared with 'origin': '(edges, (xmin, ymin, xmax, ymax))'."""
    os.makedirs(directory, exist_ok=True)
    declared = "    origin: %s\n" % origin if origin else ""
    with open(os.path.join(directory, "partcad.yaml"), "w") as f:
        f.write("name: //\nsketches:\n  %s:\n    type: svg\n    path: %s\n%s" % (name, os.path.abspath(path), declared))
    ctx = pc.Context(directory)
    shape = asyncio.run(ctx.get_sketch("//:" + name).get_build123d(ctx))
    box = shape.bounding_box()
    return len(shape.edges()), (box.min.X, box.min.Y, box.max.X, box.max.Y)


def _same(read, expected, tolerance=1e-6):
    return read[0] == expected[0] and all(abs(a - b) <= tolerance for a, b in zip(read[1], expected[1]))


def _round_trip(tmp_path, source, origin):
    """What 'pc ide open' does to an SVG sketch opened in an application that reads DXF, with no edit made.

    It converts the sketch for the application, with the 'origin' its
    declaration names ('pc ide open --origin', which the editor extension
    passes), and when the application closes converts the copy back over the
    source - both through 'adhoc.convert', which runs 'convert_sketch_file'.
    """
    from partcad_client import external

    def transcode(source, source_type, target, target_type, kind="part"):
        assert kind == "sketch"
        # As 'pc ide open' sends it: for the SVG the declaration is about.
        convert_sketch_file(source, source_type, target, target_type, origin=origin if source_type == "svg" else None)

    copy = str(tmp_path / "plate.dxf")
    transcode(str(source), "svg", copy, "dxf", "sketch")
    result = external.OpenResult(tool="cadcraft", method="native", path=copy, command=[], detail="")
    external._bring_back(None, result, str(source), copy, "dxf", "svg", "sketch", transcode, lambda said: None)
    assert result.written_back == str(source)


@pytest.mark.cad
@pytest.mark.parametrize("drawn", [SVG_SKETCH, SVG_SKETCH_ABOUT_THE_ORIGIN], ids=["positive", "about-the-origin"])
@pytest.mark.parametrize("origin", [None, "page", "drawing"])
def test_the_ide_open_conversions_leave_a_sketch_where_it_was_and_what_it_was(tmp_path, drawn, origin):
    """Unedited, the round trip leaves the sketch where it was, its size and its edges, to a millionth of a millimetre.

    It moved by half a line's width every time: the source was written over
    with the export, whose page is laid half a line beyond the drawing, and
    read again from that page. The export now says it is the object at its own
    coordinates, and a drawing that says so is read there.
    """
    source = tmp_path / "plate.svg"
    source.write_text(drawn, encoding="utf-8")
    before = _sketch_of(str(tmp_path / "before"), "plate", str(source), origin)

    _round_trip(tmp_path, source, origin)

    assert "partcad-credit" not in source.read_text(encoding="utf-8")
    after = _sketch_of(str(tmp_path / "after"), "plate", str(source), origin)
    assert _same(after, before), (before, after)


@pytest.mark.cad
def test_ten_round_trips_end_where_one_did(tmp_path):
    """Nothing drifts: the reader's millimetre is exact, and nothing moves the sketch, so ten trips are one."""
    source = tmp_path / "plate.svg"
    source.write_text(SVG_SKETCH_ABOUT_THE_ORIGIN, encoding="utf-8")
    before = _sketch_of(str(tmp_path / "before"), "plate", str(source))

    trips = []
    for trip in range(10):
        _round_trip(tmp_path, source, None)
        trips.append(_sketch_of(str(tmp_path / ("after-%d" % trip)), "plate", str(source)))

    assert all(_same(read, before, 1e-9) for read in trips), trips


@pytest.mark.cad
def test_a_millimetre_in_an_svg_is_read_as_exactly_one(tmp_path):
    """'width="120mm"' over 'viewBox="0 0 120 40"' is 120 wide: it read as 120.0000648 (svgelements' 0.0393701 in/mm)."""
    source = tmp_path / "plate.svg"
    source.write_text(SVG_SKETCH, encoding="utf-8")

    edges, (xmin, ymin, xmax, ymax) = _sketch_of(str(tmp_path / "read"), "plate", str(source))

    assert abs((xmax - xmin) - 120.0) < 1e-9 and abs((ymax - ymin) - 40.0) < 1e-9


def test_the_export_and_the_reader_name_the_frame_alike(monkeypatch):
    from partcad import output

    monkeypatch.syspath_prepend(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
    monkeypatch.syspath_prepend(output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]])
    import render_svg
    import svg_reading

    assert (render_svg.METADATA_NAMESPACE, render_svg.ORIGIN_ATTRIBUTE) == (
        svg_reading.METADATA_NAMESPACE,
        svg_reading.ORIGIN_ATTRIBUTE,
    )


# --- Layer names a DXF does not allow (the review of the stage-2 fixes, F6) ----------

ODD_NAMES = ["a<b>c", "x/y\\z", 'q"r:s;t', "u?v*w|x=y`z"]


def _odd(path):
    """A sketch whose layers are named as a DXF may not name them, and one nameless: ezdxf reads such a file."""
    import ezdxf

    document = ezdxf.new("R2010")
    document.header["$INSUNITS"] = 4
    stand_ins = ["LAYERONE", "LAYERTWO", "LAYERTRE", "LAYERFOR", "NAMELESS"]
    for name in stand_ins[:4]:
        document.layers.add(name)
    space = document.modelspace()
    space.add_lwpolyline([(0, 0), (80, 0), (80, 30), (0, 30)], close=True, dxfattribs={"layer": "LAYERONE"})
    for x, layer in ((20, "LAYERTWO"), (40, "LAYERTRE"), (60, "LAYERFOR"), (70, "NAMELESS")):
        space.add_line((x, 0), (x, 30), dxfattribs={"layer": layer})
    document.saveas(path)
    text = open(path, encoding="utf-8").read()
    for stand_in, name in zip(stand_ins, ODD_NAMES + [""]):
        text = text.replace(stand_in, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


@pytest.mark.cad
def test_a_sketch_on_layers_a_dxf_cannot_name_converts_with_each_written_as_it_can_and_said(tmp_path, caplog):
    """It failed: "Invalid value a<b>c for attribute ...", after "Conversion complete" had been logged."""
    import logging

    import ezdxf

    source, converted = str(tmp_path / "odd.dxf"), str(tmp_path / "out.dxf")
    _odd(source)

    with caplog.at_level(logging.WARNING):
        convert_sketch_file(source, "dxf", converted, "dxf")

    document = ezdxf.readfile(converted)
    on = {entity.dxf.layer for entity in document.modelspace()}
    assert on == {"a_b_c", "x_y_z", "q_r_s_t", "u_v_w_x_y_z", "0"}
    # No nameless entry in the layer table: what was on it is on '0'.
    assert "" not in {layer.dxf.name for layer in document.layers}
    for name, written in zip(ODD_NAMES, ["a_b_c", "x_y_z", "q_r_s_t", "u_v_w_x_y_z"]):
        assert any("'%s' is written as '%s'" % (name, written) in record.getMessage() for record in caplog.records)


@pytest.mark.cad
def test_the_svg_of_such_a_sketch_keeps_the_names_the_drawing_gave_its_layers(tmp_path):
    source, converted = str(tmp_path / "odd.dxf"), str(tmp_path / "out.svg")
    _odd(source)

    convert_sketch_file(source, "dxf", converted, "svg")

    ids = {group.get("id") for group in ET.parse(converted).getroot().iter("{http://www.w3.org/2000/svg}g")}
    assert set(ODD_NAMES) <= ids


@pytest.mark.cad
def test_two_names_that_come_out_the_same_are_kept_apart(monkeypatch):
    from partcad import output

    monkeypatch.syspath_prepend(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
    monkeypatch.syspath_prepend(output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]])
    import render_dxf

    drawing = render_dxf.DrawingDXF(flatten=False)
    assert [drawing.layer_name(name) for name in ("a<b", "a>b", "a_b", "OUTLINE", "a<b", "")] == [
        "a_b",
        "a_b-2",
        "a_b-3",
        "OUTLINE",
        "a_b",
        "0",
    ]
    assert len(drawing.warnings) == 3


@pytest.mark.cad
def test_a_conversion_that_wrote_nothing_is_a_failure_not_complete(tmp_path, monkeypatch):
    """Over an existing file - the source 'pc ide open' writes an edit back over - nothing written is no conversion."""
    from partcad.sketch import Sketch

    source, converted = str(tmp_path / "odd.dxf"), str(tmp_path / "out.dxf")
    _odd(source)
    shutil.copyfile(source, converted)
    monkeypatch.setattr(Sketch, "render", lambda self, *args, **kwargs: None)

    with pytest.raises(RuntimeError, match="no dxf file was written"):
        convert_sketch_file(source, "dxf", converted, "dxf")
