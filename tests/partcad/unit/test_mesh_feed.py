#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A mesh feed (docs/design/export-and-render.md, 4.2): points that move, taken out of a spool as a poses feed is.

What the poses feed holds to holds here - frames written atomically under their
numbers, taken in order and forward in time, a spool's strays and links and
FIFOs refused - with one rule of its own: the daemon reads no array of a mesh
frame (review N1). Of each frame it reads the header, which bounds the counts by
name and says how long the file has to be; the frame goes into the cache as a
file and comes out of it into the directory a drawing reads, a piece at a time.
"""

import asyncio
import io
import math
import os
import struct
import types

import fifo_watchdog  # noqa: E402  (beside this file, as 'test_sim_check' is)
import pytest
from test_sim_check import _cache  # noqa: E402  (the stub's cache of its own)

from partcad import feeds
from partcad_utils import feed as pc_feed


@pytest.fixture
def spool(tmp_path):
    ctx = types.SimpleNamespace(user_config=types.SimpleNamespace(internal_state_dir=str(tmp_path / "state")))
    with feeds.Spool(ctx, "mesh", kind=pc_feed.MESH) as made:
        yield made


def _plate(bend, n=4):
    """A plate of n x n points, 30 mm a side, bent by 'bend' mm at its far edge; its triangles; a value a point."""
    points, values = [], []
    for j in range(n):
        for i in range(n):
            x, y = 30.0 * i / (n - 1), 30.0 * j / (n - 1)
            points.append((x, y, bend * (x / 30.0) ** 2))
            values.append(bend * x)
    triangles = []
    for j in range(n - 1):
        for i in range(n - 1):
            a = j * n + i
            triangles += [(a, a + 1, a + n), (a + 1, a + n + 1, a + n)]
    return points, triangles, values


def _write(spool, index, time, triangles=True, bend=None, n=4, **kwargs):
    points, tris, values = _plate(index if bend is None else bend, n=n)
    data = pc_feed.encode_mesh_frame(index, time, points, tris if triangles else None, values=values, **kwargs)
    spool.put(pc_feed.mesh_frame_name(index), data, atomic=True)
    return data


def _manifest(spool):
    data = pc_feed.encode(pc_feed.manifest(25.0, kind=pc_feed.MESH, value={"name": "bend", "unit": "mm"}))
    spool.put(pc_feed.MANIFEST, data, atomic=True)


def _taken(spool, final=False):
    """What a drain took: '[(index, header)]', each frame's handle closed and the frame removed, as a run does."""
    found = spool.drain(final=final)
    for _index, _header, frame in found:
        frame.close()
        spool.remove_taken(frame.name)
    return [(index, header) for index, header, _frame in found]


def test_a_mesh_frame_is_written_and_read_back_by_its_header_alone():
    points, triangles, values = _plate(2.0)
    data = pc_feed.encode_mesh_frame(7, 0.28, points, triangles, values=values, colours=[(255, 0, 0)] * 16)
    stream = io.BytesIO(data)
    header = pc_feed.read_mesh_header(stream, 7, len(data))
    # Its header read and nothing past it (review V9 of stage 9: as much as the longest header could be was read).
    assert stream.tell() == len(pc_feed.MESH_MAGIC) + 4 + header["header_bytes"] < pc_feed.mesh_sizes(header)["end"]
    assert {k: header[k] for k in ("index", "time", "points", "triangles", "values", "colours")} == {
        "index": 7,
        "time": 0.28,
        "points": 16,
        "triangles": 18,
        "values": True,
        "colours": True,
    }
    sizes = pc_feed.mesh_sizes(header)
    assert sizes["end"] == len(data)
    # The arrays are where the header says, little-endian, a colour RGBA.
    at, size = sizes["points"]
    assert struct.unpack("<3f", data[at + 12 : at + 24]) == pytest.approx(points[1])
    at, size = sizes["triangles"]
    assert struct.unpack("<3I", data[at : at + 12]) == triangles[0]
    at, size = sizes["colours"]
    assert data[at : at + 4] == bytes([255, 0, 0, 255])
    # A whole number of 4 bytes before every array.
    assert all(offset % 4 == 0 for offset, _size in (sizes[k] for k in ("points", "values", "colours", "triangles")))


