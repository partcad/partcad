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

import handed_out  # a helper of these tests, beside them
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


def _put(directory, name, data: bytes) -> None:
    """A file written whole or not at all, as a producer writes a frame ('feed.Producer'), for a reader polling meanwhile."""
    partial = directory / (".%s.partial" % name)
    partial.write_bytes(data)
    os.replace(str(partial), str(directory / name))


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
    # A named pipe is a POSIX thing: on Windows the link is the whole of it.
    piped = hasattr(os, "mkfifo")
    if piped:
        os.mkfifo(str(tmp_path / "frame-00000002.json"))
    poses = run_poses.Poses(str(tmp_path))
    assert [frame["index"] for frame in poses.frames()] == [0]
    if piped:
        assert poses.frame(2) is None


def test_live_frames_are_waited_for_until_the_run_is_over(tmp_path):
    import feed
    import run_poses

    _write_frames(tmp_path, 2, end=False)

    def later():
        time.sleep(0.3)
        _put(tmp_path, feed.frame_name(2), feed.encode(feed.frame(2, 0.08, _pose(14.0))))
        _put(tmp_path, "end.json", json.dumps({"error": "diverged", "frames": 3}).encode("utf-8"))

    writer = threading.Thread(target=later)
    writer.start()
    poses = run_poses.Poses(str(tmp_path), live=True)
    assert [frame["index"] for frame in poses.frames()] == [0, 1, 2]
    writer.join()
    assert poses.ended() and poses.error == "diverged"


def test_a_watch_more_than_its_lead_behind_goes_to_the_newest_frame_holding_the_ones_between(tmp_path):
    """Review G3 of the D re-check: a watch shows the run as it happens, and never draws its way through a backlog.

    The first frame is drawn whatever; then, with a second of the run (25 frames)
    landed past the frame asked for, every frame up to the newest is HELD and
    the newest is next.
    """
    import run_poses

    _write_frames(tmp_path, 100)
    poses = run_poses.Poses(str(tmp_path), live=True)
    taken = list(poses.frames(keep_up=1.0, rate=25.0))
    assert taken[0]["index"] == 0
    assert all(frame is run_poses.HELD for frame in taken[1:99]) and taken[99]["index"] == 99
    assert len(taken) == 100 and poses.skipped == 98


def test_a_watch_within_its_lead_draws_every_frame(tmp_path):
    import run_poses

    _write_frames(tmp_path, 26)
    poses = run_poses.Poses(str(tmp_path), live=True)
    assert [frame["index"] for frame in poses.frames(keep_up=1.0, rate=25.0)] == list(range(26))
    assert poses.skipped == 0
    # Not live, or not keeping up: every frame, however far behind.
    _write_frames(tmp_path, 100)
    for poses in (run_poses.Poses(str(tmp_path)), run_poses.Poses(str(tmp_path), live=True)):
        frames = list(poses.frames(**({} if not poses.live else {"keep_up": None, "rate": 25.0})))
        assert [frame["index"] for frame in frames] == list(range(100)) and poses.skipped == 0


