#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A run drawn from its poses (docs/design/export-and-render.md, 4.2 to 4.4): posing, and the renderer's poses mode.

The scene is a real one, encoded as PartCAD hands a render its object: a block
10 mm up and a fixed floor under it, each a body of its own ('kinematics.bodies').
The frames are written into a directory the way PartCAD writes them for the
renderer ('partcad.run_render'), and 'render_run.py' is called in process with
the tree decoded as 'wrapper_export' decodes it. A live video is written while
another thread is still handing frames over, and is watched growing.
"""

import json
import os
import sys
import threading
import time

import pytest

import partcad as pc
from partcad import output

WRAPPERS = os.path.join(os.path.dirname(pc.__file__), "wrappers")
RENDER = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
for directory in (WRAPPERS, RENDER):
    if directory not in sys.path:
        sys.path.append(directory)

pytestmark = pytest.mark.cad


def _scene():
    """'(whole, tree)': a 10 mm block whose bottom is 10 mm up, over a fixed 100 x 100 x 2 mm floor, as a scene."""
    import build123d as bd
    import ocp_serialize

    block = ocp_serialize.encode_shape(bd.Box(10, 10, 10).wrapped, name="//s:block", label="block")
    block = dict(block, location=[[0, 0, 15], [0, 0, 1], 0], cmf=None)
    floor = ocp_serialize.encode_shape(bd.Box(100, 100, 2).wrapped, name="//s:floor", label="floor")
    floor = dict(floor, location=[[0, 0, -1], [0, 0, 1], 0], fixed=True)
    tree = dict(ocp_serialize.encode_assembly([block, floor], name="//s:scene", label="scene"), kind="scene")
    return ocp_serialize.decode_tree(tree)


def _request(**more):
    whole, tree = _scene()
    request = {"wrapped": whole, "shape_tree": tree, "viewport_origin": [0, -1, 0], "viewport_up": [0, 0, 1]}
    request.update(more)
    return request


def _pose(z, turn=0.0):
    import math

    half = math.radians(turn) / 2.0
    return {"block": {"pos": [0.0, 0.0, z], "quat": [math.cos(half), 0.0, 0.0, math.sin(half)]}}


def _write_frames(directory, count, rate=25.0, end=True, error=None, start_z=15.0, fall=0.4):
    import feed

    os.makedirs(directory, exist_ok=True)
    manifest = feed.manifest(rate, ["block"], [{"kind": "plane", "origin": [0, 0, 0], "normal": [0, 0, 1]}])
    (directory / feed.MANIFEST).write_bytes(feed.encode(manifest))
    for index in range(count):
        frame = feed.frame(index, index / rate, _pose(start_z - fall * index))
        (directory / feed.frame_name(index)).write_bytes(feed.encode(frame))
    if end:
        (directory / "end.json").write_text(json.dumps({"error": error, "frames": count}))


def _centroid_row(image, background):
    """The mean row of the pixels of 'image' (h, w, 3) that are not 'background', or None."""
    import numpy as np

    mask = np.any(np.abs(image.astype(int) - np.array(background)) > 30, axis=2)
    rows = np.nonzero(mask)[0]
    return float(rows.mean()) if len(rows) else None


# --------------------------------------------------------------------------- #
# Posing                                                                       #
# --------------------------------------------------------------------------- #


def test_a_posed_group_moves_and_the_rest_stays():
    import build123d as bd
    import numpy as np
    import raster_scene

    scene = raster_scene.Scene([("#FF0000", bd.Box(10, 10, 10).wrapped), ("#0000FF", bd.Box(4, 4, 4).wrapped)], 128)
    turn = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    posed = scene.posed({1: (turn, (0.0, 0.0, 50.0))})

    first, second = scene.group_points
    assert np.allclose(posed.points[first[0] : first[1]], scene.points[first[0] : first[1]])
    moved = (scene.points[second[0] : second[1]] + scene.center) @ turn.T + [0, 0, 50] - scene.center
    assert np.allclose(posed.points[second[0] : second[1]], moved)
    assert np.allclose(posed.normals[second[0] : second[1]], scene.normals[second[0] : second[1]] @ turn.T)
    # Lit again where it is now: turned, its faces catch the light otherwise.
    assert not np.allclose(posed.front[second[0] : second[1]], scene.front[second[0] : second[1]])
    # And the scene it was posed from is untouched.
    assert np.allclose(scene.points[second[0] : second[1]], (scene.points + 0.0)[second[0] : second[1]])


def test_posed_by_nothing_is_the_same_picture():
    import build123d as bd
    import numpy as np
    import raster_scene

    scene = raster_scene.Scene([("#FF0000", bd.Box(10, 10, 10).wrapped)], 96)
    camera = raster_scene.Camera(distance=raster_scene.frame_distance(scene.sphere, 1.0))
    assert np.array_equal(
        raster_scene.draw(scene, camera, np.eye(3), 96, 96),
        raster_scene.draw(scene.posed({}), camera, np.eye(3), 96, 96),
    )


def test_a_frame_box_frames_what_the_groups_do_not_fill():
    import build123d as bd
    import numpy as np
    import raster_scene

    scene = raster_scene.Scene([("#FF0000", bd.Box(10, 10, 10).wrapped)], 96, frame=((-50, -50, -50), (50, 50, 50)))
    assert np.allclose(scene.center, 0.0) and scene.radius == pytest.approx(50.0)


def test_each_body_s_groups_are_its_own_and_a_body_moves_by_its_pose_against_its_rest():
    import numpy as np
    import run_poses

    warnings = []
    run = run_poses.PosedRun(_request(), 128, 96, warnings)
    assert set(run.owners) == {"block", "floor"}
    assert run.rest["block"][1] == pytest.approx((0.0, 0.0, 15.0))
    moves = run.moves(_pose(5.0))
    (index,) = [i for i, name in enumerate(run.owners) if name == "block"]
    assert set(moves) == {index}
    turn, shift = moves[index]
    assert np.allclose(turn, np.eye(3)) and np.allclose(shift, (0.0, 0.0, -10.0))
    # Turned a quarter about Z where it stands: about its own frame, not the world's origin.
    turn, shift = run.moves(_pose(15.0, 90.0))[index]
    assert np.allclose(turn @ [0, 0, 15] + shift, [0, 0, 15])


def test_the_box_of_a_run_holds_every_pose_drawn():
    import run_poses

    run = run_poses.PosedRun(_request(), 128, 96, [])
    low, high = run.box([_pose(15.0), _pose(-30.0)])
    assert low[2] == pytest.approx(-35.0) and high[2] == pytest.approx(20.0)


def test_the_block_is_drawn_lower_when_it_has_fallen():
    import run_poses

    run = run_poses.PosedRun(_request(background="#FFFFFF"), 160, 120, [])
    run.build(run.box([_pose(15.0), _pose(6.0)]))
    painter = run.painter()
    before = run.draw(_pose(15.0), painter)
    after = run.draw(_pose(6.0), painter)
    assert (before != after).any()
    # The picture's rows run downwards: what fell is drawn further down.
    assert _centroid_row(after, (255, 255, 255)) > _centroid_row(before, (255, 255, 255))


def test_a_ground_plane_the_engine_added_is_drawn_and_anything_else_is_said():
    import run_poses

    warnings = []
    run = run_poses.PosedRun(_request(), 64, 64, warnings)
    run.build(run.box([_pose(15.0)]), [{"kind": "plane", "origin": [0, 0, 0], "normal": [0, 0, 1]}, {"kind": "sky"}])
    assert len(run.added) == 1
    assert any("sky" in warning for warning in warnings)


# --------------------------------------------------------------------------- #
# A directory of frames                                                        #
# --------------------------------------------------------------------------- #


def test_frames_are_read_in_order_and_stop_at_the_first_missing_one(tmp_path):
    import run_poses

    _write_frames(tmp_path, 5)
    os.remove(tmp_path / "frame-00000003.json")
    poses = run_poses.Poses(str(tmp_path))
    assert [frame["index"] for frame in poses.frames()] == [0, 1, 2]
    assert poses.manifest()["bodies"] == ["block"]


def test_a_frame_reached_through_a_link_or_a_pipe_is_not_read(tmp_path):
    import run_poses

    _write_frames(tmp_path, 1, end=False)
    secret = tmp_path / "secret.json"
    secret.write_text(json.dumps({"index": 1, "time": 0.04, "bodies": _pose(0.0)}))
    os.symlink(str(secret), str(tmp_path / "frame-00000001.json"))
    os.mkfifo(str(tmp_path / "frame-00000002.json"))
    poses = run_poses.Poses(str(tmp_path))
    assert [frame["index"] for frame in poses.frames()] == [0]
    assert poses.frame(2) is None


def test_live_frames_are_waited_for_until_the_run_is_over(tmp_path):
    import feed
    import run_poses

    _write_frames(tmp_path, 2, end=False)

    def later():
        time.sleep(0.3)
        (tmp_path / feed.frame_name(2)).write_bytes(feed.encode(feed.frame(2, 0.08, _pose(14.0))))
        (tmp_path / "end.json").write_text(json.dumps({"error": "diverged", "frames": 3}))

    writer = threading.Thread(target=later)
    writer.start()
    poses = run_poses.Poses(str(tmp_path), live=True)
    assert [frame["index"] for frame in poses.frames()] == [0, 1, 2]
    writer.join()
    assert poses.ended() and poses.error == "diverged"


def test_a_live_run_that_says_nothing_more_is_closed_with_what_came(tmp_path):
    import run_poses

    _write_frames(tmp_path, 2, end=False)
    warnings = []
    poses = run_poses.Poses(str(tmp_path), live=True, idle=0.2, warnings=warnings)
    assert [frame["index"] for frame in poses.frames()] == [0, 1]
    assert any("handed over nothing" in warning for warning in warnings)


# --------------------------------------------------------------------------- #
# The renderer's poses mode                                                    #
# --------------------------------------------------------------------------- #


def _render(path, request):
    import render_run

    return render_run.process(str(path), request)


def test_the_sheet_of_a_drawn_run_is_its_two_states(tmp_path):
    from PIL import Image

    frames = tmp_path / "frames"
    _write_frames(frames, 3)
    states = {"before": {"time": 0.0, "bodies": _pose(15.0)}, "after": {"time": 2.0, "bodies": _pose(6.0)}}
    result = _render(
        tmp_path / "sheet.png",
        _request(output_format="png", poses=str(frames), states=states, sheet={"title": "Falls"}, credit=False),
    )
    assert result["success"], result.get("exception")
    regions = dict((item["region"], item["box"]) for item in result["drawn"] if "region" in item)
    with Image.open(tmp_path / "sheet.png") as image:
        assert image.size[0] >= 1600  # two pictures of 800 side by side, and margins
        # Each picture is the scene in its state: the block is drawn lower in the one after.
        before = image.crop(tuple(regions["before"])).convert("RGB")
        after = image.crop(tuple(regions["after"])).convert("RGB")
    import numpy as np

    background = np.array(before)[0, 0]
    assert _centroid_row(np.array(after), background) > _centroid_row(np.array(before), background)


def test_a_frame_at_a_time_is_the_frame_shown_then_and_past_the_end_is_refused(tmp_path):
    from PIL import Image

    frames = tmp_path / "frames"
    _write_frames(frames, 11)
    request = _request(output_format="png", poses=str(frames), feed_frames=11, feed_rate=25.0, size="320x240")
    result = _render(tmp_path / "at.png", dict(request, at=0.2))
    assert result["success"], result.get("exception")
    with Image.open(tmp_path / "at.png") as image:
        assert image.size == (320, 240)
    refused = _render(tmp_path / "late.png", dict(request, at=1.0))
    assert not refused["success"] and "0.44 s long" in refused["exception"]
    # Its end is its last frame.
    assert _render(tmp_path / "end.png", dict(request, at=0.44))["success"]


def test_a_video_of_a_drawn_run_is_every_frame_of_the_stretch(tmp_path):
    import video_encode

    frames = tmp_path / "frames"
    _write_frames(frames, 26)
    request = _request(
        output_format="video",
        container_format="webm",
        poses=str(frames),
        feed_frames=26,
        feed_rate=25.0,
        size="160x120",
        **{"from": 0.2, "to": 0.6},
    )
    result = _render(tmp_path / "run.webm", request)
    assert result["success"], result.get("exception")
    assert result["video"]["frames"] == 10 and result["video"]["drawn"] is True
    found = video_encode.discover(str(tmp_path / "run.webm"))
    assert found["width"] == 160 and found["height"] == 120


def test_a_live_video_grows_while_the_run_goes_on_and_plays_what_ran_when_it_fails(tmp_path):
    import feed
    import video_encode

    frames = tmp_path / "frames"
    _write_frames(frames, 1, end=False)
    out = tmp_path / "live.webm"
    sizes = []
    gate = threading.Event()

    def produce():
        # A frame at a time, and no more until the video has been seen growing
        # - or a minute has passed: liveness without a sleep sized to a machine.
        for index in range(1, 40):
            if index == 30:
                deadline = time.monotonic() + 60
                while not gate.is_set() and time.monotonic() < deadline:
                    if out.exists() and out.stat().st_size > 0:
                        sizes.append(out.stat().st_size)
                        gate.set()
                    time.sleep(0.05)
            (frames / feed.frame_name(index)).write_bytes(
                feed.encode(feed.frame(index, index / 25.0, _pose(15 - index * 0.2)))
            )
            time.sleep(0.01)
        (frames / "end.json").write_text(json.dumps({"error": "the simulator was stopped", "frames": 40}))

    producer = threading.Thread(target=produce)
    producer.start()
    result = _render(
        out,
        _request(
            output_format="video",
            container_format="webm",
            poses=str(frames),
            poses_live=True,
            feed_rate=25.0,
            size="160x120",
            threads=1,
        ),
    )
    producer.join()
    assert result["success"], result.get("exception")
    assert sizes, "the video never grew while frames were still landing"
    assert result["run_error"] == "the simulator was stopped"
    assert result["video"]["frames"] == 40
    assert video_encode.discover(str(out))["width"] == 160


def _glb_json(path):
    import gltf_document

    with open(path, "rb") as f:
        data = f.read()
    document, binary = gltf_document.split_glb(data)
    return (json.loads(document) if isinstance(document, (bytes, str)) else document), binary


def test_a_run_as_an_animated_glb_is_its_geometry_once_and_its_poses(tmp_path):
    import struct

    frames = tmp_path / "frames"
    _write_frames(frames, 26)
    result = _render(
        tmp_path / "run.glb",
        _request(output_format="glb", poses=str(frames), feed_frames=26, feed_rate=25.0),
    )
    assert result["success"], result.get("exception")
    assert result["glb"] == {"bodies": 2, "frames": 26, "channels": 2, "seconds": pytest.approx(1.0)}
    document, binary = _glb_json(tmp_path / "run.glb")
    # A root turning PartCAD's millimetres and Z up into glTF's metres and Y up,
    # holding a node per body - and the ground plane the engine added, which is
    # a node of its own that does not move.
    root = document["nodes"][0]
    assert root["scale"] == [0.001, 0.001, 0.001]
    names = [document["nodes"][i]["name"] for i in root["children"]]
    assert sorted(names) == ["block", "floor", "world"]
    (animation,) = document["animations"]
    targets = sorted(
        (document["nodes"][c["target"]["node"]]["name"], c["target"]["path"]) for c in animation["channels"]
    )
    assert targets == [("block", "rotation"), ("block", "translation")]
    # The poses: 26 times from 0 to 1 s, and where the block is at each.
    sampler = animation["samplers"][animation["channels"][0]["sampler"]]
    times = document["accessors"][sampler["input"]]
    assert times["count"] == 26 and times["min"] == [0.0] and times["max"] == [pytest.approx(1.0)]
    translation = next(c for c in animation["channels"] if c["target"]["path"] == "translation")
    accessor = document["accessors"][animation["samplers"][translation["sampler"]]["output"]]
    view = document["bufferViews"][accessor["bufferView"]]
    last = struct.unpack_from("<3f", binary, view["byteOffset"] + 12 * 25)
    assert last == pytest.approx((0.0, 0.0, 15.0 - 0.4 * 25))
    # Geometry once: the block's triangles are in its own frame, about its middle.
    block = next(n for n in document["nodes"] if n.get("name") == "block")
    mesh = document["meshes"][block["mesh"]]
    position = document["accessors"][mesh["primitives"][0]["attributes"]["POSITION"]]
    assert position["min"] == pytest.approx([-5, -5, -5]) and position["max"] == pytest.approx([5, 5, 5])


def test_a_glb_is_refused_of_a_recording(tmp_path):
    result = _render(tmp_path / "run.glb", {"output_format": "glb", "video": str(tmp_path / "video.webm")})
    assert not result["success"] and "no 3D video" in result["exception"]
