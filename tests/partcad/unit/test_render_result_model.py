#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What 'render_result.py' reads before it draws: a model's surface, the plan it is handed, how far a video has got.

A picture of a result is drawn from the model the drawing process made
('result_prepare'), read back as arrays ('render_result.read_model'): placed
where its nodes put it, turned back into the part's frame, coloured by its
'COLOR_0' or by its material's base colour where it has none - and a model
that is no surface, or that names points it does not have, is refused, said.
The video's plan is a file beside it, taken only when it is whole; and how far
a video has got is written for the daemon at most once a second, never failing
the video where it cannot be. The codec a client asks for is held to the
container. No CAD stack: NumPy and the render package's own modules.
"""

import json
import os
import struct
import sys

import pytest

import partcad
from partcad import output

np = pytest.importorskip("numpy")

WRAPPERS = os.path.join(os.path.dirname(partcad.__file__), "wrappers")
RENDER = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
for directory in (WRAPPERS, RENDER):
    if directory not in sys.path:
        sys.path.append(directory)

import cae_support  # noqa: E402
import render_result  # noqa: E402

# A unit square in glTF's frame (Y up), in metres: four points, two triangles.
SQUARE = [(0.0, 0.0, 0.0), (0.001, 0.0, 0.0), (0.001, 0.001, 0.0), (0.0, 0.001, 0.0)]


def _model(primitives, materials=None, matrix=None):
    """A '.glb' of one mesh of 'primitives', each '{"points", "indices", "colours", "mode", "material"}'."""
    binary = bytearray()
    views, accessors, made = [], [], []

    def add(data, component, count, kind):
        binary.extend(b"\0" * (-len(binary) % 4))
        views.append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(data)})
        binary.extend(data)
        accessors.append({"bufferView": len(views) - 1, "componentType": component, "count": count, "type": kind})
        return len(accessors) - 1

    for primitive in primitives:
        attributes = {}
        if primitive.get("points") is not None:
            flat = [c for p in primitive["points"] for c in p]
            attributes["POSITION"] = add(struct.pack("<%df" % len(flat), *flat), 5126, len(primitive["points"]), "VEC3")
        if primitive.get("colours") is not None:
            flat = [c for p in primitive["colours"] for c in p]
            attributes["COLOR_0"] = add(struct.pack("<%df" % len(flat), *flat), 5126, len(primitive["colours"]), "VEC3")
        entry = {"attributes": attributes, "mode": primitive.get("mode", 4)}
        if primitive.get("indices") is not None:
            entry["indices"] = add(
                struct.pack("<%dI" % len(primitive["indices"]), *primitive["indices"]),
                5125,
                len(primitive["indices"]),
                "SCALAR",
            )
        if primitive.get("material") is not None:
            entry["material"] = primitive["material"]
        made.append(entry)
    node = {"mesh": 0}
    if matrix is not None:
        node["matrix"] = matrix
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [node],
        "meshes": [{"primitives": made}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": views,
        "accessors": accessors,
    }
    if materials is not None:
        document["materials"] = materials
    return cae_support.pack_glb(document, bytes(binary))


def test_a_model_is_read_into_the_part_s_frame_in_millimetres_coloured_as_it_says():
    colours = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 1.0, 1.0)]
    points, corners, read = render_result.read_model(
        _model([{"points": SQUARE, "indices": [0, 1, 2, 0, 2, 3], "colours": colours}]), "glb"
    )
    # glTF's (x, y, z) is the part's (x, -z, y): the square stands up in the part's XZ plane.
    assert np.allclose(points, [(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)])
    assert corners.tolist() == [[0, 1, 2], [0, 2, 3]] and corners.dtype == np.int32
    assert read.tolist() == [[255, 0, 0], [0, 255, 0], [0, 0, 255], [255, 255, 255]]


@pytest.mark.parametrize(
    "materials, material, expected",
    [
        (None, None, [255, 255, 255]),
        ([{"pbrMetallicRoughness": {"baseColorFactor": [1.0, 0.0, 0.0, 1.0]}}], 0, [255, 0, 0]),
        # Linear light, as glTF says: a half is drawn as sRGB's 188.
        ([{"pbrMetallicRoughness": {"baseColorFactor": [0.5, 0.5, 0.5, 1.0]}}], 0, [188, 188, 188]),
        ([{"pbrMetallicRoughness": {}}], 0, [255, 255, 255]),
        ([{}], 3, [255, 255, 255]),
    ],
    ids=["no material", "red", "a linear half", "no colour said", "a material it does not have"],
)
def test_a_model_without_colours_is_drawn_in_its_material_s_base_colour(materials, material, expected):
    model = _model([{"points": SQUARE, "indices": [0, 1, 2], "material": material}], materials=materials)
    _points, _corners, colours = render_result.read_model(model, "glb")
    assert colours.tolist() == [expected] * 4


def test_every_primitive_is_read_placed_where_its_node_puts_it_and_what_draws_nothing_is_passed_over():
    moved = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0.002, 0, 0, 1]  # two millimetres along X, column-major
    model = _model(
        [
            {"points": SQUARE, "indices": [0, 1, 2]},
            {"points": SQUARE, "mode": 1},  # lines: no surface
            {"points": None, "indices": [0, 1, 2]},  # no position
            {"points": SQUARE[:2], "indices": [0, 1]},  # fewer corners than a triangle
            {"points": SQUARE},  # no indices: the points in order, the fourth left over
        ],
        matrix=moved,
    )
    points, corners, colours = render_result.read_model(model, "glb")
    assert len(points) == 8 and len(colours) == 8
    assert np.allclose(points[:, 0].min(), 2.0) and np.allclose(points[:, 0].max(), 3.0)
    assert corners.tolist() == [[0, 1, 2], [4, 5, 6]]


def test_what_is_no_surface_or_names_points_it_does_not_have_is_refused():
    with pytest.raises(render_result.OptionError, match="The result has no surface to draw"):
        render_result.read_model(_model([{"points": SQUARE, "mode": 0}]), "glb")
    with pytest.raises(render_result.OptionError, match="names a point it does not have"):
        render_result.read_model(_model([{"points": SQUARE, "indices": [0, 1, 9]}]), "glb")
    with pytest.raises(render_result.OptionError, match="gives 2 colours for 4 points"):
        render_result.read_model(_model([{"points": SQUARE, "indices": [0, 1, 2], "colours": [(1, 1, 1)] * 2}]), "glb")


@pytest.mark.parametrize(
    "mode, order, rows",
    [
        (4, [0, 1, 2, 3, 4, 5, 6], [[0, 1, 2], [3, 4, 5]]),
        (5, [0, 1, 2, 3], [[0, 1, 2], [2, 1, 3]]),
        (6, [0, 1, 2, 3], [[0, 1, 2], [0, 2, 3]]),
        (4, [0, 1], []),
    ],
    ids=["a list", "a strip, every other turned", "a fan", "too few"],
)
def test_triangles_are_read_from_a_list_a_strip_and_a_fan(mode, order, rows):
    assert render_result.triangle_rows(np.asarray(order, dtype=np.int64), mode).tolist() == rows


def test_the_plan_of_a_video_is_taken_only_whole(tmp_path):
    plan = tmp_path / "plan.json"
    assert render_result._plan_handed({}) is None
    assert render_result._plan_handed({"plan": str(plan)}) is None
    plan.write_text("{not json")
    assert render_result._plan_handed({"plan": str(plan)}) is None
    plan.write_text(json.dumps({"field": "s", "step": 0, "span": [0, 1], "motion": "turn"}))
    assert render_result._plan_handed({"plan": str(plan)}) is None
    plan.write_text(json.dumps({"field": "s", "step": 0, "span": [0, 1], "motion": "turn", "scale": "MPa"}))
    assert render_result._plan_handed({"plan": str(plan)}) is None
    whole = {"field": "s", "step": 0, "span": [0, 1], "motion": "turn", "scale": {"unit": "MPa"}}
    plan.write_text(json.dumps(whole))
    assert render_result._plan_handed({"plan": str(plan)}) == dict(whole, span=(0, 1))
    plan.write_text(json.dumps(dict(whole, span="auto")))
    assert render_result._plan_handed({"plan": str(plan)})["span"] == "auto"


def test_how_far_a_video_has_got_is_written_whole_at_most_once_a_second(tmp_path, monkeypatch):
    path = tmp_path / "progress.json"
    told = render_result._progress(str(path), 0, 10, 500, 7)
    assert json.loads(path.read_text()) == {"done": 0, "of": 10, "triangles": 500, "work": 7}
    clock = [100.0]
    import time

    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    told.frame(1)
    assert json.loads(path.read_text())["done"] == 1
    clock[0] += 0.5
    told.frame(2)  # within the second: not written
    assert json.loads(path.read_text())["done"] == 1
    told.frame(10)  # the last frame always is
    assert json.loads(path.read_text())["done"] == 10
    assert not (tmp_path / "progress.json.partial").exists()

    # Nobody to tell: the video is drawn all the same, and nothing is written again.
    gone = render_result._progress(str(tmp_path / "missing" / "progress.json"), 0, 3, 1, 1)
    assert gone.path is None
    gone.frame(3)
    assert render_result._progress(None, 0, 3, 1, 1).path is None


def test_the_codec_a_client_asks_for_is_held_to_its_container():
    assert render_result.video_codec("webm", {}) is None
    assert render_result.video_codec("webm", {"codec": "vp8"}) == "vp8"
    with pytest.raises(render_result.OptionError):
        render_result.video_codec("webm", {"codec": "h264"})