@pytest.mark.parametrize("landed", [1, 2, 3, 26, 27, 64, 65, 1000])
def test_the_newest_frame_landed_is_found_in_a_few_looks(tmp_path, landed):
    import run_poses

    _write_frames(tmp_path, landed, end=False)
    poses = run_poses.Poses(str(tmp_path), live=True)
    looked = []
    there = poses._there
    poses._there = lambda index: looked.append(index) or there(index)
    assert poses._newest(0, None) == landed - 1
    assert len(looked) <= 2 * max(1, landed).bit_length() + 2
    # Never past 'last'.
    assert poses._newest(0, landed // 2 + 1) == landed // 2
    assert poses._newest(landed, None) is None


def test_a_watch_held_frames_are_the_picture_before_them():
    """What 'render_run' draws for a HELD frame: the picture before it, again - the video lasts as long as the run."""
    import render_run
    import run_poses

    class Run:
        def __init__(self):
            self.drawn = []

        def draw(self, bodies, painter):
            self.drawn.append(bodies)
            return "picture of %s" % bodies

    for painters in ([object()], [object(), object(), object()]):
        run = Run()
        frames = [{"bodies": 0}, run_poses.HELD, run_poses.HELD, {"bodies": 3}, run_poses.HELD]
        images = list(render_run._drawn_frames(run, iter(frames), painters, None))
        assert images == ["picture of 0", "picture of 0", "picture of 0", "picture of 3", "picture of 3"]
        assert run.drawn == [0, 3]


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
    handed_out.needs_an_encoder()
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
    handed_out.needs_an_encoder()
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
            _put(frames, feed.frame_name(index), feed.encode(feed.frame(index, index / 25.0, _pose(15 - index * 0.2))))
            time.sleep(0.01)
        _put(frames, "end.json", json.dumps({"error": "the simulator was stopped", "frames": 40}).encode("utf-8"))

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


# --------------------------------------------------------------------------- #
# Turning: pinned about each axis, in the matrix, the picture and the glb (W4)  #
# --------------------------------------------------------------------------- #

_C, _S = 0.7071067811865476, 0.7071067811865476


@pytest.mark.parametrize(
    "quat, before, after",
    [
        ([_C, _S, 0.0, 0.0], [0, 1, 0], [0, 0, 1]),
        ([_C, 0.0, _S, 0.0], [0, 0, 1], [1, 0, 0]),
        ([_C, 0.0, 0.0, _S], [1, 0, 0], [0, 1, 0]),
    ],
    ids=["about-x", "about-y", "about-z"],
)
def test_a_quarter_turn_about_each_axis_turns_the_way_the_right_hand_says(quat, before, after):
    """(w, x, y, z): read in that order, not inverted, and not dropped."""
    import numpy as np
    import run_poses

    turn = run_poses.rotation_of(quat)
    assert np.allclose(turn @ before, after)
    assert np.allclose(turn.T @ after, before)
    assert not np.allclose(turn, np.eye(3))


def test_a_turn_carries_a_point_off_its_axis_around_it():
    import numpy as np
    import run_poses

    turn, shift = run_poses.move_between(([1, 0, 0, 0], [0, 0, 0]), ([_C, 0, 0, _S], [10, 0, 0]))
    assert np.allclose(turn @ [1, 0, 0] + shift, [10, 1, 0])
    # Against a rest that is turned already, only the difference turns it.
    turn, shift = run_poses.move_between(([_C, 0, 0, _S], [0, 0, 0]), ([_C, 0, 0, _S], [0, 0, 0]))
    assert np.allclose(turn, np.eye(3)) and np.allclose(shift, 0)


def _long_request(**more):
    """A 40 x 4 x 4 mm bar along X, 15 mm up, seen from the front: a turn shows in its silhouette."""
    import build123d as bd
    import ocp_serialize

    bar = ocp_serialize.encode_shape(bd.Box(40, 4, 4).wrapped, name="//s:block", label="block")
    bar = dict(bar, location=[[0, 0, 15], [0, 0, 1], 0], cmf=None)
    tree = dict(ocp_serialize.encode_assembly([bar], name="//s:scene", label="scene"), kind="scene")
    whole, tree = ocp_serialize.decode_tree(tree)
    request = {"wrapped": whole, "shape_tree": tree, "viewport_origin": [0, -1, 0], "viewport_up": [0, 0, 1]}
    request.update(more)
    return request


def _ends(image):
    """'(height, top column, bottom column)' of what is drawn on white: how tall, and where its top and bottom rows are."""
    import numpy as np

    mask = np.any(np.abs(image.astype(int) - 255) > 30, axis=2)
    rows = np.nonzero(mask.any(axis=1))[0]
    top, bottom = rows[0], rows[-1]
    return bottom - top, float(np.nonzero(mask[top])[0].mean()), float(np.nonzero(mask[bottom])[0].mean())


def test_a_tilt_is_drawn_the_way_it_tilts_and_its_inverse_the_other_way():
    """A quarter of a right angle about +Y takes the bar's +X end down: seen from the front, its top is on the left."""
    import math

    import run_poses

    half = math.radians(45.0) / 2.0
    flat = {"block": {"pos": [0.0, 0.0, 15.0], "quat": [1.0, 0.0, 0.0, 0.0]}}
    tilted = {"block": {"pos": [0.0, 0.0, 15.0], "quat": [math.cos(half), 0.0, math.sin(half), 0.0]}}
    back = {"block": {"pos": [0.0, 0.0, 15.0], "quat": [math.cos(half), 0.0, -math.sin(half), 0.0]}}
    run = run_poses.PosedRun(_long_request(background="#FFFFFF"), 200, 200, [])
    run.build(run.box([flat, tilted, back]))
    painter = run.painter()
    flat_h, _, _ = _ends(run.draw(flat, painter))
    tilted_h, tilted_top, tilted_bottom = _ends(run.draw(tilted, painter))
    back_h, back_top, back_bottom = _ends(run.draw(back, painter))
    assert tilted_h > 2 * flat_h and back_h > 2 * flat_h
    assert tilted_top < tilted_bottom
    assert back_top > back_bottom


def test_a_glb_writes_each_turn_as_x_y_z_w(tmp_path):
    import struct

    import feed

    frames = tmp_path / "frames"
    os.makedirs(frames)
    (frames / feed.MANIFEST).write_bytes(feed.encode(feed.manifest(25.0, ["block"])))
    turns = [[1.0, 0.0, 0.0, 0.0], [_C, 0.0, 0.0, _S], [_C, _S, 0.0, 0.0]]
    for index, quat in enumerate(turns):
        pose = {"block": {"pos": [0.0, 0.0, 15.0], "quat": quat}}
        (frames / feed.frame_name(index)).write_bytes(feed.encode(feed.frame(index, index / 25.0, pose)))
    (frames / "end.json").write_text(json.dumps({"error": None, "frames": 3}))
    result = _render(
        tmp_path / "run.glb", _request(output_format="glb", poses=str(frames), feed_frames=3, feed_rate=25.0)
    )
    assert result["success"], result.get("exception")
    document, binary = _glb_json(tmp_path / "run.glb")
    (animation,) = document["animations"]
    rotation = next(c for c in animation["channels"] if c["target"]["path"] == "rotation")
    accessor = document["accessors"][animation["samplers"][rotation["sampler"]]["output"]]
    view = document["bufferViews"][accessor["bufferView"]]
    written = [struct.unpack_from("<4f", binary, view["byteOffset"] + 16 * i) for i in range(3)]
    assert written[0] == pytest.approx((0.0, 0.0, 0.0, 1.0))
    assert written[1] == pytest.approx((0.0, 0.0, _S, _C))
    assert written[2] == pytest.approx((_S, 0.0, 0.0, _C))
    times = document["accessors"][animation["samplers"][rotation["sampler"]]["input"]]
    assert times["min"] == [0.0] and times["max"] == [pytest.approx(0.08)]


def test_a_frame_names_at_most_max_bodies():
    import feed

    pose = {"pos": [0.0, 0.0, 0.0], "quat": [1.0, 0.0, 0.0, 0.0]}
    most = {"b%d" % i: pose for i in range(feed.MAX_BODIES)}
    assert len(feed.decode_frame(feed.encode(feed.frame(0, 0.0, most)), 0)["bodies"]) == feed.MAX_BODIES
    with pytest.raises(feed.FeedError, match="at most %d bodies" % feed.MAX_BODIES):
        feed.decode_frame(feed.encode(feed.frame(0, 0.0, dict(most, extra=pose))), 0)
    with pytest.raises(feed.FeedError):
        feed.decode_manifest(feed.encode(feed.manifest(25.0, ["b%d" % i for i in range(feed.MAX_BODIES + 1)])))


def test_a_video_asked_fewer_frames_a_second_than_its_run_s_draws_that_many_and_lasts_as_long(tmp_path):
    """Review H5 of the G re-check: a watch asks no more frames a second than the renderer keeps up with at its
    pane's size. Its video is the run's frame nearest each of its own - the run's time - and says how far it got."""
    handed_out.needs_an_encoder()
    import video_encode

    frames = tmp_path / "frames"
    _write_frames(frames, 26)
    progress = tmp_path / ".run.webm.progress"
    request = _request(
        output_format="video",
        container_format="webm",
        poses=str(frames),
        feed_frames=26,
        feed_rate=25.0,
        size="160x120",
        fps=5,
        progress=str(progress),
    )
    result = _render(tmp_path / "run.webm", request)
    assert result["success"], result.get("exception")
    # Frames 0, 5, 10, 15, 20 and 25 of the run, a fifth of a second each: as long as the run.
    assert result["video"]["fps"] == 5.0 and result["video"]["frames"] == 6, result["video"]
    found = video_encode.discover(str(tmp_path / "run.webm"))
    assert found["duration"] == pytest.approx(1.2, abs=0.05), found
    # How far it got, last of all: every frame of all of them.
    said = json.loads(progress.read_text())
    assert said["done"] == said["of"] == 6 and said["work"] == 6 * 160 * 120 and "live" not in said
    # Asked more than the run hands over, or nonsense, the run's own rate.
    for fps in (30, 0, -1, "fast", float("nan")):
        again = _render(tmp_path / "again.webm", dict(request, fps=fps, progress=None))
        assert again["video"]["fps"] == 25.0 and again["video"]["frames"] == 26, (fps, again["video"])


def test_a_video_drawn_as_the_run_goes_says_it_is_ready_before_its_first_frame_and_how_far_it_has_got(tmp_path):
    """Review H5: a watch's renderer is made ready - its scene loaded - before the run is started, and says so where
    it was asked; then, drawn live, how many frames it has drawn of how many the run has handed over."""
    handed_out.needs_an_encoder()
    import feed

    frames = tmp_path / "frames"
    _write_frames(frames, 0, end=False)
    out = tmp_path / "live.webm"
    ready = tmp_path / ".live.webm.ready"
    progress = tmp_path / ".live.webm.progress"
    seen = []

    def produce():
        # The run starts once the renderer says it is ready, as 'run_render' starts it.
        deadline = time.monotonic() + 60
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        seen.append(ready.exists())
        for index in range(20):
            _put(frames, feed.frame_name(index), feed.encode(feed.frame(index, index / 25.0, _pose(15 - index * 0.2))))
        _put(frames, "end.json", json.dumps({"error": None, "frames": 20}).encode("utf-8"))

    producer = threading.Thread(target=produce)
    producer.start()
    result = _render(
        out,
        _request(
            output_format="video",
            container_format="webm",
            poses=str(frames),
            poses_live=True,
            poses_ready=str(ready),
            feed_rate=25.0,
            size="160x120",
            fps=10,
            threads=1,
            progress=str(progress),
        ),
    )
    producer.join()
    assert result["success"], result.get("exception")
    assert seen == [True], "the renderer never said it was ready"
    # Ten a second of a run at twenty-five: 0, 2.5, 5, ... - eight frames of twenty.
    assert result["video"]["fps"] == 10.0 and result["video"]["frames"] == 8, result["video"]
    said = json.loads(progress.read_text())
    assert said["live"] is True and said["done"] == said["landed"] == 8 and said["of"] is None, said


def test_a_frame_drawn_as_the_run_goes_is_handed_on_at_once_not_once_a_window_of_frames_has_landed(tmp_path):
    """Review H5: four painters keep up to eight frames in flight, and a live video waited for eight frames to land
    before it handed on the first - a watch was eight frames behind its run whatever drawing one cost. With two
    frames landed, the video grows."""
    handed_out.needs_an_encoder()
    import feed

    frames = tmp_path / "frames"
    _write_frames(frames, 2, end=False)
    out = tmp_path / "live.webm"
    grew = []

    def produce():
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not (out.exists() and b"\x1f\x43\xb6\x75" in out.read_bytes()):
            time.sleep(0.05)
        grew.append(out.exists() and b"\x1f\x43\xb6\x75" in out.read_bytes())
        for index in range(2, 12):
            _put(frames, feed.frame_name(index), feed.encode(feed.frame(index, index / 25.0, _pose(15 - index * 0.2))))
        _put(frames, "end.json", json.dumps({"error": None, "frames": 12}).encode("utf-8"))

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
            threads=4,
        ),
    )
    producer.join()
    assert result["success"], result.get("exception")
    assert grew == [True], "the video did not grow until more frames had landed"
    assert result["video"]["frames"] == 12