@pytest.mark.parametrize(
    "spoil, said",
    [
        (lambda d: b"NOTAMESH" + d[8:], "begins with"),
        (lambda d: d + b"\0\0\0\0", "is 16"),  # more bytes than its counts say
        (lambda d: d[:-4], "this one is"),  # fewer
        (lambda d: d[:8] + (8192).to_bytes(4, "little") + d[12:], "header is 4 to 4096 bytes"),
        (lambda d: d[:8] + (6).to_bytes(4, "little") + d[12:], "a multiple of 4"),
    ],
)
def test_a_file_that_is_no_mesh_frame_is_refused_by_what_its_first_bytes_and_its_length_say(spoil, said):
    points, triangles, values = _plate(1.0)
    data = spoil(pc_feed.encode_mesh_frame(0, 0.0, points, triangles, values=values))
    with pytest.raises(pc_feed.FeedError) as raised:
        pc_feed.read_mesh_header(io.BytesIO(data), 0, len(data))
    assert said in str(raised.value) or "bytes" in str(raised.value), raised.value


def _with_header(header: dict, tail=b"") -> bytes:
    import json

    text = json.dumps(header).encode()
    text += b" " * (-len(text) % 4)
    return pc_feed.MESH_MAGIC + len(text).to_bytes(4, "little") + text + tail


@pytest.mark.parametrize(
    "header, said",
    [
        ({"index": 0, "time": float("nan"), "points": 3}, "finite number"),
        ({"index": 0, "time": float("inf"), "points": 3}, "finite number"),
        ({"index": 0, "time": -1.0, "points": 3}, "nought or more"),
        ({"index": 0, "time": 1e300, "points": 3}, "a number of seconds from -1e+09 to 1e+09, not 1e+300"),
        ({"index": 0, "time": 0.0, "points": pc_feed.MAX_POINTS + 1}, "points is a whole number from 0 to"),
        ({"index": 0, "time": 0.0, "points": 3, "triangles": pc_feed.MAX_TRIANGLES + 1}, "triangles is a whole"),
        ({"index": 0, "time": 0.0, "points": -3}, "points is a whole number"),
        ({"index": 0, "time": 0.0, "points": 2.5}, "points is a whole number"),
        ({"index": 0, "time": 0.0, "points": True}, "points is a whole number"),
        ({"index": 0, "time": 0.0, "points": 0}, "has points"),
        ({"index": 0, "time": 0.0, "points": 3, "values": "yes"}, "true or false"),
        ({"index": 1, "time": 0.0, "points": 3}, "says it is frame 1"),
        ({"time": 0.0, "points": 3}, "says its number"),
    ],
)
def test_the_counts_are_bounded_by_name_before_anything_past_the_header_is_looked_at(header, said):
    """A count past its bound is refused from the header: the arrays it claims are never reached."""
    data = _with_header(header)
    with pytest.raises(pc_feed.FeedError) as raised:
        # The length said is the huge one the counts would need: nothing reads it.
        pc_feed.decode_mesh_header(data, 0, pc_feed.MAX_MESH_FRAME_BYTES)
    assert said in str(raised.value), raised.value


def test_a_mesh_frame_longer_than_any_may_be_is_refused_by_its_length_before_its_header_is_read():
    with pytest.raises(pc_feed.FeedError, match="at most"):
        pc_feed.decode_mesh_header(b"", 0, pc_feed.MAX_MESH_FRAME_BYTES + 1)


