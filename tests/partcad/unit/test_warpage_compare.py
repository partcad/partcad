#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How far a print is out from its design, face by face and edge by edge: `wrappers/wrapper_warpage.py`.

Run in this process, on real build123d solids and on fields whose answer is known
because it was made up: a bar bent into an arc, a block that shrank evenly, one
that only moved. What is checked is the comparison a solver's answer goes
through, so each case is one a solver could answer with -- in the program's
frame, on the middle of a bed, with nothing where nothing was laid.
"""

import importlib.util
import io
import json
import math
import os
import struct
import sys

import build123d as b3d
import numpy as np
import pytest

import partcad as pc

WRAPPERS = os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "wrappers")
CAM_DIR = os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "builtin", "cam")


@pytest.fixture(scope="module")
def warpage():
    """The wrapper as a module, its siblings importable beside it as in the sandbox."""
    saved = {name: sys.modules.get(name) for name in ("wrapper_common", "cae_support", "record")}
    path = list(sys.path)
    sys.path.insert(0, WRAPPERS)
    try:
        spec = importlib.util.spec_from_file_location("_wrapper_warpage", os.path.join(WRAPPERS, "wrapper_warpage.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.path[:] = path
        for name, was in saved.items():
            if was is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = was


def _bar(x=60.0, y=12.0, z=6.0):
    return b3d.Box(x, y, z, align=(b3d.Align.MIN, b3d.Align.MIN, b3d.Align.MIN)).wrapped


def _grid(x=60.0, y=12.0, z=6.0, step=1.0, inset=0.3):
    """Where the beads of a block's print lie: half a line inside it."""
    axes = [np.arange(inset, size - inset + 1e-6, step) for size in (x, y, z)]
    axes = [np.append(axis, size - inset) for axis, size in zip(axes, (x, y, z))]
    return np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)


def _field(points, moved, **more):
    content = io.BytesIO()
    np.savez(content, points=points, displacement=moved, **more)
    return content.getvalue()


def _compare(warpage, points, moved, shape=None, tolerance=0.2, axis=(0, 0, -1), **more):
    return warpage.compare(
        {
            "shape": shape if shape is not None else _bar(),
            "field": _field(points, moved, **more),
            "lineWidth": 0.6,
            "toolAxis": axis,
            "tolerance": tolerance,
        }
    )


def _gltf(content):
    length = struct.unpack("<I", content[12:16])[0]
    return json.loads(content[20 : 20 + length])


def test_a_print_that_did_not_move_is_its_design(warpage):
    points = _grid()
    answer = _compare(warpage, points, np.zeros_like(points))
    assert len(answer["features"]) == 6 + 12
    assert answer["peak_deviation"] == pytest.approx(0.0, abs=1e-9)
    assert answer["peak_residual_stress"] is None


def test_a_print_that_only_moved_is_its_design(warpage):
    """A rigid motion is where the print lies, and not what became of it."""
    points = _grid()
    turn = math.radians(0.5)
    rotation = np.array([[math.cos(turn), -math.sin(turn), 0], [math.sin(turn), math.cos(turn), 0], [0, 0, 1]])
    answer = _compare(warpage, points, points @ rotation.T + (3.0, -1.0, 0.5) - points)
    assert answer["peak_deviation"] == pytest.approx(0.0, abs=1e-6)


def test_a_curled_bar_is_out_by_its_curl(warpage):
    """Bent by 'k x^2' about its middle: 0.27 mm at the ends, which a best fit shares between the ends and the middle."""
    points = _grid()
    moved = np.zeros_like(points)
    moved[:, 2] = 3e-4 * (points[:, 0] - 30.0) ** 2
    answer = _compare(warpage, points, moved, stress=np.full(len(points), 12.5))
    # The mean of the parabola over the bar is a third of its height: what is
    # left is two thirds of it at the ends, near enough, since the ends' own
    # faces weigh in too.
    assert answer["peak_deviation"] == pytest.approx(0.18, abs=0.012)
    assert answer["peak_residual_stress"] == pytest.approx(12.5)
    by_name = {record["feature"]: record for record in answer["features"]}
    flat = [record for record in by_name.values() if record["kind"] == "face"]
    # Top and bottom are out, and the sides, which it slid along, are not.
    assert sorted(record["deviation"] > 0.1 for record in flat) == [False] * 4 + [True] * 2
    worst = max(by_name.values(), key=lambda record: record["deviation"])
    assert min(abs(worst["at"][0]), abs(worst["at"][0] - 60.0)) < 1e-6