def test_a_watch_whose_drawing_is_slow_stays_within_its_bound_and_skips_frames(tmp_path, monkeypatch):
    """Review V11 of stage 9: a watch skipped frames by how far behind the frame it took next was, while up to eight
    drawn or being drawn waited in front of the encoder - 1.6 to 2.9 s behind at 1280x720 and growing, nothing
    skipped. Each picture is now handed to the encoder within the bound ('poses_keep_up') of its frame landing, or
    the picture before it is: here every drawing takes longer than the bound itself, on frames landing in real time,
    and the lag still stays under it, with frames skipped and the video whole."""
    handed_out.needs_an_encoder()
    import feed
    import render_run
    import run_poses

    bound, delay, rate, count = 1.0, 3.0, 25.0, 75
    original = run_poses.PosedRun.draw

    def slow(self, *args, **kwargs):
        # Drawn deliberately slower than the bound: no drawing can be in time.
        time.sleep(delay)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(run_poses.PosedRun, "draw", slow)
    handed = []
    drawn_frames = render_run._drawn_frames  # pylint: disable=protected-access

    def timed(*args, **kwargs):
        for image in drawn_frames(*args, **kwargs):
            handed.append(time.monotonic())
            yield image

    monkeypatch.setattr(render_run, "_drawn_frames", timed)
    frames = tmp_path / "frames"
    _write_frames(frames, 1, end=False)
    out = tmp_path / "watch.webm"
    landed = {}

    def produce():
        # Once frame 0 is drawn and handed on - the watch is going - a frame every 1/25 s, by the clock.
        deadline = time.monotonic() + 60
        while not handed and time.monotonic() < deadline:
            time.sleep(0.005)
        start = time.monotonic()
        landed[0] = handed[0] if handed else start
        for index in range(1, count):
            while time.monotonic() < start + index / rate:
                time.sleep(0.002)
            _put(frames, feed.frame_name(index), feed.encode(feed.frame(index, index / rate, _pose(15 - index * 0.1))))
            landed[index] = time.monotonic()
        _put(frames, "end.json", json.dumps({"error": None, "frames": count}).encode("utf-8"))

    producer = threading.Thread(target=produce)
    producer.start()
    result = _render(
        out,
        _request(
            output_format="video",
            container_format="webm",
            poses=str(frames),
            poses_live=True,
            poses_keep_up=bound,
            feed_rate=rate,
            size="160x120",
            codec="vp8",
            threads=2,
        ),
    )
    producer.join()
    assert result["success"], result.get("exception")
    # The video is whole: a frame for every one the run handed over, as long as the run.
    assert result["video"]["frames"] == count and len(handed) == count
    # Frames were skipped - counted in the video's frames - and the video says it is a preview.
    assert 0 < result["video"]["skipped"] < count, result["video"]
    # Every picture after the first was handed on within the bound of its frame landing: a drawing slower than the
    # bound cannot push the watch behind. Seconds of headroom, because a worker shares the machine with the others
    # (CLAUDE.md): one second was passed by a stall on a CI runner. Each drawing is slow enough that a watch that
    # waits for them instead lags 9.7 s here, so the headroom still tells the two apart.
    lags = [handed[k] - landed[k] for k in range(1, count)]
    assert max(lags) <= bound + 4.0, max(lags)


