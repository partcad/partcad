#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The feed's rules, held of both copies: PartCAD's ('partcad_utils.feed') and the sandbox's.

The producer's end of a feed runs in a plugin's sandbox, which cannot import
'partcad_utils', so it imports 'src/partcad/wrappers/feed.py' - a byte-identical
copy ('test_feed.test_the_sandbox_s_copy_is_byte_identical'). The other tests
of the feed import PartCAD's; the copy a plugin runs was reached only from
inside a sandbox. Every test here runs once against each, imported the way each
is: PartCAD's as a package module, the sandbox's by its path.

What is held is the whole of a feed's grammar: what a producer writes (a
manifest once, frames at the rate, the bound said once, a spool it cannot write
stopping the feed and not the run) and every way a frame, a manifest, a cut or a
mesh frame is refused when it is not one.
"""

import importlib.util
import json
import math
import os
import sys

import pytest

import partcad
from partcad_utils import feed as partcad_feed


def _sandbox_copy():
    path = os.path.join(os.path.dirname(partcad.__file__), "wrappers", "feed.py")
    spec = importlib.util.spec_from_file_location("partcad_sandbox_feed_copy", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SANDBOX_FEED = _sandbox_copy()


@pytest.fixture(params=[partcad_feed, SANDBOX_FEED], ids=["partcad_utils", "sandbox"])
def feed(request):
    return request.param


def _bodies(z=10.0):
    return {"block": {"pos": [0.0, 0.0, z], "quat": [1.0, 0.0, 0.0, 0.0]}}


def _request(feed, spool, **asked):
    return {feed.REQUEST_KEY: {feed.SPOOL: str(spool), **asked}}


# -- what a request asks for -------------------------------------------------


def test_a_request_asks_for_no_feed_unless_it_names_a_spool(feed):
    assert feed.requested(None) is None
    assert feed.requested({}) is None
    assert feed.requested({feed.REQUEST_KEY: "yes"}) is None
    assert feed.requested({feed.REQUEST_KEY: {feed.RATE: 10}}) is None


def test_what_a_request_asks_of_a_feed_is_taken_within_its_bounds(feed):
    asked = feed.requested({feed.REQUEST_KEY: {feed.SPOOL: "/spool", feed.RATE: 10, feed.LIMIT: 5}})
    assert asked == {feed.SPOOL: "/spool", feed.KIND: feed.POSES, feed.RATE: 10.0, feed.LIMIT: 5}
    # The spool the runtime put the request's on wins over the one the request names.
    moved = feed.requested({feed.SPOOL_KEY: "/moved", feed.REQUEST_KEY: {feed.SPOOL: "/spool"}})
    assert moved[feed.SPOOL] == "/moved"
    for rate in ("fast", [1], float("nan"), float("inf"), -3, 0):
        assert feed.requested(_request(feed, "/s", rate=rate))[feed.RATE] == feed.DEFAULT_RATE, rate
    assert feed.requested(_request(feed, "/s", rate=feed.MAX_RATE * 10))[feed.RATE] == feed.MAX_RATE
    for limit in (True, 0, -1, 2.5, "3", feed.MAX_FRAMES + 1):
        assert feed.requested(_request(feed, "/s", limit=limit))[feed.LIMIT] == feed.MAX_FRAMES, limit
    assert feed.requested(_request(feed, "/s", kind=feed.MESH))[feed.KIND] == feed.MESH
    assert feed.requested(_request(feed, "/s", kind="video"))[feed.KIND] == feed.POSES


def test_an_event_is_one_of_a_feed_s_four(feed):
    assert feed.event(feed.FRAME_EVENT, index=3, time=0.1) == {"kind": feed.FRAME_EVENT, "index": 3, "time": 0.1}
    with pytest.raises(feed.FeedError, match="one of feed_start, feed_frame, feed_video, feed_end"):
        feed.event("feed_middle")


# -- the producer of a poses feed ---------------------------------------------


def test_a_producer_writes_a_manifest_once_then_frames_at_its_rate(feed, tmp_path):
    producer = feed.Producer(_request(feed, tmp_path, rate=10))
    assert producer.active
    time, written = 0.0, []
    while time < 0.35:
        if producer.due(time):
            producer.frame(time, _bodies(time), joints={"hinge": 0.5})
            written.append(round(time, 3))
        time += 0.002
    assert written == [0.0, 0.1, 0.2, 0.3]
    # The manifest is written from the first frame's bodies, and only once.
    producer.manifest(["other"])
    assert feed.decode_manifest((tmp_path / feed.MANIFEST).read_bytes())["bodies"] == ["block"]
    first = feed.decode_frame((tmp_path / feed.frame_name(0)).read_bytes(), 0)
    assert first["joints"] == {"hinge": 0.5}
    assert not [name for name in os.listdir(tmp_path) if feed.is_partial(name)]


def test_a_producer_bound_says_once_where_it_stopped(feed, tmp_path):
    producer = feed.Producer(_request(feed, tmp_path, rate=10, limit=2))
    for time in (0.0, 0.1):
        assert producer.due(time)
        producer.frame(time, _bodies())
    assert not producer.due(0.2)
    producer.frame(0.3, _bodies())
    assert producer.cut == 0.2
    assert feed.decode_cut((tmp_path / feed.CUT).read_bytes()) == {"version": feed.VERSION, "frames": 2, "time": 0.2}
    assert sorted(os.listdir(tmp_path)) == sorted([feed.MANIFEST, feed.CUT, feed.frame_name(0), feed.frame_name(1)])


def test_a_producer_without_a_feed_does_nothing(feed, tmp_path):
    idle = feed.Producer({})
    assert not idle.active
    assert not idle.due(1.0)
    idle.manifest(["block"])
    idle.frame(0.0, _bodies())
    idle.mesh_frame(0.0, [(0, 0, 0)])
    assert idle.count == 0 and idle.problem is None


def test_a_spool_that_cannot_be_written_stops_the_feed_and_not_the_run(feed, tmp_path):
    missing = tmp_path / "gone"
    producer = feed.Producer(_request(feed, missing))
    producer.frame(0.0, _bodies())
    assert not producer.active
    assert producer.problem.startswith("the feed could not be written: ")
    producer.frame(0.1, _bodies())
    assert producer.count == 0

    # A frame that is no frame stops the feed there, said with its number.
    broken = feed.Producer(_request(feed, tmp_path))
    broken.frame(0.0, _bodies())
    broken.frame(0.04, {"block": {"pos": [float("nan")] * 3, "quat": [1, 0, 0, 0]}})
    assert broken.problem.startswith("the feed stopped at frame 1: ")
    assert broken.count == 1


def test_a_bound_that_cannot_be_said_is_said_as_the_problem(feed, tmp_path):
    producer = feed.Producer(_request(feed, tmp_path, limit=1))
    producer.frame(0.0, _bodies())
    os.mkdir(tmp_path / feed.CUT)  # what the cut is written over is a directory
    producer.frame(1.0, _bodies())
    assert producer.cut == 1.0
    assert producer.problem.startswith("the feed could not say where its bound stopped it: ")
    producer.due(2.0)  # said once, and not again
    assert producer.cut == 1.0


# -- the producer of a mesh feed ---------------------------------------------


def test_a_mesh_producer_writes_frames_a_reader_holds_to_their_sizes(feed, tmp_path):
    producer = feed.Producer(_request(feed, tmp_path, kind=feed.MESH, limit=2))
    points = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    producer.mesh_frame(0.0, points, triangles=[(0, 1, 2)], values=[0.0, 0.5, 1.0], colours=[(255, 0, 0)] * 3)
    producer.mesh_frame(0.04, points, values=[1.0, 2.0, 3.0])
    producer.mesh_frame(0.08, points)
    assert producer.count == 2 and producer.cut == 0.08
    assert feed.decode_manifest((tmp_path / feed.MANIFEST).read_bytes())["kind"] == feed.MESH
    path = tmp_path / feed.mesh_frame_name(0)
    with open(path, "rb") as stream:
        header = feed.read_mesh_header(stream, 0, os.path.getsize(path))
    assert header["points"] == 3 and header["triangles"] == 1 and header["values"] and header["colours"]
    data = path.read_bytes()
    at, size = feed.mesh_sizes(header)["colours"]
    assert data[at : at + size] == bytes([255, 0, 0, 255]) * 3  # RGB is written as opaque RGBA
    assert feed.frame_index(feed.mesh_frame_name(1), feed.MESH) == 1
    assert feed.frame_index(feed.mesh_frame_name(1)) is None


def test_a_mesh_producer_that_cannot_write_stops_there(feed, tmp_path):
    producer = feed.Producer(_request(feed, tmp_path / "gone", kind=feed.MESH))
    producer.mesh_frame(0.0, [(0, 0, 0)])
    assert producer.problem.startswith("the feed could not be written: ")

    broken = feed.Producer(_request(feed, tmp_path, kind=feed.MESH))
    broken.mesh_frame(0.0, [(0, 0, 0)])
    broken.mesh_frame(0.04, [])  # no points is no mesh frame
    assert broken.problem.startswith("the feed stopped at frame 1: ")


def test_a_mesh_frame_is_written_from_arrays_as_from_sequences(feed):
    numpy = pytest.importorskip("numpy")
    points = numpy.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    rgb = numpy.array([[0, 255, 0]] * 3, dtype=numpy.uint8)
    from_arrays = feed.encode_mesh_frame(0, 0.5, points, numpy.array([[0, 1, 2]]), numpy.array([0.0, 1.0, 2.0]), rgb)
    from_lists = feed.encode_mesh_frame(0, 0.5, points.tolist(), [(0, 1, 2)], [0.0, 1.0, 2.0], [(0, 255, 0, 255)] * 3)
    assert from_arrays == from_lists
    header = feed.decode_mesh_header(from_lists, 0, len(from_lists))
    assert header["time"] == 0.5


def test_a_mesh_frame_s_arrays_are_held_to_its_points(feed):
    with pytest.raises(feed.FeedError, match="each of the points is 3 numbers"):
        feed.encode_mesh_frame(0, 0.0, [(0, 0)])
    with pytest.raises(feed.FeedError, match="three numbers each, and there is at least one"):
        feed.encode_mesh_frame(0, 0.0, [0.0, 1.0])
    with pytest.raises(feed.FeedError, match="a value for each of its 2 points"):
        feed.encode_mesh_frame(0, 0.0, [(0, 0, 0), (1, 1, 1)], values=[1.0])
    with pytest.raises(feed.FeedError, match="a colour for each of its 2 points"):
        feed.encode_mesh_frame(0, 0.0, [(0, 0, 0), (1, 1, 1)], colours=[(1, 2, 3)])


# -- what a reader refuses ----------------------------------------------------


def _frame(**overrides):
    found = {"index": 0, "time": 0.0, "bodies": _bodies()}
    found.update(overrides)
    return json.dumps(found).encode()


NOT_FRAMES = [
    (b"[" * (1 << 20) + b"]", "a frame is at most"),
    (b"\xff\xfe", "a frame is JSON"),
    (b"[]", "a frame is a JSON object"),
    (_frame(index=True), "a frame says its number"),
    (_frame(index=1), "the frame named 0 says it is frame 1"),
    (_frame(time=-1), "a frame's time is nought or more"),
    (_frame(time=1e12), "a number of seconds from"),
    (_frame(time="soon"), "a frame's time is a finite number, not 'soon'"),
    (_frame(bodies=[]), "where each of at most"),
    (_frame(bodies={"": _bodies()["block"]}), "a body is a name of 1 to"),
    (_frame(bodies={"block": [0, 0, 0]}), "is its 'pos' and its 'quat'"),
    (_frame(bodies={"block": {"pos": [0, 0, 0], "quat": [0, 0, 0, 0]}}), "is no rotation"),
    (_frame(bodies={"block": {"pos": [0, 0], "quat": [1, 0, 0, 0]}}), "is 3 numbers"),
]


@pytest.mark.parametrize("data, said", NOT_FRAMES, ids=[said for _, said in NOT_FRAMES])
def test_what_is_no_frame_is_refused_and_said(feed, data, said):
    with pytest.raises(feed.FeedError, match=said):
        feed.decode_frame(data, 0)


def test_a_frame_keeps_the_joints_it_can_and_leaves_out_the_rest(feed):
    joints = {"hinge": 0.5, "ball": [1, 2, 3, 4, 5, 6, 7], "": 1.0, "bad": "x", "nan": float("inf")}
    decoded = feed.decode_frame(json.dumps({**json.loads(_frame()), "joints": joints}).encode())
    assert decoded["joints"] == {"hinge": 0.5, "ball": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]}
    unkept = feed.decode_frame(_frame(joints={"bad": "x"}))
    assert "joints" not in unkept


NOT_CUTS = [
    (b" " * (partcad_feed.MAX_CUT_BYTES + 1), "at most 4096 bytes"),
    (b"{", "what a producer says of its bound is JSON"),
    (b"3", "is a JSON object"),
    (json.dumps({"frames": True, "time": 1}).encode(), "stops after 1 to"),
    (json.dumps({"frames": 0, "time": 1}).encode(), "stops after 1 to"),
    (json.dumps({"frames": 2, "time": -1}).encode(), "stops at a time from nought"),
]


@pytest.mark.parametrize("data, said", NOT_CUTS, ids=[said for _, said in NOT_CUTS])
def test_what_is_no_cut_is_refused_and_said(feed, data, said):
    with pytest.raises(feed.FeedError, match=said):
        feed.decode_cut(data)


def _manifest(feed, **change):
    found = feed.manifest(25, ["block"])
    found.update(change)
    return feed.encode(found)


@pytest.mark.parametrize(
    "change, said",
    [
        ({"version": 2}, "of version 1, not 2"),
        ({"kind": "video"}, "a feed is one of poses, mesh, not 'video'"),
        ({"rate": 0}, "more than nought and at most"),
        ({"unit": "in"}, "positions are in mm, not 'in'"),
        ({"bodies": "block"}, "names at most"),
        ({"added": [{"kind": "volcano"}]}, "what a producer added to the scene is one of"),
        ({"kind": "mesh", "value": "stress"}, "what a mesh feed's values are is"),
        ({"kind": "mesh", "value": {"name": ""}}, "what a mesh feed's values are is a name"),
        ({"kind": "mesh", "value": {"name": "stress", "unit": 3}}, "the unit of a mesh feed's values is a name"),
    ],
)
def test_what_is_no_manifest_is_refused_and_said(feed, change, said):
    with pytest.raises(feed.FeedError, match=said):
        feed.decode_manifest(_manifest(feed, **change))


def test_a_manifest_that_is_no_json_object_is_refused(feed):
    for data, said in (
        (b" " * (feed.MAX_MANIFEST_BYTES + 1), "is at most"),
        (b"\xff", "is JSON"),
        (b"[]", "is a JSON object"),
    ):
        with pytest.raises(feed.FeedError, match="a feed's manifest " + said):
            feed.decode_manifest(data)


def test_a_manifest_keeps_what_it_says_of_the_run_and_of_a_mesh_feed_s_values(feed):
    decoded = feed.decode_manifest(
        _manifest(feed, kind="mesh", timestep=0.002, gravity=[0, 0, -9.81], value={"name": "stress", "unit": "MPa"})
    )
    assert decoded["timestep"] == 0.002 and decoded["gravity"] == [0, 0, -9.81]
    assert decoded["value"] == {"name": "stress", "unit": "MPa"}
    assert feed.decode_manifest(_manifest(feed, kind="mesh", value={"name": "strain"}))["value"] == {"name": "strain"}


def _mesh_header(feed, header, length=None):
    text = json.dumps(header).encode()
    text += b" " * (-len(text) % 4)
    return feed.MESH_MAGIC + (len(text) if length is None else length).to_bytes(4, "little") + text


@pytest.mark.parametrize(
    "header, said",
    [
        ([], "is a JSON object"),
        ({"index": -1, "time": 0, "points": 1}, "a frame says its number"),
        ({"index": 1, "time": 0, "points": 1}, "the frame named 0 says it is frame 1"),
        ({"index": 0, "time": -2, "points": 1}, "a frame's time is nought or more"),
        ({"index": 0, "time": 0, "points": True}, "a mesh frame's points is a whole number"),
        ({"index": 0, "time": 0, "points": 1, "values": "yes"}, "'values' is true or false"),
        ({"index": 0, "time": 0, "points": 0}, "a mesh frame has points"),
    ],
)
def test_what_is_no_mesh_frame_header_is_refused_and_said(feed, header, said):
    with pytest.raises(feed.FeedError, match=said):
        feed.decode_mesh_header(_mesh_header(feed, header), 0)


def test_a_mesh_frame_is_refused_by_its_size_and_its_header_s_length_before_it_is_read(feed):
    good = feed.encode_mesh_frame(0, 0.0, [(0, 0, 0)], values=[1.0], colours=[(1, 2, 3, 4)])
    with pytest.raises(feed.FeedError, match="at most %d bytes" % feed.MAX_MESH_FRAME_BYTES):
        feed.decode_mesh_header(good, 0, feed.MAX_MESH_FRAME_BYTES + 1)
    with pytest.raises(feed.FeedError, match="begins with"):
        feed.decode_mesh_header(b"PCMESH", 0)
    for length in (0, 6, feed.MAX_MESH_HEADER + 4):
        with pytest.raises(feed.FeedError, match="a multiple of 4, not %d" % length):
            feed.decode_mesh_header(feed.MESH_MAGIC + length.to_bytes(4, "little"), 0)
    with pytest.raises(feed.FeedError, match="the frame ends before it does"):
        feed.decode_mesh_header(feed.MESH_MAGIC + (8).to_bytes(4, "little") + b"{}", 0)
    with pytest.raises(feed.FeedError, match="header is JSON"):
        feed.decode_mesh_header(feed.MESH_MAGIC + (4).to_bytes(4, "little") + b"\xff\xff\xff\xff", 0)
    with pytest.raises(feed.FeedError, match="1 points, a value each, a colour each and 0 triangles is"):
        feed.decode_mesh_header(good, 0, len(good) + 1)


# -- what a reader opens -------------------------------------------------------


def test_only_a_regular_file_is_opened_as_a_frame(feed, tmp_path):
    frame = tmp_path / feed.frame_name(0)
    frame.write_bytes(_frame())
    with feed.open_frame(str(frame)) as opened:
        assert opened.read() == _frame()
    assert feed.open_frame(str(tmp_path / "missing")) is None
    assert feed.open_frame(str(tmp_path)) is None
    if hasattr(os, "mkfifo"):
        os.mkfifo(tmp_path / "pipe")
        assert feed.open_frame(str(tmp_path / "pipe")) is None
    if sys.platform != "win32":
        os.symlink(frame, tmp_path / "link")
        assert feed.open_frame(str(tmp_path / "link")) is None


def test_a_message_quotes_what_it_was_handed_cut_to_its_limit(feed):
    assert feed.quote("x" * 200).endswith("... (202 characters)")
    assert feed.quote(b"\x00") == "b'\\x00'"
    assert feed.quote(math.inf) == "inf"