def test_shrinking_is_not_taken_for_lying_elsewhere(warpage):
    """One percent off 60 mm is 0.3 mm at each end, and no motion hides it."""
    points = _grid()
    answer = _compare(warpage, points, -0.01 * (points - (30.0, 6.0, 3.0)))
    by_name = {record["feature"]: record["deviation"] for record in answer["features"] if record["kind"] == "face"}
    assert sorted(by_name.values()) == pytest.approx([0.03, 0.03, 0.06, 0.06, 0.3, 0.3], abs=2e-3)


def test_a_field_on_the_middle_of_a_bed_is_brought_to_the_design(warpage):
    """A slicer moves the print to the middle of its bed; the solver's bottom is the first layer's."""
    points = _grid()
    moved = np.zeros_like(points)
    moved[:, 2] = 3e-4 * (points[:, 0] - 30.0) ** 2
    here = _compare(warpage, points, moved)
    there = _compare(warpage, points + (95.0, 99.0, 0.1), moved)
    assert there["peak_deviation"] == pytest.approx(here["peak_deviation"], abs=5e-3)


def test_lying_elsewhere_on_the_bed_is_not_lying_higher(warpage):
    """The solver's lowest point is half a line up, and stays there when the print is moved across the bed.

    Taken for a print that lies too high, the field would be read off the layer
    below, which here moved by another amount.
    """
    points = _grid()
    moved = np.zeros_like(points)
    moved[:, 0] = 0.02 * points[:, 2] ** 2
    here = _compare(warpage, points, moved)
    there = _compare(warpage, points + (95.0, 99.0, 0.0), moved)
    assert here["peak_deviation"] > 0.1
    assert [record["deviation"] for record in there["features"]] == pytest.approx(
        [record["deviation"] for record in here["features"]], abs=2e-3
    )


def _pillar_grid(radius=10.0, height=12.0):
    """Where the beads of a round pillar lie: rings of them, the outermost half a line inside it."""
    points = []
    for z in np.append(np.arange(0.3, height - 0.3, 1.0), height - 0.3):
        for r in np.arange(0.7, radius, 1.0):
            for angle in np.linspace(0.0, 2.0 * math.pi, int(math.ceil(2.0 * math.pi * r)), endpoint=False):
                points.append((r * math.cos(angle), r * math.sin(angle), z))
    return np.array(points)


def test_what_slid_around_a_round_face_is_still_on_it(warpage):
    """A pillar twisted by ten degrees each way is as round as it was, though its rim went 1.7 mm.

    Measured against the tangent, the rim would be 0.15 mm out.
    """
    pillar = b3d.Cylinder(10, 12, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)).wrapped
    points = _pillar_grid()
    turn = np.radians(10.0) * (points[:, 2] / 6.0 - 1.0)
    turned = np.stack(
        [
            points[:, 0] * np.cos(turn) - points[:, 1] * np.sin(turn),
            points[:, 0] * np.sin(turn) + points[:, 1] * np.cos(turn),
            points[:, 2],
        ],
        axis=-1,
    )
    answer = _compare(warpage, points, turned - points, shape=pillar)
    by_kind = {(record["kind"], record["geometry"]): record["deviation"] for record in answer["features"]}
    assert set(by_kind) == {("face", "cylinder"), ("face", "plane"), ("edge", "circle")}
    assert by_kind["face", "cylinder"] < 0.02
    assert by_kind["edge", "circle"] < 0.02


def test_a_round_face_that_shrank_is_out_by_what_it_shrank(warpage):
    """Two percent of a radius of 10 mm, all the way round, whichever way the face is measured."""
    pillar = b3d.Cylinder(10, 12, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)).wrapped
    points = _pillar_grid()
    answer = _compare(warpage, points, -0.02 * points * (1.0, 1.0, 0.0), shape=pillar)
    deviations = {(record["kind"], record["geometry"]): record["deviation"] for record in answer["features"]}
    assert deviations["face", "cylinder"] == pytest.approx(0.2, abs=5e-3)
    assert deviations["edge", "circle"] == pytest.approx(0.2, abs=5e-3)
    assert deviations["face", "plane"] == pytest.approx(0.0, abs=5e-3)


