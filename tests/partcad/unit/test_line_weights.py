#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Line weights: read from a DXF, carried beside a sketch's geometry, drawn again.

A DXF states how heavy each line is plotted -- per entity, or per layer for the
entities that say 'BYLAYER' -- and a sketch is faces and edges, which have
nowhere to keep it. So the reader records, in the sketch's metadata, which edges
are drawn at which weight ('wrappers/line_weights.py'), and the renderers draw
them at it again: a DXF as each layer's line weight, an SVG as the stroke width
with the weight marked on the layer, which is what reading that SVG back reads.

These run the pieces in this process with the real kernel: the bookkeeping, what
is read off a drawing, how the core moves it with the sketch, and the two
renderers. The trip through the sandbox -- a DXF converted to an SVG and back --
is 'test_convert_sketch.py''s.
"""

import importlib.util
import os
import sys
import xml.etree.ElementTree as ElementTree

import ezdxf
import pytest

import partcad as pc
from partcad import output, shape_envelope

RENDER_DIR = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
WRAPPERS_DIR = os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "wrappers")
sys.path.append(WRAPPERS_DIR)
import dxf_drawing  # noqa: E402
import dxf_metadata  # noqa: E402
import line_weights  # noqa: E402


@pytest.fixture(scope="module")
def renderers():
    """'render_svg.py' and 'render_dxf.py', imported as the sandbox imports them."""
    saved_path = list(sys.path)
    saved_modules = {name: sys.modules.get(name) for name in ("render_svg", "render_dxf")}
    sys.path.append(RENDER_DIR)
    try:
        modules = {}
        for name in ("render_svg", "render_dxf"):
            spec = importlib.util.spec_from_file_location(name, os.path.join(RENDER_DIR, name + ".py"))
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            modules[name] = module
        yield modules
    finally:
        sys.path[:] = saved_path
        for name, saved in saved_modules.items():
            if saved is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = saved


def _line(start, end):
    import build123d as bd

    return bd.Edge.make_line(start, end).wrapped


def _plate():
    """A plate with a hole, and a line across it that bounds nothing: '(shape, outline, hole, line)'."""
    import build123d as bd

    outline = bd.Rectangle(60, 40, align=bd.Align.MIN)
    hole = bd.Pos(20, 20) * bd.Circle(6)
    face = (outline - hole).faces()[0]
    line = bd.Edge.make_line((35, 5), (55, 35))
    shape = bd.Compound([face, line])
    hole_edges = [edge.wrapped for edge in face.edges() if edge.geom_type.name == "CIRCLE"]
    outline_edges = [edge.wrapped for edge in face.edges() if edge.geom_type.name == "LINE"]
    return shape.wrapped, outline_edges, hole_edges, line.wrapped


#
# The bookkeeping
#


@pytest.mark.parametrize(
    "millimetres, written",
    [(0.35, 35), (0.0, 0), (0.33, 35), (0.32, 30), (0.06, 5), (2.11, 211), (5.0, 211), (1.0, 100)],
)
def test_a_weight_is_written_as_the_nearest_dxf_has(millimetres, written):
    assert line_weights.dxf_weight(millimetres) == written


def test_a_weight_is_labelled_as_it_reads():
    assert [line_weights.label(weight) for weight in (0.35, 0, 0.7, 2.11, 1.0)] == ["0.35", "0", "0.7", "2.11", "1"]


def test_an_edge_drawn_at_a_weight_is_recorded_and_found_again():
    shape, outline, hole, line = _plate()

    recorded = line_weights.section(shape, [(0.35, outline), (0.7, hole)])

    assert [(entry["weight"], len(entry["edges"])) for entry in recorded] == [(0.35, 4), (0.7, 1)]
    weight_of = line_weights.of_metadata({line_weights.KEY: recorded})
    weights = sorted((weight_of(edge) or 0.0) for edge in line_weights.edges_of(shape))
    # The line across the plate was given no weight, and has none.
    assert weights == [0.0, 0.35, 0.35, 0.35, 0.35, 0.7]
    assert weight_of(line) is None


def test_two_lines_that_cross_where_each_is_halved_are_two_lines():
    """A midpoint alone does not tell them apart; their ends do."""
    import build123d as bd

    score = _line((35, 5), (55, 35))
    plain = _line((35, 35), (55, 5))
    shape = bd.Compound([bd.Edge(score), bd.Edge(plain)]).wrapped

    recorded = line_weights.section(shape, [(0.13, [score])])

    weight_of = line_weights.of_metadata({line_weights.KEY: recorded})
    assert weight_of(score) == 0.13
    assert weight_of(plain) is None


def test_a_reversed_edge_is_the_edge_it_was():
    from OCP.TopoDS import TopoDS

    edge = _line((0, 0), (10, 0))
    reversed_edge = TopoDS.Edge_s(edge.Reversed())

    weight_of = line_weights.of_metadata({line_weights.KEY: line_weights.section(edge, [(0.5, [edge])])})

    assert weight_of(reversed_edge) == 0.5


def test_a_piece_of_a_weighed_edge_is_drawn_at_its_weight():
    """What a reader that splits curves makes of one -- an SVG's paths are joined and fixed into a face."""
    import build123d as bd

    source = _line((0, 0), (10, 0))
    pieces = bd.Compound([bd.Edge(_line((0, 0), (4, 0))), bd.Edge(_line((4, 0), (10, 0)))]).wrapped
    elsewhere = _line((0, 1), (10, 1))

    recorded = line_weights.section(bd.Compound([bd.Compound(pieces), bd.Edge(elsewhere)]).wrapped, [(0.25, [source])])

    assert [(entry["weight"], len(entry["edges"])) for entry in recorded] == [(0.25, 2)]


