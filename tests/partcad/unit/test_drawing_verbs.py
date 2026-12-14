#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'svg' and 'dxf' are both: docs/design/export-and-render.md, 3.1 and decision 9.

Two types under one name each: '//builtin/render' declares the picture - one
layer of what is seen, the credit line - and, under an 'export:' section of its
own, the data another tool reads back - every layer, the hidden edges, a
sketch's own layers, what the object is. Neither falls back to the other, the
command says which, and one that says none ('pc render', 'pc export', the IDE)
gets the render, as it always did. Specification 4 is the round trip: a sketch
read from a DXF, exported as DXF, read back as a sketch, has the layers it had.
"""

import asyncio
import os
import re
import sys

import pytest

import partcad as pc
from partcad import output

RENDER_DIR = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
WRAPPERS_DIR = os.path.join(os.path.dirname(pc.__file__), "wrappers")
for directory in (WRAPPERS_DIR, RENDER_DIR):
    if directory not in sys.path:
        sys.path.append(directory)


@pytest.fixture(scope="module")
def ctx():
    return pc.init("examples")


# --------------------------------------------------------------------------- #
# Which is which                                                              #
# --------------------------------------------------------------------------- #


def test_both_is_what_the_built_in_packages_declare_in_both_sections(ctx):
    exports = set(output.builtin_formats(ctx, output.EXPORT))
    renders = set(output.builtin_formats(ctx, output.RENDER))
    assert exports & renders == output.BOTH


def test_the_export_of_one_is_declared_beside_its_render_and_by_no_other_package(ctx):
    for name in output.BOTH:
        assert output.builtin_project(ctx, output.EXPORT, name).name == output.BUILTIN_PACKAGES[output.RENDER]
        assert name not in (ctx.get_project(output.BUILTIN_PACKAGES[output.EXPORT]).config_obj.get(output.EXPORT) or {})


@pytest.mark.parametrize("name", sorted(output.BOTH))
def test_the_verb_says_which_and_no_verb_is_the_render(ctx, name):
    assert output.section_of(ctx, name, output.EXPORT) == output.EXPORT
    assert output.section_of(ctx, name, output.RENDER) == output.RENDER
    assert output.section_of(ctx, name) == output.RENDER
    assert output.type_section(ctx, name, (), None, output.EXPORT) == output.EXPORT
    # Never refused for a verb: each verb has one.
    for verb in output.SECTIONS:
        assert output.fixed_section(ctx, name, None, (), verb) == verb


@pytest.mark.parametrize("name", sorted(output.BOTH))
def test_neither_falls_back_to_the_other(name):
    assert output.config_sections(output.EXPORT, name) == (output.EXPORT,)
    assert output.config_sections(output.RENDER, name) == (output.RENDER,)
    # Every other type still does.
    assert output.config_sections(output.EXPORT, "step") == (output.RENDER, output.EXPORT)


def test_the_export_is_data_and_the_render_a_picture(ctx):
    for name in output.BOTH:
        export = output.builtin_formats(ctx, output.EXPORT)[name]
        render = output.builtin_formats(ctx, output.RENDER)[name]
        assert export[output.FLATTEN_KEY] is False and render[output.FLATTEN_KEY] is True
        assert output.option_reads(export[output.READS_KEY]) == frozenset()
        assert output.CREDIT_KEY not in export and render[output.CREDIT_KEY] is True


class _Package:
    def __init__(self, config_obj):
        self.name = "//pkg"
        self.config_obj = config_obj
        self.config_dir = self.path = os.getcwd()


def test_a_packages_render_tuning_does_not_reach_the_export(ctx):
    """'render: svg: precision: 3' tunes the picture; the drawing as data is the export's own."""
    bolt = ctx.get_part("//feature_export:bolt")
    project = _Package({"render": {"svg": {"precision": 3, "reproducible": True}}})

    render, _ = bolt.output_getopts(ctx, "svg", project=project)
    export, _ = bolt.output_getopts(ctx, "svg", project=project, verb=output.EXPORT)

    assert render.section == output.RENDER and render.config["precision"] == 3
    assert export.section == output.EXPORT and export.config["precision"] == 10
    assert export.config[output.FLATTEN_KEY] is False and render.config[output.FLATTEN_KEY] is True


# --------------------------------------------------------------------------- #
# What each one draws                                                         #
# --------------------------------------------------------------------------- #


def _holed_box():
    import build123d as b3d

    return (b3d.Box(40, 20, 10) - b3d.Cylinder(4, 20)).wrapped


EXPORT_REQUEST = {
    output.FLATTEN_KEY: False,
    "shape_name": "box",
    "shape_kind": "part",
    "shape_type": "step",
    "package_name": "//pkg",
    output.SHAPE_PARAMETERS_KEY: {"width": 40},
}