def test_what_slid_past_the_end_of_a_curve_is_measured_across_it(warpage):
    """Nothing of the curve is square to it there but the far side, which is not where it is."""
    arc = b3d.Spline([(10 * math.cos(a), 10 * math.sin(a), 0) for a in np.linspace(0, math.radians(270), 12)])
    edge = warpage._edge(arc.wrapped, 1, 1.0)
    assert edge.geometry != "line" and edge.nearest is not None
    moved = np.zeros_like(edge.points)
    # Back along the tangent from the start, and across the curve in the middle.
    moved[0] = -0.5 * edge.directions[0]
    moved[len(moved) // 2] = (0.0, 0.0, 0.3)
    edge.measure(moved)
    assert edge.values[0] == pytest.approx(0.0, abs=1e-6)
    assert edge.values[len(moved) // 2] == pytest.approx(0.3, abs=1e-6)


def test_a_field_of_something_else_is_refused(warpage):
    points = _grid(80.0, 32.0, 6.0)
    with pytest.raises(warpage.FieldError, match="a brim, a support, the bed"):
        _compare(warpage, points, np.zeros_like(points))


@pytest.mark.parametrize(
    "axis", [(0, 0, -1), (0, 0, 1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0)], ids=lambda axis: "%d%d%d" % axis
)
def test_the_field_is_turned_as_the_route_was(warpage, axis):
    """The design is turned for the printer by '//builtin/cam', and the field turned back by the same six cases."""
    spec = importlib.util.spec_from_file_location("_cam_gcode", os.path.join(CAM_DIR, "cam_gcode.py"))
    saved = sys.modules.get("wrapper_common"), list(sys.path)
    sys.path[:0] = [CAM_DIR, WRAPPERS]
    try:
        gcode = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gcode)
    finally:
        sys.path[:] = saved[1]
        if saved[0] is None:
            sys.modules.pop("wrapper_common", None)
    turned = gcode._orientation(tuple(float(c) for c in axis))
    matrix = warpage.machine_rotation(axis)
    for point in ((1.0, 2.0, 3.0), (-4.0, 0.5, 7.0)):
        there = (b3d.Pos(*point) if turned is None else turned * b3d.Pos(*point)).position
        assert matrix @ np.array(point) == pytest.approx([there.X, there.Y, there.Z], abs=1e-9)


def test_what_nothing_was_laid_at_is_not_measured(warpage):
    """A boss the solver left out has faces nobody can say anything of, and the rest is still measured."""
    boss = b3d.Pos(30, 6, 6) * b3d.Cylinder(3, 20, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    shape = (b3d.Box(60, 12, 6, align=(b3d.Align.MIN,) * 3) + boss).wrapped
    points = _grid()
    # A field as tall as the design, so that it is not refused for its size.
    points = np.vstack([points, [[30.0, 6.0, 25.7]]])
    answer = _compare(warpage, points, np.zeros_like(points), shape=shape)
    side = [record for record in answer["features"] if record["geometry"] == "cylinder"]
    assert [record["deviation"] for record in side] == [None]
    assert sum(record["deviation"] is not None for record in answer["features"]) >= 6


@pytest.mark.parametrize(
    "content, said",
    [
        (b"not a file", "cannot be read"),
        (_field(np.zeros((9, 3)), np.zeros((8, 3))), "not one each"),
        (_field(np.zeros((9, 2)), np.zeros((9, 2))), "not a list of"),
        (_field(np.zeros((9, 3)), np.full((9, 3), np.nan)), "did not settle"),
        (_field(np.zeros((9, 3)), np.zeros((9, 3)), stress=np.full(9, np.inf)), "'stress' holds values"),
    ],
    ids=["no-file", "too-few", "flat", "not-numbers", "endless-stress"],
)
def test_a_field_that_is_not_one_says_what_is_wrong(warpage, content, said):
    with pytest.raises(warpage.FieldError, match=said):
        warpage.read_field(content)


def test_a_field_is_data_and_never_code(warpage):
    """Objects in it are refused: an '.npz' may hold pickles, which run as they are read."""
    content = io.BytesIO()
    np.savez(content, points=np.array([{"a": 1}], dtype=object), displacement=np.zeros((1, 3)))
    with pytest.raises(warpage.FieldError, match="cannot be read"):
        warpage.read_field(content.getvalue())


def test_the_model_has_a_node_for_each_face_and_edge(warpage):
    """Named as a comment names one, so that the IDE can find it, and coloured by the share of the tolerance used."""
    points = _grid()
    moved = np.zeros_like(points)
    moved[:, 2] = 3e-4 * (points[:, 0] - 30.0) ** 2
    answer = _compare(warpage, points, moved, tolerance=0.1)
    document = _gltf(answer["model"])
    names = [node["name"] for node in document["nodes"]]
    assert sorted(names) == sorted(record["feature"] for record in answer["features"])
    for mesh in document["meshes"]:
        (primitive,) = mesh["primitives"]
        assert primitive["extras"]["partcad"]["field"] == {"low": 0.0, "high": 1.0}
    # In metres, the design's Z up being glTF's Y.
    corners = [document["accessors"][mesh["primitives"][0]["attributes"]["POSITION"]] for mesh in document["meshes"]]
    assert max(corner["max"][0] for corner in corners) == pytest.approx(0.060, abs=5e-4)
    assert max(corner["max"][1] for corner in corners) == pytest.approx(0.006, abs=5e-4)
    # With no tolerance there is no share of it: the scale is millimetres.
    unjudged = _gltf(_compare(warpage, points, moved, tolerance=None)["model"])
    field = unjudged["meshes"][0]["primitives"][0]["extras"]["partcad"]["field"]
    assert field["high"] == pytest.approx(answer["peak_deviation"])


def test_the_comparison_is_left_as_values_too(warpage):
    """How far off each point is and which way it went, the tolerance as the limit, and the furthest of them all as its peak."""
    points = _grid()
    moved = np.zeros_like(points)
    moved[:, 2] = 3e-4 * (points[:, 0] - 30.0) ** 2
    answer = _compare(warpage, points, moved, tolerance=0.1)
    assert json.loads(answer["record"]["record.json"])["result"] == "result.glb"
    said = _gltf(answer["record"]["result.glb"])["meshes"][0]["primitives"][0]["extras"]["partcad"]["result"]
    fields = {field["name"]: field for field in said["fields"]}
    assert {name: (field["kind"], field["unit"]) for name, field in fields.items()} == {
        "deviation": ("scalar", "mm"),
        "displacement": ("vector", "mm"),
    }
    (limit,) = said["limits"]
    assert (limit["field"], limit["threshold"], limit["held"]) == ("deviation", pytest.approx(0.1), False)
    assert limit["peak"] == pytest.approx(answer["peak_deviation"])
    worst = max(answer["features"], key=lambda one: one["deviation"])
    assert limit["at"] == pytest.approx(worst["at"])
    assert said["default"] == {"field": "deviation", "range": "allowable"}

    # Nothing to hold it to: no limit, and its own range.
    unjudged = _compare(warpage, points, moved, tolerance=None)["record"]["result.glb"]
    said = _gltf(unjudged)["meshes"][0]["primitives"][0]["extras"]["partcad"]["result"]
    assert not said.get("limits") and said["default"] == {"field": "deviation", "range": "auto"}


def test_what_was_not_measured_is_in_no_value(warpage):
    """A result holds numbers: a face nobody can say anything of is left out of it, and not drawn as if it were right."""
    boss = b3d.Pos(30, 6, 6) * b3d.Cylinder(3, 20, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    shape = (b3d.Box(60, 12, 6, align=(b3d.Align.MIN,) * 3) + boss).wrapped
    points = np.vstack([_grid(), [[30.0, 6.0, 25.7]]])
    answer = _compare(warpage, points, np.zeros_like(points), shape=shape)

    def halfway_up(content):
        """How many points are drawn between the block and the top of the boss, glTF's Y being the design's Z up."""
        document, binary = _gltf(content), content[28 + struct.unpack("<I", content[12:16])[0] :]
        found = 0
        for mesh in document["meshes"]:
            for primitive in mesh["primitives"]:
                accessor = document["accessors"][primitive["attributes"]["POSITION"]]
                start = document["bufferViews"][accessor["bufferView"]].get("byteOffset", 0)
                up = np.frombuffer(binary, "<f4", accessor["count"] * 3, start).reshape(-1, 3)[:, 1]
                found += int(((up > 0.012) & (up < 0.020)).sum())
        return found

    # The side of the boss is drawn, in grey, and has no value. Its top, where the field has a point, has one.
    assert halfway_up(answer["model"]) > 0
    assert halfway_up(answer["record"]["result.glb"]) == 0