def test_frames_are_taken_by_their_headers_in_order_and_the_arrays_stay_unread(spool, monkeypatch):
    _manifest(spool)
    # Frames of 1,600 points: many times what a header is.
    sizes = [len(_write(spool, index, index / 25.0, triangles=index == 0, n=40)) for index in range(3)]
    assert min(sizes) > 4 * (len(pc_feed.MESH_MAGIC) + 4 + pc_feed.MAX_MESH_HEADER)
    read = []
    opened = feeds.records.open_file

    class Spy(io.BufferedReader):
        def read(self, size=-1):
            data = super().read(size)
            read.append(len(data))
            return data

    def spied(directory, name):
        handle = opened(directory, name)
        if handle is None or not name.endswith(".mesh"):
            return handle
        raw = handle.raw if hasattr(handle, "raw") else handle
        handle.detach() if hasattr(handle, "detach") else None
        return Spy(raw)

    monkeypatch.setattr(feeds.records, "open_file", spied)
    found = spool.drain()
    assert [index for index, _header, _frame in found] == [0, 1, 2]
    assert spool.manifest["kind"] == pc_feed.MESH and spool.manifest["value"] == {"name": "bend", "unit": "mm"}
    # Each frame's magic, its header's length and its header, and not a byte more (review V9 of stage 9: as much
    # as the longest header could be was read, the first kilobytes of the arrays with it).
    lead = len(pc_feed.MESH_MAGIC) + 4
    assert read == [n for _i, header, _f in found for n in (lead, header["header_bytes"])], read
    # A frame that said no triangles has those of frame 0.
    assert [header["triangles_at"] for _index, header, _frame in found] == [0, 0, 0]
    for _index, _header, frame in found:
        frame.close()
        spool.remove_taken(frame.name)
    assert [name for name in os.listdir(spool.path) if name.endswith(".mesh")] == []


def test_a_frame_with_no_triangles_before_any_were_said_is_left_out_and_said(spool):
    _manifest(spool)
    _write(spool, 0, 0.0, triangles=False)
    _write(spool, 1, 0.04, triangles=True)
    assert [index for index, _header in _taken(spool)] == [1]
    assert any("no frame before it did" in problem for problem in spool.problems), spool.problems


def test_a_frame_whose_points_change_says_its_triangles(spool):
    _manifest(spool)
    _write(spool, 0, 0.0)
    points, _tris, _values = _plate(1.0, n=5)
    spool.put(pc_feed.mesh_frame_name(1), pc_feed.encode_mesh_frame(1, 0.04, points), atomic=True)
    points, tris, _values = _plate(1.0, n=5)
    spool.put(pc_feed.mesh_frame_name(2), pc_feed.encode_mesh_frame(2, 0.08, points, tris), atomic=True)
    taken = _taken(spool)
    assert [index for index, _header in taken] == [0, 2]
    assert [header["triangles_at"] for _index, header in taken] == [0, 2]
    assert any("a frame whose points change says its triangles" in problem for problem in spool.problems)


def test_order_and_time_hold_as_they_do_for_poses(spool):
    _manifest(spool)
    _write(spool, 0, 0.0)
    _write(spool, 1, 0.0)  # not after frame 0
    _write(spool, 2, 0.08)
    assert [index for index, _header in _taken(spool)] == [0, 2]
    assert any("time goes forward" in problem for problem in spool.problems), spool.problems


def test_a_mesh_frame_at_a_time_past_what_partcad_draws_is_refused_and_the_frames_after_it_kept(spool):
    _manifest(spool)
    _write(spool, 0, 0.0)
    _write(spool, 1, 0.04)
    # Saying no triangles of its own: those after it are drawn with frame 1's, as they would have been.
    good = _write(spool, 2, 0.08, triangles=False)
    # The same frame, its header saying 1e300 s.
    header = pc_feed.decode_mesh_header(good, 2, len(good))
    arrays = good[pc_feed.mesh_sizes(header)["points"][0] :]
    said = {key: header[key] for key in ("index", "points", "triangles", "values", "colours")}
    spool.put(pc_feed.mesh_frame_name(2), _with_header(dict(said, time=1e300), arrays), atomic=True)
    _write(spool, 3, 0.12, triangles=False)
    _write(spool, 4, 0.16, triangles=False)
    assert [index for index, _header in _taken(spool)] == [0, 1, 3, 4]
    said = [problem for problem in spool.problems if "1e+300" in problem]
    assert len(said) == 1 and "frame 2" in said[0], spool.problems
    assert not any("time goes forward" in problem for problem in spool.problems), spool.problems
    # Its number is kept, for a drawing to leave it out (review W1 of stage 9).
    assert spool.refused == [2]


