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


def _sketch_of(directory, name, path):
    """The sketch PartCAD reads 'path' as: '(edges, (width, height))'."""
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, "partcad.yaml"), "w") as f:
        f.write("name: //\nsketches:\n  %s:\n    type: svg\n    path: %s\n" % (name, os.path.abspath(path)))
    ctx = pc.init(directory)
    shape = asyncio.run(ctx.get_sketch("//:" + name).get_build123d(ctx))
    box = shape.bounding_box()
    return len(shape.edges()), (round(box.size.X, 3), round(box.size.Y, 3))


@pytest.mark.cad
def test_the_ide_open_conversions_leave_a_sketchs_source_as_it_was(tmp_path):
    """An SVG sketch opened in an application that reads DXF, and the edit written back over it.

    'pc ide open' converts the sketch for the application and, when the
    application closes, converts the copy back over the source - both through
    'adhoc.convert', which runs 'convert_sketch_file'. Unedited, that round
    trip must leave the sketch what it was: its size, its edges, no letters.
    """
    from partcad_client import external

    source = tmp_path / "plate.svg"
    source.write_text(SVG_SKETCH, encoding="utf-8")
    before = _sketch_of(str(tmp_path / "before"), "plate", str(source))

    def transcode(source, source_type, target, target_type, kind="part"):
        # What 'pc ide open' asks the daemon for ('adhoc.convert', kind sketch).
        assert kind == "sketch"
        convert_sketch_file(source, source_type, target, target_type)

    copy = str(tmp_path / "plate.dxf")
    transcode(str(source), "svg", copy, "dxf", "sketch")
    result = external.OpenResult(tool="cadcraft", method="native", path=copy, command=[], detail="")
    external._bring_back(None, result, str(source), copy, "dxf", "svg", "sketch", transcode, lambda said: None)

    assert result.written_back == str(source)
    assert "partcad-credit" not in source.read_text(encoding="utf-8")
    assert _sketch_of(str(tmp_path / "after"), "plate", str(source)) == before
