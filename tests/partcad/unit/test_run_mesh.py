#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A run drawn from a mesh feed (docs/design/export-and-render.md, 4.4): 'render_run.py' with frames of points.

The frames are the bending plate's ('mesh_plate.py'), written into a directory
as PartCAD puts them there out of the cache, and 'render_run.py' is called in
process, as the poses tests call it ('test_run_poses.py'). What is pinned: the
frame at a time is that frame, on PartCAD's ramp with a legend; the sheet is the
first and the last; a video is every frame of the stretch; the glTF is morph
targets, played as frames - or a node per set of triangles where they change;
and a frame that is not what it says is refused, naming it, under the bounds a
drawing is held to.
"""

import json
import os
import struct
import sys

import numpy as np
import pytest

import partcad as pc
from partcad import output

WRAPPERS = os.path.join(os.path.dirname(pc.__file__), "wrappers")
RENDER = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
for directory in (WRAPPERS, RENDER):
    if directory not in sys.path:
        sys.path.append(directory)

import feed  # noqa: E402  (the wrappers' copy, as the renderer imports it)
import handed_out  # noqa: E402 - a helper of these tests, beside them

SIDE, SIZE, DROP = 21, 100.0, 20.0


def _plate(index, frames, side=SIDE):
    share = index / max(1, frames - 1)
    points, values = [], []
    for j in range(side):
        for i in range(side):
            x, y = SIZE * i / (side - 1), SIZE * j / (side - 1)
            w = -DROP * share * (x / SIZE) ** 2 * (3.0 - x / SIZE) / 2.0
            points.append((x, y, w))
            values.append(-w)
    triangles = []
    for j in range(side - 1):
        for i in range(side - 1):
            a = j * side + i
            triangles += [(a, a + 1, a + side), (a + 1, a + side + 1, a + side)]
    return points, triangles, values


def _write(directory, frames=50, rate=25.0, values=True, every=False, colours=False, changing_at=None):
    os.makedirs(directory, exist_ok=True)
    manifest = feed.manifest(
        rate, kind=feed.MESH, **({"value": {"name": "deflection", "unit": "mm"}} if values else {})
    )
    with open(os.path.join(directory, feed.MANIFEST), "wb") as f:
        f.write(feed.encode(manifest))
    for k in range(frames):
        side = SIDE if changing_at is None or k < changing_at else 11
        points, triangles, said = _plate(k, frames, side)
        new = k == 0 or every or k == changing_at
        data = feed.encode_mesh_frame(
            k,
            k / rate,
            points,
            triangles if new else None,
            values=said if values else None,
            colours=[(200, 120, 40)] * len(points) if colours else None,
        )
        with open(os.path.join(directory, feed.mesh_frame_name(k)), "wb") as f:
            f.write(data)
    return str(directory)


def _render(path, request):
    import render_run

    return render_run.process(str(path), request)


def _request(frames_dir, **more):
    request = {"poses": frames_dir, "viewport_origin": [0, -1, 0.6], "viewport_up": [0, 0, 1], "credit": False}
    request.update(more)
    return request


def _ink(image, background=(255, 255, 255)):
    """The pixels of 'image' that are not its background: '(rows, columns)'."""
    array = np.asarray(image.convert("RGB"), dtype=np.int32)
    drawn = np.any(np.abs(array - np.array(background)) > 24, axis=2)
    return np.nonzero(drawn)


pytestmark = pytest.mark.cad


def test_the_frame_at_a_time_is_that_frame_on_partcad_s_ramp_with_its_legend(tmp_path):
    from PIL import Image

    frames = _write(tmp_path / "frames")
    request = _request(frames, output_format="png", feed_frames=50, feed_rate=25.0, size="640x400")
    early = _render(tmp_path / "early.png", dict(request, at=0.08))
    late = _render(tmp_path / "late.png", dict(request, at=1.96))
    assert early["success"], early.get("exception")
    assert late["success"], late.get("exception")
    with Image.open(tmp_path / "early.png") as a, Image.open(tmp_path / "late.png") as b:
        assert a.size == b.size == (640, 400)
        late_rgb = np.asarray(b.convert("RGB"))

    # Each picture on the scale of its own frame's values, as a result's picture
    # is on its own: frame 2 has come down 0.816 mm at its far edge, frame 49
    # the whole 20 - said by the legend's two ends.
    def said(result):
        return [item.get("text") for item in result["drawn"] if item.get("text")]

    assert "0 mm" in said(early) and "0.816 mm" in said(early), said(early)
    assert "20 mm" in said(late), said(late)
    assert any("deflection" in text for text in said(late)), said(late)
    # On PartCAD's ramp, from its low end to its high one.
    red = np.all(np.abs(late_rgb.astype(int) - (230, 89, 38)) < 40, axis=2)
    blue = np.all(np.abs(late_rgb.astype(int) - (59, 77, 191)) < 40, axis=2)
    assert red.sum() > 200 and blue.sum() > 200
    # A time past the end is refused with the run's length.
    refused = _render(tmp_path / "past.png", dict(request, at=5.0))
    assert not refused["success"] and "2 s long" in refused["exception"]


def test_the_sheet_of_a_mesh_run_is_its_first_and_last_frame_and_says_its_scale(tmp_path):
    from PIL import Image

    frames = _write(tmp_path / "frames")
    result = _render(
        tmp_path / "sheet.png",
        _request(frames, output_format="png", feed_frames=50, feed_rate=25.0, sheet={"title": "Bends"}),
    )
    assert result["success"], result.get("exception")
    texts = [item.get("text") for item in result["drawn"] if item.get("text")]
    assert any(text.startswith("Coloured by deflection: from 0 mm (blue) to 20 mm (red)") for text in texts), texts
    regions = dict((item["region"], item["box"]) for item in result["drawn"] if "region" in item)
    with Image.open(tmp_path / "sheet.png") as image:
        before = image.crop(tuple(regions["before"])).convert("RGB")
        after = image.crop(tuple(regions["after"])).convert("RGB")
    # Before, flat and all of one colour - the low end; after, bent and the ramp's length.
    before_colours = {tuple(c) for c in np.asarray(before).reshape(-1, 3)[::97]}
    after_colours = {tuple(c) for c in np.asarray(after).reshape(-1, 3)[::97]}
    assert len(after_colours) > 2 * len(before_colours)


def test_a_video_of_a_mesh_run_is_every_frame_of_the_stretch(tmp_path):
    handed_out.needs_an_encoder()
    import video_encode

    frames = _write(tmp_path / "frames")
    request = _request(
        frames,
        output_format="video",
        container_format="webm",
        feed_frames=50,
        feed_rate=25.0,
        size="320x240",
        progress=str(tmp_path / ".run.webm.progress"),
        # With its credit line, drawn into each frame.
        credit=True,
        **{"from": 0.4, "to": 1.2},
    )
    result = _render(tmp_path / "run.webm", request)
    assert result["success"], result.get("exception")
    assert result["video"]["frames"] == 20 and result["video"]["mesh"] is True
    found = video_encode.discover(str(tmp_path / "run.webm"))
    assert found["width"] == 320 and found["height"] == 240
    # How far it got, frames of frames, as a video of a result says it.
    said = json.loads(open(tmp_path / ".run.webm.progress").read())
    assert said["done"] == said["of"] == 20


def _glb(path):
    data = open(path, "rb").read()
    assert data[:4] == b"glTF"
    (length,) = struct.unpack("<I", data[12:16])
    return json.loads(data[20 : 20 + length]), data


def _data_of(path):
    """The binary chunk of a glb."""
    data = open(path, "rb").read()
    (length,) = struct.unpack("<I", data[12:16])
    at = 20 + length
    return data[at + 8 :]


def test_a_mesh_run_as_a_glb_is_one_mesh_and_a_morph_target_a_frame(tmp_path):
    frames = _write(tmp_path / "frames", frames=10)
    result = _render(tmp_path / "run.glb", _request(frames, output_format="glb", feed_frames=10, feed_rate=25.0))
    assert result["success"], result.get("exception")
    assert result["glb"] == {"frames": 10, "kind": "morph", "points": SIDE * SIDE, "seconds": pytest.approx(0.36)}
    document, _data = _glb(tmp_path / "run.glb")
    (mesh,) = document["meshes"]
    (primitive,) = mesh["primitives"]
    assert len(primitive["targets"]) == 9
    assert set(primitive["targets"][0]) == {"POSITION", "COLOR_0"}
    assert set(primitive["attributes"]) == {"POSITION", "COLOR_0"}
    (animation,) = document["animations"]
    (channel,) = animation["channels"]
    assert channel["target"]["path"] == "weights"
    sampler = animation["samplers"][channel["sampler"]]
    assert document["accessors"][sampler["input"]]["count"] == 10
    assert document["accessors"][sampler["output"]]["count"] == 10 * 9
    # Values are the answer: unlit, on PartCAD's ramp, and the scale said.
    assert document["materials"][0]["extensions"] == {"KHR_materials_unlit": {}}
    assert document["extras"]["field"]["high"] == pytest.approx(DROP)
    # Which target is at one at which time (review V10 of stage 9: the counts alone passed a channel a frame off):
    # at frame k's time, target k - 1 - the frame's own - and every other at nought; at frame 0's, none.
    data = _data_of(tmp_path / "run.glb")

    def floats(accessor_index, width):
        accessor = document["accessors"][accessor_index]
        view = document["bufferViews"][accessor["bufferView"]]
        offset = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        return np.frombuffer(data, np.float32, accessor["count"] * width, offset).reshape(-1, width)

    times = floats(sampler["input"], 1)[:, 0]
    assert times.tolist() == pytest.approx([k / 25.0 for k in range(10)])
    # One SCALAR a target a key time, as glTF lays a weights channel out.
    weights = floats(sampler["output"], 1).reshape(10, 9)
    expected = np.zeros((10, 9), dtype=np.float32)
    for k in range(1, 10):
        expected[k, k - 1] = 1.0
    assert weights.tolist() == expected.tolist(), weights
    # And each target is its frame's: target 8 moves the far corner to where frame 9 has it.
    position = floats(primitive["targets"][8]["POSITION"], 3)
    base = floats(primitive["attributes"]["POSITION"], 3)
    corner = SIDE - 1  # the point at x = SIZE, y = 0
    assert (base[corner] + position[corner]).tolist() == pytest.approx([SIZE, 0.0, -DROP], abs=1e-4)


def test_a_mesh_whose_triangles_change_is_a_node_a_stretch(tmp_path):
    frames = _write(tmp_path / "frames", frames=8, changing_at=5)
    result = _render(tmp_path / "run.glb", _request(frames, output_format="glb", feed_frames=8, feed_rate=25.0))
    assert result["success"], result.get("exception")
    assert result["glb"]["kind"] == "nodes"
    document, _data = _glb(tmp_path / "run.glb")
    # Frames 0 to 4 on one set of triangles, 5 to 7 on another: two meshes,
    # each moving through its frames by morph targets and shown for its stretch.
    assert len(document["meshes"]) == 2
    assert [len(mesh["primitives"][0]["targets"]) for mesh in document["meshes"]] == [4, 2]
    channels = document["animations"][0]["channels"]
    samplers = document["animations"][0]["samplers"]
    by_path = {}
    for channel in channels:
        by_path.setdefault(channel["target"]["path"], []).append(samplers[channel["sampler"]]["interpolation"])
    assert by_path == {"weights": ["LINEAR", "LINEAR"], "scale": ["STEP", "STEP"]}
    # The second mesh is shown from frame 5 on, the first up to frame 4.
    scale_of = {}
    for channel in channels:
        if channel["target"]["path"] != "scale":
            continue
        accessor = document["accessors"][samplers[channel["sampler"]]["output"]]
        view = document["bufferViews"][accessor["bufferView"]]
        values = np.frombuffer(_data_of(tmp_path / "run.glb"), np.float32, accessor["count"] * 3, view["byteOffset"])
        scale_of[channel["target"]["node"]] = values.reshape(-1, 3)[:, 0].tolist()
    assert sorted(scale_of.values()) == [[0, 0, 0, 0, 0, 1, 1, 1], [1, 1, 1, 1, 1, 0, 0, 0]]


def test_a_change_of_triangles_with_the_same_points_is_a_stretch_of_its_own(tmp_path):
    """Review V10 of stage 9: a change of connectivity that kept the point count collapsed into one stretch, and no
    test caught it - the fixture's change always changed the count."""
    frames = _write(tmp_path / "frames", frames=6)
    # Frame 3 says triangles of its own over the same 441 points: every quad cut along its other diagonal.
    points, _triangles, values = _plate(3, 6)
    flipped = []
    for j in range(SIDE - 1):
        for i in range(SIDE - 1):
            a = j * SIDE + i
            flipped += [(a, a + 1, a + SIDE + 1), (a, a + SIDE + 1, a + SIDE)]
    with open(os.path.join(frames, feed.mesh_frame_name(3)), "wb") as f:
        f.write(feed.encode_mesh_frame(3, 3 / 25.0, points, flipped, values=values))
    result = _render(tmp_path / "run.glb", _request(frames, output_format="glb", feed_frames=6, feed_rate=25.0))
    assert result["success"], result.get("exception")
    assert result["glb"]["kind"] == "nodes", result["glb"]
    document, _data = _glb(tmp_path / "run.glb")
    assert [len(mesh["primitives"][0]["targets"]) for mesh in document["meshes"]] == [2, 2]