@pytest.mark.parametrize("cut", [False, True])
def test_frames_drawn_with_the_triangles_of_a_refused_frame_are_left_out_until_triangles_are_said(spool, cut):
    """Review W1 of stage 9: a refused frame that said triangles - at a time PartCAD does not draw, or cut short -
    leaves the frames after it that say none with no triangles of their own: they are left out, in one sentence,
    and the next frame that says its triangles is taken again."""
    _manifest(spool)
    _write(spool, 0, 0.0)
    good = _write(spool, 1, 0.04)
    if cut:
        spool.put(pc_feed.mesh_frame_name(1), good[:-12], atomic=True)
    else:
        header = pc_feed.decode_mesh_header(good, 1, len(good))
        arrays = good[pc_feed.mesh_sizes(header)["points"][0] :]
        said = {key: header[key] for key in ("index", "points", "triangles", "values", "colours")}
        spool.put(pc_feed.mesh_frame_name(1), _with_header(dict(said, time=1e300), arrays), atomic=True)
    _write(spool, 2, 0.08, triangles=False)
    _write(spool, 3, 0.12, triangles=False)
    _write(spool, 4, 0.16, triangles=True)
    _write(spool, 5, 0.20, triangles=False)
    assert [index for index, _header in _taken(spool)] == [0, 4, 5]
    assert spool.refused == [1, 2, 3]
    lost = [problem for problem in spool.problems if "were not there" in problem or "are not there" in problem]
    assert len(lost) == 1, spool.problems
    assert lost[0].startswith("frame 2 says no triangles, and frame 1 before it, which said triangles, was refused")


def test_a_thousand_mesh_frames_refused_for_one_reason_are_one_sentence(spool):
    _manifest(spool)
    _write(spool, 0, 0.0)
    for index in range(1, 1001):
        spool.put(pc_feed.mesh_frame_name(index), _with_header({"index": index, "time": index * 0.04, "points": 0}))
    assert [index for index, _header in _taken(spool)] == [0]
    (said,) = spool.problems
    assert said.startswith("frame 1 is not one") and said.endswith(" - and 999 more like it"), said


def test_a_frame_whose_length_is_not_what_its_counts_say_is_left_out_unread(spool):
    _manifest(spool)
    _write(spool, 0, 0.0)
    data = _write(spool, 1, 0.04)
    spool.put(pc_feed.mesh_frame_name(1), data + b"\0" * 64, atomic=True)
    _write(spool, 2, 0.08)
    assert [index for index, _header in _taken(spool)] == [0, 2]
    assert any(problem.startswith("frame 1 is not one:") and "bytes" in problem for problem in spool.problems)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs here")
def test_a_link_a_fifo_and_a_stray_in_a_mesh_spool_are_removed_unread(spool, tmp_path):
    _manifest(spool)
    _write(spool, 0, 0.0)
    outside = tmp_path / "outside.mesh"
    outside.write_bytes(_write(spool, 1, 0.04))
    os.remove(os.path.join(spool.path, pc_feed.mesh_frame_name(1)))
    os.symlink(str(outside), os.path.join(spool.path, pc_feed.mesh_frame_name(1)))
    fifo = os.path.join(spool.path, pc_feed.mesh_frame_name(2))
    os.mkfifo(fifo)
    with open(os.path.join(spool.path, "frame-00000003.json"), "w") as f:
        f.write("a poses frame, in a mesh spool")
    # A reader that follows the FIFO fails here in seconds, rather than hanging the suite (review V10 of stage 9).
    assert [index for index, _header in fifo_watchdog.within(lambda: _taken(spool, final=True), [fifo])] == [0]
    said = "\n".join(spool.problems)
    assert "reached through no link: removed unread" in said, said
    assert "is no frame of the feed: removed unread" in said, said
    # The file the link named is as it was.
    assert outside.exists()
    assert os.listdir(spool.path) == []


