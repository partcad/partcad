#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A result as mesh frames, and a result coloured with NumPy and without it ('cae_result', 4.1, 4.2).

'cae_result.mesh_frames' is what a render type that takes mesh frames is handed
of an analysis: one frame for a result of one step, a frame a step of a
transient, a mode swung for its duration - read in the drawing process, which
the daemon's tests reach only through a sandbox. 'cae_result.coloured' makes a
result's model over arrays where NumPy is there and over lists where it is not
(a process without it): the two have to make the same surface - the same
triangles, at the same points, the same colours - whatever order the points
cut at the ramp's stops come out in.
"""

import math
import os
import struct
import sys

import pytest

import partcad

WRAPPERS = os.path.join(os.path.dirname(partcad.__file__), "wrappers")
if WRAPPERS not in sys.path:
    sys.path.append(WRAPPERS)

import cae_result  # noqa: E402
import cae_section  # noqa: E402
import cae_support  # noqa: E402
import record  # noqa: E402

np = pytest.importorskip("numpy")


def _plate(n=3):
    points = [(i * 1e-3, j * 1e-3, 0.0) for i in range(n) for j in range(n)]
    triangles = []
    for i in range(n - 1):
        for j in range(n - 1):
            a = i * n + j
            triangles += [(a, a + 1, a + n), (a + 1, a + n + 1, a + n)]
    return points, triangles


POINTS, TRIANGLES = _plate()


def _one_step():
    result = record.Result(POINTS, TRIANGLES)
    result.field("stress", [float(k) for k in range(len(POINTS))], unit="MPa")
    result.field("displacement", [(0.0, 0.0, 1e-4 * k) for k in range(len(POINTS))], unit="m", kind="vector")
    return cae_result.load(result.glb())


def _transient(steps=3):
    result = record.Result(POINTS, TRIANGLES)
    for step in range(steps):
        result.step(step, time=0.1 * step)
        result.field("stress", [float(k + step) for k in range(len(POINTS))], unit="MPa", step=step)
        result.field("displacement", [(0.0, 0.0, 1e-4 * step)] * len(POINTS), unit="m", kind="vector", step=step)
    return cae_result.load(result.glb())


def _mode():
    result = record.Result(POINTS, TRIANGLES)
    result.step(0, mode=1, frequency=50.0)
    result.field("displacement", [(0.0, 0.0, 1e-3 * k) for k in range(len(POINTS))], unit="m", kind="vector")
    return cae_result.load(result.glb())


def _per_face():
    result = record.Result(POINTS, TRIANGLES)
    result.field("pressure", [float(k) for k in range(len(TRIANGLES))], unit="MPa", location="face")
    return cae_result.load(result.glb())


# --------------------------------------------------------------------------- #
# Mesh frames                                                                  #
# --------------------------------------------------------------------------- #


def test_a_result_of_one_step_is_one_frame_in_millimetres():
    plan, frames = cae_result.mesh_frames(_one_step(), fps=10.0)
    assert plan["frames"] == 1 and plan["motion"] == "turn" and plan["field"] == "stress"
    ((time, points, triangles, values),) = list(frames)
    assert time == 0.0
    # Millimetres, in the part's frame: the plate's far corner is 2 mm along X and Y.
    assert np.allclose(points.max(axis=0), [2.0, 2.0, 0.0]) and np.allclose(points.min(axis=0), 0.0)
    assert triangles.shape == (len(TRIANGLES), 3)
    assert np.allclose(sorted(values), range(len(POINTS)))


def test_a_transient_is_a_frame_a_step_its_triangles_said_once():
    plan, frames = cae_result.mesh_frames(_transient(), fps=10.0)
    assert plan["motion"] == "steps" and plan["frames"] == 3
    frames = list(frames)
    assert [time for time, *_ in frames] == [0.0, 0.1, 0.2]
    assert frames[0][2] is not None and frames[1][2] is None and frames[2][2] is None
    assert [float(values.min()) for _, _, _, values in frames] == [0.0, 1.0, 2.0]


def test_a_mode_swings_for_its_duration_its_values_the_size_of_its_sine():
    plan, frames = cae_result.mesh_frames(_mode(), fps=10.0, duration=0.5)
    assert plan["motion"] == "oscillate" and plan["frames"] == 5
    # Not asked, the deformation is what a mode is drawn moved by.
    assert plan["deformation"] == cae_result.mode_factor(_mode(), plan["step"]) > 0
    frames = list(frames)
    assert len(frames) == 5
    first, second = frames[0], frames[1]
    assert np.allclose(first[3], 0.0)  # sin(0): at rest, nought everywhere
    swing = math.sin(2.0 * math.pi * cae_result.SWINGS_PER_SECOND * 1 / 10.0)
    assert float(second[3].max()) == pytest.approx(swing * float(np.max(np.linalg.norm(_displacements(), axis=1))))
    # And moved: the far edge of the plate is lifted by the swing.
    assert float(second[1][:, 2].max()) > float(first[1][:, 2].max())


def _displacements():
    """The mode's shape, in its field's own unit (m): what its values are the size of."""
    return np.array([(0.0, 0.0, 1e-3 * k) for k in range(len(POINTS))])


def test_a_deformation_asked_moves_every_frame_by_the_displacement_times_it():
    _plan, still = cae_result.mesh_frames(_one_step(), field="displacement")
    _plan, moved = cae_result.mesh_frames(_one_step(), field="displacement", deformation=10.0)
    (still,), (moved,) = list(still), list(moved)
    lifted = moved[1][:, 2] - still[1][:, 2]
    # 10 times 0.1 mm a point, along the part's Z.
    assert sorted(np.round(lifted, 6)) == sorted(np.round([10.0 * 0.1 * k for k in range(len(POINTS))], 6))


def test_frames_are_held_to_the_work_a_drawing_may_do(monkeypatch):
    import draw_bound

    monkeypatch.setitem(draw_bound.limits, "work", 1)
    with pytest.raises(draw_bound.Over):
        cae_result.mesh_frames(_transient(), fps=10.0)


def test_without_numpy_a_result_is_made_no_mesh_frames_of(monkeypatch):
    monkeypatch.setattr(cae_support, "_numpy", lambda: None)
    with pytest.raises(cae_result.ResultError, match="with NumPy, which this process does not have"):
        cae_result.mesh_frames(_one_step())


# --------------------------------------------------------------------------- #
# The same surface with NumPy and without it                                    #
# --------------------------------------------------------------------------- #

_COMPONENTS = {5121: "B", 5123: "H", 5125: "I", 5126: "f"}
_WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def _accessor(document, binary, index):
    accessor = document["accessors"][index]
    view = document["bufferViews"][accessor["bufferView"]]
    width = _WIDTH[accessor["type"]]
    code = _COMPONENTS[accessor["componentType"]]
    start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    count = accessor["count"] * width
    values = struct.unpack_from("<%d%s" % (count, code), binary, start)
    return [tuple(values[k : k + width]) for k in range(0, count, width)]


def _surface(data):
    """The triangles a model draws, each a set of its corners - where each is and its colour - rounded to a float's figures."""
    document, binary = cae_section.split(data)
    primitive = document["meshes"][0]["primitives"][0]
    points = _accessor(document, binary, primitive["attributes"]["POSITION"])
    colours = _accessor(document, binary, primitive["attributes"]["COLOR_0"])
    corners = [k for (k,) in _accessor(document, binary, primitive["indices"])]
    corner = [(tuple(round(c, 7) for c in points[k]), colours[k]) for k in range(len(points))]
    return sorted(tuple(sorted(corner[corners[k + j]] for j in range(3))) for k in range(0, len(corners), 3))