def test_a_mesh_with_no_values_is_lit(tmp_path):
    from PIL import Image

    frames = _write(tmp_path / "frames", frames=3, values=False)
    result = _render(tmp_path / "at.png", _request(frames, output_format="png", at=0.08, size="320x240"))
    assert result["success"], result.get("exception")
    with Image.open(tmp_path / "at.png") as image:
        rgb = np.asarray(image.convert("RGB")).astype(int)
    drawn = rgb[np.any(np.abs(rgb - 255) > 24, axis=2)]
    # Grey, lit: shades of one hue, darker and lighter, and no ramp.
    assert len(drawn) > 500
    assert np.ptp(drawn.sum(axis=1)) > 30
    assert np.max(np.abs(drawn[:, 0] - drawn[:, 2])) < 30


@pytest.mark.parametrize(
    "spoil, said",
    [
        (lambda pts: pts.__setitem__(5, (float("nan"), 0.0, 0.0)), "no number"),
        (lambda pts: pts.__setitem__(5, (1e12, 0.0, 0.0)), "diverged"),
    ],
)
def test_a_frame_that_is_not_what_it_says_is_refused_naming_it(tmp_path, spoil, said):
    frames = _write(tmp_path / "frames", frames=3)
    points, triangles, values = _plate(1, 3)
    spoil(points)
    with open(os.path.join(frames, feed.mesh_frame_name(1)), "wb") as f:
        f.write(feed.encode_mesh_frame(1, 0.04, points, None, values=values))
    result = _render(tmp_path / "at.png", _request(frames, output_format="png", at=0.04, feed_frames=3))
    assert not result["success"]
    assert "frame 1 of the run" in result["exception"] and said in result["exception"], result["exception"]