def test_a_sparse_frame_of_more_than_a_frame_may_be_is_refused_by_its_size_unread(spool):
    _manifest(spool)
    path = os.path.join(spool.path, pc_feed.mesh_frame_name(0))
    with open(path, "wb") as f:
        f.write(pc_feed.MESH_MAGIC)
        f.truncate(pc_feed.MAX_MESH_FRAME_BYTES + 1)
    assert _taken(spool, final=True) == []
    assert any("more than the %d a mesh frame may be" % pc_feed.MAX_MESH_FRAME_BYTES in p for p in spool.problems)


def test_a_mesh_frame_goes_into_the_cache_as_a_file_and_comes_back_into_a_drawing_s_spool(tmp_path, spool):
    """Stored from the descriptor its header was read through; restored a piece at a time; a miss where it is gone."""
    cache = _cache(tmp_path, "artifacts")
    frames = feeds.Frames(cache, "a-run-key", kind=pc_feed.MESH)
    _manifest(spool)
    written = [_write(spool, index, index / 25.0, triangles=index == 0) for index in range(3)]
    found = spool.drain()
    assert asyncio.run(frames.store_async(found)) == 3
    for _index, _header, frame in found:
        frame.close()
        spool.remove_taken(frame.name)
    ctx = types.SimpleNamespace(user_config=types.SimpleNamespace(internal_state_dir=str(tmp_path / "state2")))
    with feeds.Spool(ctx, "draw", kind=pc_feed.MESH) as drawing:
        headers = asyncio.run(frames.restore_async([0, 2], drawing))
        assert [header["index"] for header in headers] == [0, 2]
        for index in (0, 2):
            with open(os.path.join(drawing.path, pc_feed.mesh_frame_name(index)), "rb") as f:
                assert f.read() == written[index]
        # One the cache does not hold is a miss, as any other.
        assert asyncio.run(frames.restore_async([5], drawing)) is None


def test_a_producer_writes_a_mesh_feed_its_request_asks_for(tmp_path):
    spool = tmp_path / "spool"
    spool.mkdir()
    request = {
        pc_feed.REQUEST_KEY: {pc_feed.SPOOL: str(spool), pc_feed.KIND: pc_feed.MESH, pc_feed.RATE: 10.0},
        pc_feed.SPOOL_KEY: str(spool),
    }
    producer = pc_feed.Producer(request)
    points, triangles, values = _plate(0.0)
    for k in range(3):
        if producer.due(k / 10.0):
            producer.mesh_frame(k / 10.0, points, triangles if k == 0 else None, values=values)
    assert producer.problem is None
    names = sorted(os.listdir(spool))
    assert names == sorted([pc_feed.MANIFEST] + [pc_feed.mesh_frame_name(k) for k in range(3)])
    manifest = pc_feed.decode_manifest((spool / pc_feed.MANIFEST).read_bytes())
    assert manifest["kind"] == pc_feed.MESH and math.isclose(manifest["rate"], 10.0)
    data = (spool / pc_feed.mesh_frame_name(1)).read_bytes()
    assert pc_feed.decode_mesh_header(data, 1, len(data))["triangles"] == 0


def test_a_kind_no_feed_is_asked_as_poses():
    asked = pc_feed.requested({pc_feed.REQUEST_KEY: {pc_feed.SPOOL: "/s", pc_feed.KIND: "raster"}})
    assert asked[pc_feed.KIND] == pc_feed.POSES
    assert pc_feed.requested({pc_feed.REQUEST_KEY: {pc_feed.SPOOL: "/s", pc_feed.KIND: "mesh"}})[pc_feed.KIND] == "mesh"