@pytest.mark.parametrize(
    "made, asked",
    [
        (_one_step, {}),
        (_one_step, {"field": "displacement", "deformation": 10.0}),
        (_transient, {"step": 2}),
        (_mode, {"phase": 1.0}),
        (_per_face, {}),
    ],
    ids=["a point field", "deformed", "a later step", "a mode's swing", "a face field"],
)
def test_the_model_made_without_numpy_is_the_model_made_with_it(monkeypatch, made, asked):
    loaded = made()
    with_numpy, scale = cae_result.coloured(loaded, **asked)
    monkeypatch.setattr(cae_support, "_numpy", lambda: None)
    without, scale_without = cae_result.coloured(loaded, **asked)
    assert scale_without == scale
    assert cae_section.split(without)[0] == cae_section.split(with_numpy)[0]
    assert _surface(without) == _surface(with_numpy)


def test_a_surface_handed_back_without_numpy_is_the_one_a_video_frame_draws(monkeypatch):
    loaded = _one_step()
    (points, triangles, colours), _scale = cae_result.coloured(loaded, surface=True)
    monkeypatch.setattr(cae_support, "_numpy", lambda: None)
    (points_without, triangles_without, colours_without), _ = cae_result.coloured(loaded, surface=True)

    def drawn(points, triangles, colours):
        points, colours = [tuple(p) for p in np.asarray(points).tolist()], [
            tuple(c) for c in np.asarray(colours).tolist()
        ]
        return sorted(
            tuple(sorted((tuple(round(c, 9) for c in points[k]), colours[k]) for k in triangle))
            for triangle in np.asarray(triangles).tolist()
        )

    assert drawn(points_without, triangles_without, colours_without) == drawn(points, triangles, colours)