def test_a_value_that_is_no_number_is_refused_naming_its_frame(tmp_path):
    """Read where it is drawn, as a point at no number is: the daemon reads no value of a frame."""
    frames = _write(tmp_path / "frames", frames=3)
    points, triangles, values = _plate(1, 3)
    values[7] = float("nan")
    with open(os.path.join(frames, feed.mesh_frame_name(1)), "wb") as f:
        f.write(feed.encode_mesh_frame(1, 0.04, points, None, values=values))
    result = _render(tmp_path / "at.png", _request(frames, output_format="png", at=0.04, feed_frames=3))
    assert not result["success"]
    assert "frame 1 of the run has a value that is no number" in result["exception"], result["exception"]


def test_a_frame_with_no_extent_is_refused_naming_it(tmp_path):
    # Review V7 of stage 9: valid by its header, every point at nought - a
    # blank picture, and the command exited 0.
    frames = _write(tmp_path / "frames", frames=3)
    points, triangles, _values = _plate(0, 3)
    data = feed.encode_mesh_frame(1, 1 / 25.0, [(0.0, 0.0, 0.0)] * len(points), None)
    with open(os.path.join(frames, feed.mesh_frame_name(1)), "wb") as f:
        f.write(data)
    result = _render(tmp_path / "at.png", _request(frames, output_format="png", at=0.04, feed_frames=3))
    assert not result["success"]
    assert "frame 1 of the run has no extent: nothing of it can be drawn" in result["exception"], result["exception"]
    assert not os.path.exists(tmp_path / "at.png")


