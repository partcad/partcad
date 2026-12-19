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
command says which, and one that says none ('pc render', the IDE's 2D tab)
gets the render, as it always did; 'pc export', which says none either, gets
the export and no credit line (decided by the owner on 2026-12-15). Specification 4 is the round trip: a sketch
read from a DXF, exported as DXF, read back as a sketch, has the layers it had.
"""

import asyncio
import collections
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
    return pc.Context("examples")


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
def test_under_a_verb_neither_falls_back_to_the_other(name):
    assert output.config_sections(output.EXPORT, name, output.EXPORT, "//pkg") == (output.EXPORT,)
    assert output.config_sections(output.RENDER, name, output.RENDER, "//pkg") == (output.RENDER,)
    # Every other type still does.
    assert output.config_sections(output.EXPORT, "step", output.EXPORT, "//pkg") == (output.RENDER, output.EXPORT)


@pytest.mark.parametrize("name", sorted(output.BOTH))
def test_with_no_verb_a_packages_two_sections_are_layered_as_they_always_were(name):
    """'pc render' and 'pc export' read 'export: svg:' under 'render: svg:', as before 'svg' was an export.

    The built-in package is read in its one section either way: its 'export:'
    entry is the export it declares, not a fallback for its render.
    """
    assert output.config_sections(output.RENDER, name, None, "//pkg") == (output.EXPORT, output.RENDER)
    assert output.config_sections(output.RENDER, name, None, output.BUILTIN_PACKAGES[output.RENDER]) == (output.RENDER,)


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


@pytest.mark.parametrize("name, default", [("svg", None), ("dxf", [0, 0, 100])])
def test_the_export_takes_the_viewpoint_the_render_declares_when_it_says_none(ctx, name, default):
    """An owner's decision (review P9): 'pc export -t svg :box' under 'render: svg: viewport_origin: [0, 0, 100]' is
    the top view, as on devel - the object's declared viewpoint, as a whole, over the built-in export's default; an
    'export:' viewpoint of the package's own is the export's; nothing else of the render crosses."""
    bolt = ctx.get_part("//feature_export:bolt")
    side = {"viewport_origin": [100, 0, 0], "viewport_up": [0, 0, 1], "line_weight": 7, "precision": 3}

    export, _ = bolt.output_getopts(ctx, name, project=_Package({"render": {name: side}}), verb=output.EXPORT)
    assert export.config["viewport_origin"] == [100, 0, 0] and export.config["viewport_up"] == [0, 0, 1]
    assert export.config["line_weight"] == 1.0 and export.config.get("precision") != 3

    # Only the origin declared: the built-in's 'viewport_up' does not stay beside it.
    alone = _Package({"render": {name: {"viewport_origin": [0, -100, 0]}}})
    export, _ = bolt.output_getopts(ctx, name, project=alone, verb=output.EXPORT)
    assert export.config["viewport_origin"] == [0, -100, 0] and "viewport_up" not in export.config

    both = _Package({"render": {name: side}, "export": {name: {"viewport_origin": [0, 100, 0]}}})
    export, _ = bolt.output_getopts(ctx, name, project=both, verb=output.EXPORT)
    assert export.config["viewport_origin"] == [0, 100, 0] and export.config.get("viewport_up") != [0, 0, 1]

    export, _ = bolt.output_getopts(ctx, name, project=_Package({}), verb=output.EXPORT)
    assert export.config.get("viewport_origin") == default


LAYERED = """\
name: //layered
export:
  dxf:
    prefix: data/
    exclude: [parts]
render:
  svg:
    prefix: pictures/
sketches:
  outline:
    type: basic
    rectangle:
      side-x: 120
      side-y: 40
parts:
  plate:
    type: basic
    cuboid: 10
    export:
      svg:
        line_weight: 7.0
"""


@pytest.fixture
def layered(tmp_path):
    """A package that wrote 'export: dxf:' and 'export: svg:' before either was an export."""
    (tmp_path / "partcad.yaml").write_text(LAYERED)
    context = pc.Context(str(tmp_path))
    return context, context.get_project("//")


def test_the_shims_honour_what_a_package_wrote_under_export_for_a_type_that_is_both(layered):
    """At f77899a 'pc render' wrote ./data/outline.dxf and drew the plate at 'line_weight: 7.0'."""
    context, project = layered
    outline = project.get_sketch("outline")
    plate = project.get_part("plate")

    _, path = outline.output_getopts(context, "dxf", project=project)
    impl, _ = plate.output_getopts(context, "svg", project=project)

    assert os.path.relpath(path, project.config_dir) == os.path.join("data", "outline.dxf")
    assert impl.section == output.RENDER and impl.config["line_weight"] == 7.0
    # And 'render:' still wins where both say something: it is read last.
    _, picture = plate.output_getopts(context, "svg", project=project)
    assert os.path.relpath(picture, project.config_dir) == os.path.join("pictures", "plate.svg")


def test_under_a_verb_a_type_that_is_both_is_configured_by_its_own_section_alone(layered):
    context, project = layered
    outline = project.get_sketch("outline")
    plate = project.get_part("plate")

    _, rendered = outline.output_getopts(context, "dxf", project=project, verb=output.RENDER)
    _, exported = outline.output_getopts(context, "dxf", project=project, verb=output.EXPORT)
    picture, _ = plate.output_getopts(context, "svg", project=project, verb=output.RENDER)
    drawing, _ = plate.output_getopts(context, "svg", project=project, verb=output.EXPORT)

    assert os.path.relpath(rendered, project.config_dir) == "outline.dxf"
    assert os.path.relpath(exported, project.config_dir) == os.path.join("data", "outline.dxf")
    assert picture.config["line_weight"] != 7.0
    assert drawing.config["line_weight"] == 7.0


def _selected(project, monkeypatch, **kwargs):
    """What 'Project.render_async' asks each object for: '{name: [file types]}', nothing rendered."""
    asked = {}

    async def record(self, ctx=None, format_name=None, **_kwargs):
        asked.setdefault(self.name, []).extend(format_name if isinstance(format_name, list) else [format_name])

    monkeypatch.setattr(pc.shape.Shape, "render_async", record)
    asyncio.run(project.render_async(**kwargs))
    return {name: sorted(set(formats) & output.BOTH) for name, formats in asked.items()}


def test_with_no_verb_an_exclude_written_under_export_still_holds(layered, monkeypatch):
    """'export: dxf: {exclude: [parts]}' kept 'pc render -t dxf' off the plate before, and does now."""
    _, project = layered

    assert "plate" not in _selected(project, monkeypatch, format="dxf")
    assert _selected(project, monkeypatch, format="dxf")["outline"] == ["dxf"]


def test_an_exclude_under_one_verbs_section_says_nothing_about_the_other(layered, monkeypatch):
    """'export: dxf: {exclude: [parts]}' is the export's: 'pc design render -t dxf' writes the plate."""
    _, project = layered

    assert _selected(project, monkeypatch, format="dxf", verb=output.RENDER)["plate"] == ["dxf"]
    assert "plate" not in _selected(project, monkeypatch, format="dxf", verb=output.EXPORT)


def test_a_render_exclusion_does_not_refuse_the_export_of_a_part(ctx, monkeypatch):
    """examples/feature_render says 'render: dxf: {exclude: [parts]}': 'pc design export -t dxf :cube' writes it."""
    project = ctx.get_project("//feature_render")

    assert _selected(project, monkeypatch, parts=["cube"], format="dxf", verb=output.EXPORT) == {"cube": ["dxf"]}
    assert _selected(project, monkeypatch, parts=["cube"], format="dxf", verb=output.RENDER) == {}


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
    ctx = pc.Context(str(tmp_path))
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


# --------------------------------------------------------------------------- #
# What the export says of the object, and of a sketch moved                    #
# --------------------------------------------------------------------------- #


def test_the_export_says_the_values_the_object_was_built_with_and_the_render_says_nothing(ctx):
    """'cube;width=33' is described as 33 wide, not as the 10 its declaration defaults to."""
    cube = ctx.get_part("//produce_part_cadquery_primitive:cube", params={"width": 33.0})

    export, _ = cube.output_getopts(ctx, "svg", verb=output.EXPORT)
    render, _ = cube.output_getopts(ctx, "svg", verb=output.RENDER)
    described = asyncio.run(cube._output_request(ctx, None, export, {}))
    pictured = asyncio.run(cube._output_request(ctx, None, render, {}))

    assert described[output.SHAPE_PARAMETERS_KEY] == {"width": 33.0, "length": 10.0, "height": 10.0}
    assert output.SHAPE_PARAMETERS_KEY not in pictured


def test_the_core_and_the_sandbox_name_the_layers_one_key():
    import edge_layers

    from partcad import shape_envelope

    assert shape_envelope.METADATA_EDGE_LAYERS == edge_layers.KEY


def test_the_layered_edges_move_with_the_sketch_and_the_layers_do_not():
    """An offset or a scale moves the edges an export of the sketch finds their layers by."""
    from partcad import shape_envelope

    edge = [[5.0, 0.0, 0.0], [0.0, 0.0, 0.0], [10.0, 0.0, 0.0]]
    metadata = {shape_envelope.METADATA_EDGE_LAYERS: [{"layer": "BEND", "edges": [edge]}]}

    moved = shape_envelope.moved_annotations(metadata, lambda point: [2 * axis + 1 for axis in point])

    (entry,) = moved[shape_envelope.METADATA_EDGE_LAYERS]
    assert entry["layer"] == "BEND"
    assert entry["edges"] == [[[11.0, 1.0, 1.0], [1.0, 1.0, 1.0], [21.0, 1.0, 1.0]]]
    assert metadata[shape_envelope.METADATA_EDGE_LAYERS][0]["edges"] == [edge]


@pytest.mark.slow
def test_a_run_of_the_export_verb_writes_a_dxf_sketch_on_its_layers_moved_or_not(tmp_path):
    """Specification 4 at the level a command reaches: 'Project.render_async(verb=export)', as 'pc design export' asks it.

    And of the same sketch declared again scaled and moved: its edges moved
    with it, so each is still found on the layer it was drawn on.
    """
    import ezdxf

    _two_layer_sketch(str(tmp_path / "outline.dxf"))
    (tmp_path / "partcad.yaml").write_text(
        "name: //\nsketches:\n  outline:\n    type: dxf\n"
        "  moved:\n    type: dxf\n    path: outline.dxf\n    scale: 2\n    offset: [[5, 5, 0], [0, 0, 1], 0]\n"
    )
    ctx = pc.Context(str(tmp_path))
    project = ctx.get_project("//")
    written = tmp_path / "written"
    written.mkdir()

    asyncio.run(
        project.render_async(sketches=["outline", "moved"], format="dxf", output_dir=str(written), verb="export")
    )

    for name in ("outline", "moved"):
        document = ezdxf.readfile(str(written / ("%s.dxf" % name)))
        entities = collections.Counter(entity.dxf.layer for entity in document.modelspace())
        assert set(entities) == {"OUTLINE", "BEND"}, (name, entities)
        assert entities["BEND"] == 1


# --------------------------------------------------------------------------- #
# What 'pc export' writes: decided by the owner on 2026-12-15                  #
# --------------------------------------------------------------------------- #
#
# "'pc export' (for DXF and SVG included) must not add any 'rendered by'. Only
# 'pc render' can if not forbidden explicitly." So 'pc export' - and the
# daemon's 'export.part|assembly|scene', the IDE Explorer's "Export to SVG" -
# asks every object with 'as_export': an svg or a dxf is the export, what
# 'pc design export' writes, and no file carries the credit line, a png
# included. Where each file goes and which objects are written stay what the
# shim did at f77899a: a package's 'prefix' and 'exclude' under either section.

CREDITED = """\
name: //credited
render:
  dxf:
    credit: true
    flatten: true
    prefix: drawings/
    precision: 3
  svg:
    credit: true
"""


def test_pc_export_puts_a_type_that_is_both_where_the_shim_always_did_and_writes_the_export(layered):
    """Defect 4's package: './data/outline.dxf' and './pictures/plate.svg', each the export, not the picture."""
    context, project = layered
    outline = project.get_sketch("outline")
    plate = project.get_part("plate")

    dxf, dxf_path = outline.output_getopts(context, "dxf", project=project, verb=output.EXPORT, placed_as_before=True)
    svg, svg_path = plate.output_getopts(context, "svg", project=project, verb=output.EXPORT, placed_as_before=True)

    assert os.path.relpath(dxf_path, project.config_dir) == os.path.join("data", "outline.dxf")
    assert os.path.relpath(svg_path, project.config_dir) == os.path.join("pictures", "plate.svg")
    for impl in (dxf, svg):
        assert impl.section == output.EXPORT and impl.config[output.FLATTEN_KEY] is False and not impl.credit
    # The object's own 'export: svg:' is the export's, as it is for 'pc design export'.
    assert svg.config["line_weight"] == 7.0


def test_nothing_of_a_render_section_but_where_it_puts_the_file_reaches_what_pc_export_writes(tmp_path):
    """'render: dxf: {credit: true, flatten: true, precision: 3}' is the picture's; its 'prefix' is still honoured."""
    (tmp_path / "partcad.yaml").write_text(CREDITED + "parts:\n  plate:\n    type: basic\n    cuboid: 10\n")
    context = pc.Context(str(tmp_path))
    project = context.get_project("//")
    plate = project.get_part("plate")

    impl, path = plate.output_getopts(context, "dxf", project=project, verb=output.EXPORT, placed_as_before=True)
    exported, _ = plate.output_getopts(context, "dxf", project=project, verb=output.EXPORT)

    assert os.path.relpath(path, project.config_dir) == os.path.join("drawings", "plate.dxf")
    assert impl.config == {**exported.config, "prefix": "drawings/"}
    assert impl.config[output.FLATTEN_KEY] is False and not impl.credit
    assert impl.config.get("precision") != 3


LAST_SAID = """\
name: //
export:
  output_dir: data
  dxf:
    prefix: exported/
render:
  output_dir: drawings
  dxf:
    prefix: ""
parts:
  plate:
    type: basic
    cuboid: 10
"""


def test_where_pc_export_puts_a_file_is_what_the_package_said_last_as_the_shim_always_read_it(tmp_path, monkeypatch):
    """'render:' read over 'export:', each section's 'output_dir' and each type's 'prefix', an empty one included."""
    (tmp_path / "partcad.yaml").write_text(LAST_SAID)
    monkeypatch.chdir(tmp_path)
    context = pc.Context(str(tmp_path))
    project = context.get_project("//")
    plate = project.get_part("plate")

    _, shim = plate.output_getopts(context, "dxf", project=project)
    _, exported = plate.output_getopts(context, "dxf", project=project, verb=output.EXPORT, placed_as_before=True)
    _, designed = plate.output_getopts(context, "dxf", project=project, verb=output.EXPORT)

    assert os.path.relpath(shim, tmp_path) == os.path.join("drawings", "plate.dxf")
    assert exported == shim
    assert os.path.relpath(designed, tmp_path) == os.path.join("data", "exported", "plate.dxf")


def _asked(shape, context, monkeypatch, format_name, **kwargs):
    """What 'Shape.render_async' asks of each file type: '{type: (verb, credit, placed as before)}', nothing drawn."""
    asked = {}

    async def wrapped(self, ctx):
        return object()

    async def record(self, ctx, obj, fmt, project, filepath, options_project, output_dir, options, **named):
        asked[fmt] = (named.get("verb"), options.get(output.CREDIT_KEY, "unsaid"), named.get("placed_as_before"))
        return {}

    monkeypatch.setattr(pc.shape.Shape, "get_wrapped", wrapped)
    monkeypatch.setattr(pc.shape.Shape, "_render_one_async", record)
    asyncio.run(shape.render_async(context, format_name, **kwargs))
    return asked


def test_pc_export_asks_for_each_type_as_the_objects_data_and_none_with_the_credit_line(tmp_path, monkeypatch):
    (tmp_path / "partcad.yaml").write_text(CREDITED + "parts:\n  plate:\n    type: basic\n    cuboid: 10\n")
    context = pc.Context(str(tmp_path))
    plate = context.get_project("//").get_part("plate")
    types = ["svg", "dxf", "png", "step"]

    exported = _asked(plate, context, monkeypatch, types, as_export=True)
    rendered = _asked(plate, context, monkeypatch, types)

    assert exported == {
        "svg": (output.EXPORT, False, True),
        "dxf": (output.EXPORT, False, True),
        "png": (None, False, True),
        "step": (None, False, True),
    }
    # 'pc render' asks as it always did: the render of each, the credit as configured.
    assert rendered == {name: (None, "unsaid", False) for name in types}


def test_pc_export_says_no_credit_whatever_its_caller_asked(tmp_path, monkeypatch):
    (tmp_path / "partcad.yaml").write_text("name: //\nparts:\n  plate:\n    type: basic\n    cuboid: 10\n")
    context = pc.Context(str(tmp_path))
    plate = context.get_project("//").get_part("plate")

    asked = _asked(plate, context, monkeypatch, "png", as_export=True, **{output.CREDIT_KEY: True})

    assert asked == {"png": (None, False, True)}


def test_pc_export_writes_the_objects_the_shim_always_wrote(layered, monkeypatch):
    """'export: dxf: {exclude: [parts]}' keeps 'pc export -t dxf' off the plate, as it keeps 'pc render' off it."""
    _, project = layered
    asked = []

    async def record(self, ctx=None, format_name=None, **kwargs):
        asked.append((self.name, list(format_name), kwargs.get("as_export")))

    monkeypatch.setattr(pc.shape.Shape, "render_async", record)
    asyncio.run(project.render_async(format="dxf", as_export=True))

    assert asked == [("outline", ["dxf"], True)]


def _modelspace(path):
    """A DXF's drawing, entity for entity: type, layer and every point, in the order written."""
    import ezdxf

    entities = []
    for entity in ezdxf.readfile(path).modelspace():
        points = []
        if entity.dxftype() == "LINE":
            points = [entity.dxf.start, entity.dxf.end]
        elif entity.dxftype() == "LWPOLYLINE":
            points = list(entity.get_points("xy"))
        elif entity.dxftype() in ("CIRCLE", "ARC"):
            points = [entity.dxf.center, (entity.dxf.radius,)]
        elif entity.dxftype() == "SPLINE":
            points = list(entity.control_points)
        entities.append((entity.dxftype(), entity.dxf.layer, [tuple(round(v, 6) for v in p) for p in points]))
    return entities


def _custom(path):
    import ezdxf

    return dict(ezdxf.readfile(path).header.custom_vars)


@pytest.mark.slow
def test_pc_export_of_svg_and_dxf_is_what_pc_design_export_writes_and_pc_render_draws_the_credit(tmp_path):
    """A part and a layered sketch, in a package whose 'render:' asks for the credit line by name.

    'pc export' writes each entity for entity as 'pc design export' does - every
    layer, the part's hidden edges on a 'Hidden' layer of their own, what the
    object is - with no credit; 'pc render' of the same draws the line.
    """
    _two_layer_sketch(str(tmp_path / "outline.dxf"))
    (tmp_path / "partcad.yaml").write_text(
        "name: //\nrender:\n  dxf:\n    credit: true\n  svg:\n    credit: true\n"
        "sketches:\n  outline:\n    type: dxf\n"
        "parts:\n  plate:\n    type: basic\n    cuboid: 10\n"
    )
    ctx = pc.Context(str(tmp_path))
    project = ctx.get_project("//")
    runs = {"export": {"as_export": True}, "design": {"verb": output.EXPORT}, "render": {}}
    for run, how in runs.items():
        (tmp_path / run).mkdir()
        for format_name in ("dxf", "svg"):
            asyncio.run(
                project.render_async(
                    sketches=["outline"], parts=["plate"], format=format_name, output_dir=str(tmp_path / run), **how
                )
            )

    for name in ("outline", "plate"):
        exported, designed, rendered = (str(tmp_path / run / ("%s.dxf" % name)) for run in runs)
        assert _modelspace(exported) == _modelspace(designed)
        assert _custom(exported) == _custom(designed) and _custom(exported)["PARTCAD_NAME"] == name
        assert not any(kind == "LWPOLYLINE" for kind, _, _ in _modelspace(exported))
        assert any(kind == "LWPOLYLINE" for kind, _, _ in _modelspace(rendered))

        exported, designed, rendered = (
            (tmp_path / run / ("%s.svg" % name)).read_text(encoding="utf-8") for run in runs
        )
        assert exported == designed
        assert "partcad-object" in exported and "partcad-credit" not in exported
        assert 'id="partcad-credit"' in rendered

    plate_layers = {layer for _, layer, _ in _modelspace(str(tmp_path / "export" / "plate.dxf"))}
    assert plate_layers == {"Visible", "Hidden"}
    sketch_layers = {layer for _, layer, _ in _modelspace(str(tmp_path / "export" / "outline.dxf"))}
    assert sketch_layers == {"OUTLINE", "BEND"}


@pytest.mark.slow
def test_pc_export_of_a_png_has_no_pixel_of_the_credit_line_and_pc_render_s_has_it(tmp_path):
    from PIL import Image

    (tmp_path / "partcad.yaml").write_text(
        "name: //\nrender:\n  png:\n    credit: true\nparts:\n  plate:\n    type: basic\n    cuboid: 10\n"
    )
    ctx = pc.Context(str(tmp_path))
    project = ctx.get_project("//")
    plate = project.get_part("plate")
    exported, plain, rendered = (str(tmp_path / ("%s.png" % name)) for name in ("exported", "plain", "rendered"))

    asyncio.run(plate.render_async(ctx, "png", project=project, filepath=exported, as_export=True))
    asyncio.run(plate.render_async(ctx, "png", project=project, filepath=plain, **{output.CREDIT_KEY: False}))
    asyncio.run(plate.render_async(ctx, "png", project=project, filepath=rendered))

    def pixels(path):
        with Image.open(path) as image:
            return list(image.convert("RGBA").getdata())

    assert pixels(exported) == pixels(plain)
    assert pixels(exported) != pixels(rendered)


@pytest.mark.slow
def test_defect_4_s_names_and_places_hold_for_both_shims(tmp_path):
    """'pc render -t dxf' and 'pc export -t dxf' of the defect-4 package both write './data/outline.dxf'.

    The one the picture, the other the export; and neither writes the plate,
    which 'export: dxf: {exclude: [parts]}' keeps off it.
    """
    import ezdxf

    (tmp_path / "render").mkdir()
    (tmp_path / "export").mkdir()
    for run, how in (("render", {}), ("export", {"as_export": True})):
        (tmp_path / run / "partcad.yaml").write_text(LAYERED)
        project = pc.Context(str(tmp_path / run)).get_project("//")
        asyncio.run(project.render_async(format="dxf", **how))
        written = sorted(
            os.path.relpath(os.path.join(where, name), tmp_path / run)
            for where, _, names in os.walk(tmp_path / run)
            for name in names
            if name.endswith(".dxf")
        )
        assert written == [os.path.join("data", "outline.dxf")], (run, written)

    def layers(run):
        return {
            entity.dxf.layer for entity in ezdxf.readfile(str(tmp_path / run / "data" / "outline.dxf")).modelspace()
        }

    assert layers("render") == {"0"}
    assert "0" not in layers("export") and layers("export")