def test_an_svg_render_is_one_layer_of_what_is_seen(tmp_path):
    import render_svg

    path = tmp_path / "box.svg"
    assert render_svg.process(str(path), {"wrapped": _holed_box()})["success"]
    text = path.read_text(encoding="utf-8")
    assert re.findall(r'<g[^>]*\bid="([^"]+)"', text) == [render_svg.FLAT_LAYER]
    assert "<metadata" not in text and "stroke-dasharray" not in text


def test_an_svg_export_has_every_layer_the_hidden_edges_and_what_the_object_is(tmp_path):
    import render_svg

    path = tmp_path / "box.svg"
    assert render_svg.process(str(path), {"wrapped": _holed_box(), **EXPORT_REQUEST})["success"]
    text = path.read_text(encoding="utf-8")
    assert re.findall(r'<g[^>]*\bid="([^"]+)"', text) == ["Visible", render_svg.HIDDEN_LAYER]
    import xml.etree.ElementTree as ElementTree

    metadata = ElementTree.fromstring(re.search(r"<metadata.*?</metadata>", text, re.S).group(0))
    described = metadata.find("{%s}object" % render_svg.METADATA_NAMESPACE).attrib
    assert {key: described[key] for key in ("name", "kind", "type", "package", "units", "parameters")} == {
        "name": "box",
        "kind": "part",
        "type": "step",
        "package": "//pkg",
        "units": "mm",
        "parameters": '{"width": 40}',
    }
    assert float(described["scale"]) > 0
    assert "partcad-credit" not in text


def test_a_dxf_render_is_one_layer_and_its_export_every_layer_and_what_the_object_is(tmp_path):
    import ezdxf
    import render_dxf

    render_path, export_path = str(tmp_path / "render.dxf"), str(tmp_path / "export.dxf")
    assert render_dxf.process(render_path, {"wrapped": _holed_box(), "credit": True})["success"]
    assert render_dxf.process(export_path, {"wrapped": _holed_box(), **EXPORT_REQUEST})["success"]

    rendered = ezdxf.readfile(render_path)
    assert {entity.dxf.layer for entity in rendered.modelspace()} == {"0"}
    assert list(rendered.header.custom_vars) == []

    exported = ezdxf.readfile(export_path)
    assert {entity.dxf.layer for entity in exported.modelspace()} == {"Visible", "Hidden"}
    custom = dict(exported.header.custom_vars)
    assert custom["PARTCAD_NAME"] == "box" and custom["PARTCAD_PACKAGE"] == "//pkg"
    assert custom["PARTCAD_UNITS"] == "mm" and custom["PARTCAD_SCALE"] == "1"
    assert exported.header["$INSUNITS"] == 4


# --------------------------------------------------------------------------- #
# Specification 4                                                             #
# --------------------------------------------------------------------------- #


def _two_layer_sketch(path):
    import ezdxf

    document = ezdxf.new("R2010")
    document.header["$INSUNITS"] = 4
    for name in ("OUTLINE", "BEND"):
        document.layers.add(name)
    space = document.modelspace()
    space.add_lwpolyline([(0, 0), (100, 0), (100, 60), (0, 60)], close=True, dxfattribs={"layer": "OUTLINE"})
    space.add_circle((20, 30), 5, dxfattribs={"layer": "OUTLINE"})
    space.add_line((50, 0), (50, 60), dxfattribs={"layer": "BEND"})
    document.saveas(path)


def _layers(metadata):
    return {entry["layer"]: len(entry["edges"]) for entry in (metadata or {}).get("edge_layers") or []}


@pytest.mark.slow
def test_a_dxf_sketch_exported_and_read_back_has_the_layers_it_had(tmp_path):
    import ezdxf

    _two_layer_sketch(str(tmp_path / "outline.dxf"))
    (tmp_path / "exported").mkdir()
    (tmp_path / "partcad.yaml").write_text(
        "name: //\nsketches:\n  outline:\n    type: dxf\n  again:\n    type: dxf\n    path: exported/outline.dxf\n"
    )
    ctx = pc.init(str(tmp_path))
    outline = ctx.get_sketch("//:outline")
    read = asyncio.run(outline.get_metadata_async(ctx))
    assert set(_layers(read)) == {"OUTLINE", "BEND"}

    exported = str(tmp_path / "exported" / "outline.dxf")
    asyncio.run(outline.render_async(ctx, "dxf", filepath=exported, verb=output.EXPORT))
    document = ezdxf.readfile(exported)
    assert {entity.dxf.layer for entity in document.modelspace()} == {"OUTLINE", "BEND"}

    again = ctx.get_sketch("//:again")
    assert _layers(asyncio.run(again.get_metadata_async(ctx))) == _layers(read)

    # The picture of it is one layer, whatever the sketch had.
    rendered = str(tmp_path / "rendered.dxf")
    asyncio.run(outline.render_async(ctx, "dxf", filepath=rendered))
    assert {entity.dxf.layer for entity in ezdxf.readfile(rendered).modelspace()} == {"0"}