def test_a_triangle_past_its_points_is_refused(tmp_path):
    frames = _write(tmp_path / "frames", frames=2)
    points, triangles, values = _plate(0, 2)
    triangles[3] = (0, 1, 10_000)
    with open(os.path.join(frames, feed.mesh_frame_name(0)), "wb") as f:
        f.write(feed.encode_mesh_frame(0, 0.0, points, triangles, values=values))
    result = _render(tmp_path / "at.png", _request(frames, output_format="png", at=0.0, feed_frames=2))
    assert not result["success"] and "a triangle on point 10000" in result["exception"], result["exception"]
    # Drawn at a frame that says no triangles of its own, the refusal names the frame that said them (review V9 of
    # stage 9: it named the frame drawn).
    result = _render(tmp_path / "later.png", _request(frames, output_format="png", at=0.04, feed_frames=2))
    assert not result["success"], result
    assert (
        "frame 0 of the run has a triangle on point 10000, and it has 441 points (frame 1, drawn with its "
        "triangles, cannot be drawn either)" in result["exception"]
    ), result["exception"]


def test_the_work_of_a_stretch_is_its_frames_times_its_points_said_before_one_is_read(tmp_path):
    frames = _write(tmp_path / "frames", frames=10)
    limits = {"memory": 4 << 30, "triangles": 20_000_000, "bytes": 1 << 30, "overdraw": 64, "work": 10 * 441 - 1}
    request = _request(
        frames, output_format="glb", feed_frames=10, feed_rate=25.0, draw_limits=limits, poses_frames_read=True
    )
    result = _render(tmp_path / "run.glb", request)
    assert not result["success"]
    assert "10 frames of 441 points" in result["exception"] and "drawMaxWork" in result["exception"]
    assert not os.path.exists(tmp_path / "run.glb")