def test_a_longer_edge_along_a_weighed_one_is_not_a_piece_of_it():
    """Three points of the long line lie on the short one; its ends do not."""
    import build123d as bd

    short = _line((2, 0), (8, 0))
    long = _line((0, 0), (10, 0))

    recorded = line_weights.section(bd.Compound([bd.Edge(short), bd.Edge(long)]).wrapped, [(0.35, [short])])

    weight_of = line_weights.of_metadata({line_weights.KEY: recorded})
    assert weight_of(short) == 0.35
    assert weight_of(long) is None


def test_a_circle_and_an_ellipse_through_the_same_two_points_are_two_edges():
    """A closed curve's ends are one point, and the midpoint is the point opposite: the quarter points tell them."""
    import build123d as bd

    circle = bd.Edge.make_circle(10).wrapped
    ellipse = bd.Edge.make_ellipse(10, 5).wrapped

    recorded = line_weights.section(
        bd.Compound([bd.Edge(circle), bd.Edge(ellipse)]).wrapped, [(0.35, [circle]), (0.7, [ellipse])]
    )

    weight_of = line_weights.of_metadata({line_weights.KEY: recorded})
    assert (weight_of(circle), weight_of(ellipse)) == (0.35, 0.7)


def test_a_weighed_edge_is_found_on_a_sketch_scaled_up_after_it_was_read():
    """A recorded point is not rounded: scaled up ten thousand times, a rounding would be out of reach."""
    import build123d as bd

    edge = _line((0.1234564, 0), (0.3, 0.0000004))
    recorded = line_weights.section(edge, [(0.5, [edge])])
    scaled = shape_envelope.moved_annotations({line_weights.KEY: recorded}, lambda point: [10000 * x for x in point])

    weight_of = line_weights.of_metadata(scaled)

    assert weight_of(bd.Edge.make_line((1234.564, 0), (3000, 0.004)).wrapped) == 0.5


def test_a_signature_recorded_without_quarter_points_is_found_by_its_midpoint_and_ends():
    """What a cached sketch recorded before there were quarter points."""
    edge = _line((0, 0), (10, 0))

    weight_of = line_weights.of_metadata(
        {line_weights.KEY: [{"weight": 0.5, "edges": [[[5.0, 0.0, 0.0], [0.0, 0.0, 0.0], [10.0, 0.0, 0.0]]]}]}
    )

    assert weight_of(edge) == 0.5


def test_a_shape_nothing_weighs_records_nothing():
    shape, *_ = _plate()

    assert line_weights.section(shape, []) == []
    assert line_weights.of_metadata({}) is None
    assert line_weights.of_metadata(None) is None
    assert line_weights.of_metadata({line_weights.KEY: []}) is None


def test_a_shape_is_split_by_weight_edge_by_edge():
    shape, outline, hole, line = _plate()
    weight_of = line_weights.of_metadata({line_weights.KEY: line_weights.section(shape, [(0.7, hole)])})

    groups = line_weights.split(shape, weight_of, by_edge=True)

    # The unweighted first, then lightest to heaviest.
    assert [weight for weight, _part in groups] == [None, 0.7]
    assert [len(line_weights.edges_of(part)) for _weight, part in groups] == [5, 1]


def test_split_face_by_face_a_face_is_drawn_at_the_weight_most_of_it_is():
    """For the polygonal projection, which draws a face's edges from the face: the hole's weight loses to the outline's."""
    shape, outline, hole, line = _plate()
    recorded = line_weights.section(shape, [(0.35, outline), (0.7, hole), (0.13, [line])])
    weight_of = line_weights.of_metadata({line_weights.KEY: recorded})

    groups = line_weights.split(shape, weight_of, by_edge=False)

    assert [weight for weight, _part in groups] == [0.13, 0.35]