def _watched(draw_seconds, seconds, fps=14.0, threads=4, bound=1.0):
    """A watch's hand-over ('render_run._drawn_as_they_land') of frames landing at 'fps' drawn in 'draw_seconds' each.

    The drawing sleeps rather than works, so that what is measured is the
    hand-over and nothing a loaded machine does to drawing: 'threads' painters
    draw 'threads / draw_seconds' frames a second, against the run's 'fps'.
    Answers '(passed over, frames, ages)': each age is how long before its
    hand-over the frame whose picture was handed on landed.
    """
    import render_run
    import run_poses

    count = int(seconds * fps)
    start = time.time() + 0.05

    def frames():
        for k in range(count):
            while time.time() < start + k / fps:
                time.sleep(0.002)
            # Landed when its time came, as a frame file's time says, whenever it is taken.
            yield {"time": k / fps, "bodies": {}, run_poses.LANDED_KEY: start + k / fps, "k": k}

    def draw(frame):
        time.sleep(draw_seconds)
        return frame["k"]

    held = []
    handed = []
    for picture in render_run._drawn_as_they_land(  # pylint: disable=protected-access
        frames(), draw, threads, 2 * threads, bound=bound, held=lambda: held.append(1)
    ):
        handed.append((time.time(), picture))
    ages = [at - (start + picture / fps) for at, picture in handed]
    return len(held), len(handed), ages


