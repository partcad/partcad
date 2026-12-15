#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a spool takes of what a producer writes: frames once, in order, forward in time, of the bodies it named.

A producer is somebody else's program. A frame numbered again overwrote the
one before it in the cache; a time that went backwards made an animated glTF
whose keyframes do not increase (no valid sampler); a body nobody named was
dropped without a word; and a body a frame left out snapped back to where it
started. Here each is refused or said once, and a body left out stays where it
was last seen - in every frame kept, so in everything drawn from them.
"""

import types

import pytest

from partcad import feeds
from partcad_utils import feed as pc_feed


@pytest.fixture
def spool(tmp_path):
    ctx = types.SimpleNamespace(user_config=types.SimpleNamespace(internal_state_dir=str(tmp_path / "state")))
    with feeds.Spool(ctx, "order") as made:
        yield made


def _pose(z):
    return {"pos": [0.0, 0.0, float(z)], "quat": [1.0, 0.0, 0.0, 0.0]}


def _write(spool, index, time, bodies):
    spool.put(pc_feed.frame_name(index), pc_feed.encode(pc_feed.frame(index, time, bodies)), atomic=True)


def _manifest(spool, bodies):
    spool.put(pc_feed.MANIFEST, pc_feed.encode(pc_feed.manifest(25.0, bodies)), atomic=True)


def test_a_frame_numbered_again_is_left_out_and_said_once(spool):
    _manifest(spool, ["a"])
    for index in (17, 18, 19):
        _write(spool, index, index / 25.0, {"a": _pose(index)})
    assert [index for index, _frame, _data in spool.drain()] == [17, 18, 19]
    _write(spool, 18, 18 / 25.0, {"a": _pose(-1)})
    _write(spool, 20, 20 / 25.0, {"a": _pose(20)})
    assert [index for index, _frame, _data in spool.drain()] == [20]
    _write(spool, 19, 19 / 25.0, {"a": _pose(-1)})
    spool.drain()
    said = [problem for problem in spool.problems if "numbered once and in order" in problem]
    assert len(said) == 1 and said[0].startswith("frame 18 came after frame 19")


def test_a_time_that_does_not_go_forward_is_left_out_and_said_once(spool):
    _manifest(spool, ["a"])
    _write(spool, 0, 0.0, {"a": _pose(0)})
    _write(spool, 1, 0.04, {"a": _pose(1)})
    _write(spool, 2, 0.02, {"a": _pose(2)})
    _write(spool, 3, 0.04, {"a": _pose(3)})
    _write(spool, 4, 0.16, {"a": _pose(4)})
    taken = spool.drain()
    assert [index for index, _frame, _data in taken] == [0, 1, 4]
    times = [frame["time"] for _index, frame, _data in taken]
    assert times == sorted(times) and len(set(times)) == len(times)
    said = [problem for problem in spool.problems if "time goes forward" in problem]
    assert len(said) == 1 and "frame 2 is at 0.02 s" in said[0]


def test_a_body_the_manifest_does_not_name_is_dropped_and_said_once(spool):
    _manifest(spool, ["a"])
    _write(spool, 0, 0.0, {"a": _pose(0), "ghost": _pose(9)})
    _write(spool, 1, 0.04, {"a": _pose(1), "ghost\x1b[2J": _pose(9)})
    taken = spool.drain()
    assert [sorted(frame["bodies"]) for _index, frame, _data in taken] == [["a"], ["a"]]
    # Kept as it is drawn: the bytes stored are the frame kept.
    assert all(pc_feed.decode_frame(data, index) == frame for index, frame, data in taken)
    said = [problem for problem in spool.problems if "does not name" in problem]
    assert len(said) == 1 and "'ghost'" in said[0]


def test_a_body_a_frame_leaves_out_stays_where_it_was_last_seen(spool):
    _manifest(spool, ["a", "b"])
    _write(spool, 0, 0.0, {"a": _pose(0), "b": _pose(100)})
    _write(spool, 1, 0.04, {"a": _pose(1)})
    _write(spool, 2, 0.08, {"a": _pose(2), "b": _pose(102)})
    _write(spool, 3, 0.12, {"b": _pose(103)})
    taken = spool.drain()
    zs = [{name: pose["pos"][2] for name, pose in frame["bodies"].items()} for _index, frame, _data in taken]
    assert zs == [{"a": 0, "b": 100}, {"a": 1, "b": 100}, {"a": 2, "b": 102}, {"a": 2, "b": 103}]
    assert spool.problems == []


def test_a_frame_beyond_any_scene_is_where_the_run_diverged_and_nothing_after_it_is_kept(spool):
    _manifest(spool, ["a"])
    _write(spool, 0, 0.0, {"a": _pose(0)})
    _write(spool, 1, 0.04, {"a": _pose(1e300)})
    _write(spool, 2, 0.08, {"a": _pose(2)})
    taken = spool.drain()
    assert [index for index, _frame, _data in taken] == [0]
    assert spool.diverged == pytest.approx(0.04)
    said = [problem for problem in spool.problems if "diverged" in problem]
    assert len(said) == 1 and "t = 0.04 s" in said[0] and "'a'" in said[0] and len(said[0]) < 300
    _write(spool, 3, 0.12, {"a": _pose(3)})
    assert spool.drain() == []