def test_a_shape_drawn_at_one_weight_is_handed_back_whole():
    shape, outline, hole, line = _plate()
    weight_of = line_weights.of_metadata(
        {line_weights.KEY: line_weights.section(shape, [(0.5, outline + hole + [line])])}
    )

    ((weight, part),) = line_weights.split(shape, weight_of)

    assert weight == 0.5 and part.IsSame(shape)


def test_the_core_names_the_key_the_sandbox_writes():
    assert shape_envelope.METADATA_LINE_WEIGHTS == line_weights.KEY


def test_the_weighed_edges_move_with_the_sketch_and_the_weights_do_not():
    """An offset or a scale moves the edges a drawing of the sketch finds its weights by."""
    edge = [[5.0, 0.0, 0.0], [0.0, 0.0, 0.0], [10.0, 0.0, 0.0]]
    metadata = {shape_envelope.METADATA_LINE_WEIGHTS: [{"weight": 0.35, "edges": [edge]}]}

    moved = shape_envelope.moved_annotations(metadata, lambda point: [2 * axis + 1 for axis in point])

    (entry,) = moved[shape_envelope.METADATA_LINE_WEIGHTS]
    assert entry["weight"] == 0.35
    assert entry["edges"] == [[[11.0, 1.0, 1.0], [1.0, 1.0, 1.0], [21.0, 1.0, 1.0]]]
    # What was handed in is left as it was.
    assert metadata[shape_envelope.METADATA_LINE_WEIGHTS][0]["edges"] == [edge]


def test_a_moved_edge_is_found_whichever_way_round_its_ends_now_are():
    """A turn can put the recorded ends the other way round from how they would be written now."""
    import build123d as bd

    edge = _line((0, 0), (10, 0))
    recorded = line_weights.section(edge, [(0.5, [edge])])
    turned = shape_envelope.moved_annotations({line_weights.KEY: recorded}, lambda point: [-point[0], point[1], 0.0])

    weight_of = line_weights.of_metadata(turned)

    assert weight_of(bd.Edge.make_line((0, 0), (-10, 0)).wrapped) == 0.5


#
# What a DXF says
#


def _weighted_drawing():
    document = ezdxf.new("R2010", units=ezdxf.units.MM)
    document.layers.add("CUT", lineweight=35)
    document.layers.add("PLAIN")
    modelspace = document.modelspace()
    outline = modelspace.add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True, dxfattribs={"layer": "CUT"})
    hole = modelspace.add_circle((20, 20), 6, dxfattribs={"layer": "CUT", "lineweight": 70})
    plain = modelspace.add_line((35, 5), (55, 35), dxfattribs={"layer": "PLAIN"})
    default = modelspace.add_line((35, 35), (55, 5), dxfattribs={"layer": "CUT", "lineweight": -3})
    return document, outline, hole, plain, default


def test_an_element_is_drawn_at_its_own_weight_or_its_layer_s():
    document, outline, hole, plain, default = _weighted_drawing()

    assert dxf_metadata.lineweight_of(outline, document) == 35
    assert dxf_metadata.lineweight_of(hole, document) == 70
    # A layer that states none, and an element that says the drawing's default, have none.
    assert dxf_metadata.lineweight_of(plain, document) is None
    assert dxf_metadata.lineweight_of(default, document) is None


def test_each_element_says_its_weight_and_each_layer_its_own():
    document, *_ = _weighted_drawing()

    records = {record["type"] + ":" + record["layer"]: record for record in dxf_metadata.annotations_of(document)}
    layers = {layer["name"]: layer for layer in dxf_metadata.describe(document)["layers"]}

    assert records["LWPOLYLINE:CUT"]["lineweight"] == 0.35
    assert records["CIRCLE:CUT"]["lineweight"] == 0.7
    assert "lineweight" not in records["LINE:PLAIN"]
    assert layers["CUT"]["lineweight"] == 0.35
    assert "lineweight" not in layers["PLAIN"]


def test_an_element_of_a_block_drawn_byblock_is_drawn_at_its_reference_s_weight():
    document = ezdxf.new("R2010", units=ezdxf.units.MM)
    document.layers.add("HEAVY", lineweight=50)
    block = document.blocks.new("MARK")
    block.add_line((0, 0), (1, 0), dxfattribs={"layer": "0", "lineweight": -2})
    block.add_line((0, 1), (1, 1), dxfattribs={"layer": "0", "lineweight": 18})
    modelspace = document.modelspace()
    modelspace.add_blockref("MARK", (0, 0), dxfattribs={"layer": "HEAVY", "lineweight": 70})
    modelspace.add_blockref("MARK", (5, 0), dxfattribs={"layer": "HEAVY"})

    dxf_drawing.explode_blocks(document)

    weights = sorted(dxf_metadata.lineweight_of(entity, document) for entity in document.modelspace())
    # Its reference's own weight, its reference's layer's, and the one an element states for itself, twice.
    assert weights == [18, 18, 50, 70]