# --------------------------------------------------------------------------- #
# Mesh frames made for a render type that takes them ('mesh_frames.prepared')    #
# --------------------------------------------------------------------------- #


def test_a_result_is_made_mesh_frames_of_for_the_type_and_they_are_gone_after(tmp_path):
    import feed
    import mesh_frames

    result = record.Result(POINTS, TRIANGLES)
    for step in range(3):
        result.step(step, time=0.1 * step)
        result.field("stress", [float(k + step) for k in range(len(POINTS))], unit="MPa", step=step)
    source = tmp_path / "result.glb"
    source.write_bytes(result.glb())
    request = {mesh_frames.FROM_KEY: "result", "result": str(source), "fps": 10}
    with mesh_frames.prepared(request) as prepared:
        assert prepared is request
        directory = request[mesh_frames.FRAMES_KEY]
        manifest = feed.decode_manifest(open(os.path.join(directory, feed.MANIFEST), "rb").read())
        assert manifest["kind"] == feed.MESH and manifest["rate"] == 10.0
        assert manifest["value"] == {"name": "stress", "unit": "MPa"}
        names = sorted(name for name in os.listdir(directory) if name != feed.MANIFEST)
        assert names == [feed.mesh_frame_name(k) for k in range(3)]
        path = os.path.join(directory, names[1])
        with open(path, "rb") as stream:
            header = feed.read_mesh_header(stream, 1, os.path.getsize(path))
        assert header["time"] == pytest.approx(0.1) and header["values"] and header["triangles"] == 0
    assert mesh_frames.FRAMES_KEY not in request
    assert not os.path.exists(directory)


def test_a_request_that_asks_for_no_mesh_frames_is_left_as_it_is(tmp_path):
    import mesh_frames

    for request in ({}, {mesh_frames.FROM_KEY: "result", mesh_frames.FRAMES_KEY: "/frames/already"}, "not a request"):
        before = dict(request) if isinstance(request, dict) else request
        with mesh_frames.prepared(request) as prepared:
            assert prepared == before
    with pytest.raises(ValueError, match="the result to make mesh frames of is not there"):
        with mesh_frames.prepared({mesh_frames.FROM_KEY: "result", "result": str(tmp_path / "gone.glb")}):
            pass