def test_a_frame_held_to_more_triangles_than_a_drawing_may_make_is_refused(tmp_path, monkeypatch):
    import run_mesh

    frames = _write(tmp_path / "frames", frames=2)
    limits = {"memory": 4 << 30, "triangles": 100, "bytes": 1 << 30, "overdraw": 64, "work": 2_000_000_000}
    read = []
    arrays = run_mesh.MeshFrames._arrays

    def reading(self, index, header, names):
        read.append((index, tuple(names)))
        return arrays(self, index, header, names)

    monkeypatch.setattr(run_mesh.MeshFrames, "_arrays", reading)
    result = _render(
        tmp_path / "at.png", _request(frames, output_format="png", at=0.0, feed_frames=2, draw_limits=limits)
    )
    assert not result["success"] and "drawMaxTriangles" in result["exception"], result["exception"]
    # Refused by the header's count, before any of the frame's arrays is read
    # (review V4 of stage 9: its points and triangles were read first).
    assert read == [], read


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_no_gltf_writer_writes_a_number_that_is_no_number(value):
    # Review V5 of stage 9: a glTF of a run was written with '"max":[Infinity]', which no reader takes.
    import cae_support
    import gltf_document
    import run_glb
    import wrapper_gltf

    document = {"asset": {"version": "2.0"}, "accessors": [{"max": [value]}]}
    for write in (
        lambda: run_glb._glb(document, b""),  # pylint: disable=protected-access
        lambda: cae_support.pack_glb(document, b""),
        lambda: gltf_document.write_glb(document, b""),
        lambda: wrapper_gltf._write_glb(document, b""),  # pylint: disable=protected-access
    ):
        with pytest.raises(Exception) as refused:
            write()
        assert "a number that is no number (NaN or infinity)" in str(refused.value), refused.value


def _said(result):
    return [item.get("text") for item in result["drawn"] if item.get("text")]