#
# Drawn again
#


def _request(shape, recorded, **request):
    metadata = {line_weights.KEY: recorded} if recorded else {}
    request = {
        "wrapped": shape,
        "shape_tree": {"name": "plate", "metadata": metadata},
        "shape_kind": "sketch",
        "reproducible": True,
        # The drawing as data, whose layers and markers say the weights: what
        # 'pc design export -t dxf' and a sketch converted into one write.
        "flatten": False,
        **request,
    }
    request.setdefault("viewport_origin", [0, 0, 100])
    request.setdefault("viewport_up", [0, 1, 0])
    return request


def test_a_dxf_is_drawn_at_the_weights_the_sketch_recorded(renderers, tmp_path):
    shape, outline, hole, line = _plate()
    recorded = line_weights.section(shape, [(0.35, outline), (0.7, hole)])

    result = renderers["render_dxf"].process(str(tmp_path / "plate.dxf"), _request(shape, recorded))

    assert result["success"] is True, result
    document = ezdxf.readfile(str(tmp_path / "plate.dxf"))
    weights = {
        layer.dxf.name: layer.dxf.lineweight for layer in document.layers if layer.dxf.name.startswith("Visible")
    }
    assert weights == {"Visible": -3, "Visible-0.35mm": 35, "Visible-0.7mm": 70}
    drawn = {}
    for entity in document.modelspace():
        drawn.setdefault(entity.dxf.layer, []).append(entity.dxftype())
    assert sorted(drawn["Visible-0.7mm"]) == ["CIRCLE"]
    assert sorted(drawn["Visible-0.35mm"]) == ["LINE"] * 4
    assert sorted(drawn["Visible"]) == ["LINE"]
    # So that an editor shows the lines at their weights.
    assert document.header["$LWDISPLAY"] == 1


def test_the_polygonal_projection_draws_them_too(renderers, tmp_path):
    """Face by face: the hole, a minority of its face, is drawn at the outline's weight."""
    shape, outline, hole, line = _plate()
    recorded = line_weights.section(shape, [(0.35, outline), (0.7, hole), (0.13, [line])])

    result = renderers["render_dxf"].process(
        str(tmp_path / "plate.dxf"), _request(shape, recorded, projection="polygonal")
    )

    assert result["success"] is True, result
    document = ezdxf.readfile(str(tmp_path / "plate.dxf"))
    layers = {entity.dxf.layer for entity in document.modelspace()}
    assert layers == {"Visible-0.13mm", "Visible-0.35mm"}


def test_a_dxf_of_a_sketch_that_recorded_no_weights_is_drawn_as_it_always_was(renderers, tmp_path):
    shape, *_ = _plate()

    result = renderers["render_dxf"].process(str(tmp_path / "plate.dxf"), _request(shape, []))

    assert result["success"] is True, result
    document = ezdxf.readfile(str(tmp_path / "plate.dxf"))
    assert {entity.dxf.layer for entity in document.modelspace()} == {"Visible"}
    assert document.layers.get("Visible").dxf.lineweight == -3


def test_an_svg_is_stroked_at_them_and_says_so_on_each_layer(renderers, tmp_path):
    shape, outline, hole, line = _plate()
    recorded = line_weights.section(shape, [(0.35, outline), (0, hole)])

    result = renderers["render_svg"].process(str(tmp_path / "plate.svg"), _request(shape, recorded, scale=1.0))

    assert result["success"] is True, result
    groups = {
        group.get("id"): group
        for group in ElementTree.parse(str(tmp_path / "plate.svg")).iter("{http://www.w3.org/2000/svg}g")
        if group.get("id")
    }
    assert sorted(groups) == ["Visible", "Visible-0.35mm", "Visible-0mm"]
    assert groups["Visible-0.35mm"].get(line_weights.MARKER) == "0.35"
    assert float(groups["Visible-0.35mm"].get("stroke-width")) == pytest.approx(0.35)
    # A weight of 0 is the thinnest line there is, not no line: stroked as a hairline, and said to be 0.
    assert groups["Visible-0mm"].get(line_weights.MARKER) == "0"
    assert float(groups["Visible-0mm"].get("stroke-width")) == pytest.approx(renderers["render_svg"].HAIRLINE)
    assert groups["Visible"].get(line_weights.MARKER) is None