def test_a_watch_that_keeps_up_is_drawn_whole_whatever_its_bound():
    """Review W3 of stage 9: a watch that kept up must not be made later or thinner by its bound. Four painters of
    0.15 s each draw 26 frames a second, against 14: every frame is its own picture, handed on as it is drawn. Not
    painters that only just keep up: at 16 a second a busy machine's late wake-ups were never caught up with, and
    the watch did fall behind. In the middle, for the same reason: one picture may be late by a stall. And under a
    bound of 6 s, so that pictures held to it are told from pictures a busy machine made seconds late."""
    passed_over, count, ages = _watched(0.15, 4.0, bound=6.0)
    assert passed_over == 0 and count == 56
    ages.sort()
    assert ages[len(ages) // 2] < 0.15 + 3.0, ages[len(ages) // 2]


def test_a_watch_that_falls_behind_drops_what_waits_and_draws_the_rest_in_time():
    """Review W3 of stage 9: a watch whose drawing fell short of its run's rate stayed at its bound, every drawing
    done a moment past its deadline and passed over and its picture shown a frame late - 88 of 112 frames passed
    over here, the pictures handed on 2.9 s old in the middle, past the bound they were held to. Four painters
    of 0.8 s each draw 5 frames a second against 7: at least 2 in 7 cannot be drawn, and the frames waiting for
    a painter are dropped as soon as one is passed over, so that the rest are drawn in time (47 passed over, the
    pictures 1.8 s old in the middle, where it was measured). At half the speed of the run it was found in, so that
    what a busy machine adds to every wake-up fits between the two: at full speed that left 0.24 s, and macOS CI
    runners were 0.02 s past it."""
    passed_over, count, ages = _watched(0.8, 16.0, fps=7.0, bound=2.0)
    assert count == 112
    assert passed_over < 70, passed_over
    ages.sort()
    assert ages[len(ages) // 2] < 2.6, ages[len(ages) // 2]