def test_two_stills_of_one_run_asked_one_range_are_on_it(tmp_path):
    """Review V8 of stage 9: a still is on its own frame's range unless 'range' says one - then both are on it."""
    from PIL import Image

    frames = _write(tmp_path / "frames")
    request = _request(frames, output_format="png", feed_frames=50, feed_rate=25.0, size="640x400")
    own = _render(tmp_path / "own.png", dict(request, at=0.08))
    assert "0.816 mm" in _said(own), _said(own)

    def red(path):
        with Image.open(path) as image:
            rgb = np.asarray(image.convert("RGB")).astype(int)
        return int(np.all(np.abs(rgb - (230, 89, 38)) < 40, axis=2).sum())

    # On its own range the early frame's far edge is at the top of it: red.
    own_red = red(tmp_path / "own.png")
    for asked in ("0:20", [0, 20]):
        early = _render(tmp_path / "early.png", dict(request, at=0.08, range=asked))
        late = _render(tmp_path / "late.png", dict(request, at=1.96, range=asked))
        for result in (early, late):
            assert result["success"], result.get("exception")
            assert "0 mm" in _said(result) and "20 mm" in _said(result), _said(result)
            assert any("over the range asked" in text for text in _said(result)), _said(result)
        # The early frame has come down 0.816 mm of the 20 the bar spans: what
        # red is left is the bar's own end.
        assert red(tmp_path / "early.png") * 4 < own_red, (red(tmp_path / "early.png"), own_red)


def test_a_glb_of_a_mesh_run_says_its_scale_as_its_legend_says_it(tmp_path):
    """Review V8 of stage 9: what the Simulation tab's 3D player draws beside the run, in the words a picture says."""
    frames = _write(tmp_path / "frames", frames=10)
    request = _request(frames, output_format="glb", feed_frames=10, feed_rate=25.0)
    assert _render(tmp_path / "own.glb", request)["success"]
    document, _data = _glb(tmp_path / "own.glb")
    field, bar = document["extras"]["field"], document["extras"]["bar"]
    assert (field["low"], field["high"], field["name"], field["unit"]) == (0.0, DROP, "deflection", "mm")
    assert bar["ends"] == ["0 mm", "20 mm"], bar
    assert bar["rows"] == [{"text": "Colour: deflection (mm)", "role": "line"}], bar
    assert _render(tmp_path / "asked.glb", dict(request, range="0:40"))["success"]
    document, _data = _glb(tmp_path / "asked.glb")
    assert (document["extras"]["field"]["low"], document["extras"]["field"]["high"]) == (0.0, 40.0)
    assert document["extras"]["bar"]["ends"] == ["0 mm", "40 mm"]
    assert document["extras"]["bar"]["rows"][0]["text"] == "Colour: deflection (mm), over the range asked"


@pytest.mark.parametrize(
    "fmt, more",
    [("png", {"at": 0.04}), ("png", {}), ("glb", {})],
    ids=["still", "sheet", "glb"],
)
def test_a_range_asked_of_a_mesh_with_no_values_is_refused_saying_why(tmp_path, fmt, more):
    frames = _write(tmp_path / "frames", frames=5, values=False, colours=True)
    request = _request(frames, output_format=fmt, feed_frames=5, feed_rate=25.0, range="0:1", **more)
    result = _render(tmp_path / ("out." + fmt), request)
    assert not result["success"]
    assert "the frames of this run hold no values - its plugin hands over its points and their colours" in (
        result["exception"]
    ), result["exception"]


@pytest.mark.parametrize(
    "asked, said",
    [
        ("5:1", "the low one first and below the high one"),
        ("1:1", "the low one first and below the high one"),
        ("0:nan", "two finite numbers"),
        ("wide", "two numbers in the unit of its values, '<low>:<high>'"),
        ("allowable", "'allowable' is of an analysis's result, and a run's values were judged against no limit"),
    ],
)
def test_a_range_that_is_no_range_of_a_run_is_refused_saying_what_one_is(tmp_path, asked, said):
    frames = _write(tmp_path / "frames", frames=5)
    request = _request(frames, output_format="png", feed_frames=5, feed_rate=25.0, at=0.04, range=asked)
    result = _render(tmp_path / "out.png", request)
    assert not result["success"] and said in result["exception"], result


def test_a_range_of_auto_is_a_run_s_own(tmp_path):
    frames = _write(tmp_path / "frames", frames=5)
    request = _request(frames, output_format="png", feed_frames=5, feed_rate=25.0, at=0.16, size="640x400")
    assert _said(_render(tmp_path / "a.png", dict(request, range="auto"))) == _said(
        _render(tmp_path / "b.png", request)
    )
