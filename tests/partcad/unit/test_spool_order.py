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
    for index in (0, 1, 2):
        _write(spool, index, index / 25.0, {"a": _pose(index)})
    assert [index for index, _frame, _data in spool.drain()] == [0, 1, 2]
    _write(spool, 1, 1 / 25.0, {"a": _pose(-1)})
    _write(spool, 3, 3 / 25.0, {"a": _pose(3)})
    assert [index for index, _frame, _data in spool.drain()] == [3]
    _write(spool, 2, 2 / 25.0, {"a": _pose(-1)})
    assert spool.drain() == []
    said = [problem for problem in spool.problems if "came twice" in problem]
    assert said == ["frame 1 came twice: a frame is numbered once, so the second is left out"]
    assert spool.gap is None


def test_frames_are_taken_in_the_order_of_their_numbers_and_one_listed_late_is_taken_next(spool):
    """A listing of a directory being written into is not a prefix of it: frame 2 may first be seen after 3 was."""
    _manifest(spool, ["a"])
    for index in (0, 1, 3, 4):
        _write(spool, index, index / 25.0, {"a": _pose(index)})
    assert [index for index, _frame, _data in spool.drain()] == [0, 1]
    _write(spool, 2, 2 / 25.0, {"a": _pose(2)})
    assert [index for index, _frame, _data in spool.drain()] == [2, 3, 4]
    assert spool.problems == [] and spool.gap is None


def test_a_number_still_missing_at_the_next_drain_is_the_producer_s_and_the_run_is_drawn_up_to_it(spool):
    _manifest(spool, ["a"])
    for index in (0, 2, 3):
        _write(spool, index, index / 25.0, {"a": _pose(index)})
    assert [index for index, _frame, _data in spool.drain()] == [0]
    assert spool.problems == []
    # Frame 1 was written before frame 2, which was there at the last drain: it is not coming.
    assert spool.drain() == []
    assert spool.gap == 1
    assert spool.problems == [
        "frame 1 never came, though frame 2 did: frames are numbered from nought without a gap, so the run is "
        "drawn up to the frame before it and what came after it is left out"
    ]
    # Nothing after the gap is taken, and it is removed rather than left to pile up.
    _write(spool, 1, 1 / 25.0, {"a": _pose(1)})
    _write(spool, 4, 4 / 25.0, {"a": _pose(4)})
    assert spool.drain() == []
    assert [name for name in spool._names() if name != pc_feed.MANIFEST] == []  # pylint: disable=protected-access


def test_a_number_missing_when_the_run_is_over_is_the_producer_s(spool):
    _manifest(spool, ["a"])
    for index in (0, 1, 3):
        _write(spool, index, index / 25.0, {"a": _pose(index)})
    assert [index for index, _frame, _data in spool.drain(final=True)] == [0, 1]
    assert spool.gap == 2 and len(spool.problems) == 1 and "frame 2 never came" in spool.problems[0]


def test_a_fast_producer_racing_the_drains_loses_no_frame_and_is_blamed_for_nothing(tmp_path):
    """The reviewer's run: tens of thousands of frames written with no pause, taken out of while they land."""
    import threading

    ctx = types.SimpleNamespace(user_config=types.SimpleNamespace(internal_state_dir=str(tmp_path / "state")))
    count = 20001
    with feeds.Spool(ctx, "race") as spool:
        producer = pc_feed.Producer(
            {pc_feed.REQUEST_KEY: {pc_feed.SPOOL: spool.path, pc_feed.RATE: 25.0}, pc_feed.SPOOL_KEY: spool.path}
        )

        def produce():
            for index in range(count):
                producer.frame(index / 25.0, {"a": _pose(index)})

        thread = threading.Thread(target=produce)
        thread.start()
        taken = []
        while thread.is_alive():
            taken.extend(index for index, _frame, _data in spool.drain())
        thread.join()
        taken.extend(index for index, _frame, _data in spool.drain(final=True))
        assert producer.problem is None
        assert taken == list(range(count))
        assert spool.problems == [] and spool.gap is None


def test_a_frame_the_rename_still_holds_is_taken_once_it_is_let_go(tmp_path, monkeypatch):
    """CI, Windows, Python 3.15: frame 1014 of the race above was "Permission denied" to the drain, which raised.

    Where a spool is read by path (Windows), a frame just renamed into place is
    held by the rename's handle until that is closed, and Windows refuses to
    open it meanwhile: it is opened once that handle is let go, and nothing is
    said of it.
    """
    import errno
    import os

    from partcad import records

    monkeypatch.setattr(records, "_BY_DIRECTORY", False)
    real = open
    refused = []

    def busy(path, *args, **kwargs):
        if os.path.basename(path) == pc_feed.frame_name(1) and len(refused) < 2:
            refused.append(path)
            raise PermissionError(errno.EACCES, "Permission denied", path)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(records, "open", busy, raising=False)
    ctx = types.SimpleNamespace(user_config=types.SimpleNamespace(internal_state_dir=str(tmp_path / "state")))
    with feeds.Spool(ctx, "held") as spool:
        _manifest(spool, ["a"])
        for index in range(3):
            _write(spool, index, index / 25.0, {"a": _pose(index)})
        assert [index for index, _frame, _data in spool.drain()] == [0, 1, 2]
        assert len(refused) == 2
        assert spool.problems == [] and spool.refused == [] and spool.gap is None


def test_frames_that_never_open_are_passed_over_in_one_wait_not_one_each(tmp_path, monkeypatch):
    """Review of 49677a3e: fifty frames refusing for good waited 'BUSY_SECONDS' each - a spool holds up to 90,000."""
    import errno
    import os
    import time

    from partcad import records

    monkeypatch.setattr(records, "_BY_DIRECTORY", False)
    monkeypatch.setattr(records, "BUSY_SECONDS", 0.5)
    real = open
    refused = []

    def denied(path, *args, **kwargs):
        if pc_feed.frame_index(os.path.basename(path), pc_feed.POSES) is not None:
            refused.append(path)
            raise PermissionError(errno.EACCES, "Permission denied", path)
        return real(path, *args, **kwargs)

    ctx = types.SimpleNamespace(user_config=types.SimpleNamespace(internal_state_dir=str(tmp_path / "state")))
    with feeds.Spool(ctx, "denied") as spool:
        _manifest(spool, ["a"])
        for index in range(50):
            _write(spool, index, index / 25.0, {"a": _pose(index)})
        monkeypatch.setattr(records, "open", denied, raising=False)
        started = time.monotonic()
        assert spool.drain(final=True) == []
        took = time.monotonic() - started
        assert spool.refused == list(range(50))
        assert len({os.path.basename(path) for path in refused}) == 50
        # One wait of 0.5 s, not fifty (25 s).
        assert took < 10, took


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


def test_a_time_past_what_partcad_draws_is_a_bad_frame_and_the_frames_after_it_are_kept(spool):
    # Review V5 of stage 9: 1e300 was taken, every frame after it dropped as
    # going backwards, and the glTF of the run written with 'Infinity' in it.
    _manifest(spool, ["a"])
    _write(spool, 0, 0.0, {"a": _pose(0)})
    _write(spool, 1, 0.04, {"a": _pose(1)})
    _write(spool, 2, 1e300, {"a": _pose(2)})
    _write(spool, 3, 0.12, {"a": _pose(3)})
    _write(spool, 4, 0.16, {"a": _pose(4)})
    taken = spool.drain()
    assert [index for index, _frame, _data in taken] == [0, 1, 3, 4]
    said = [problem for problem in spool.problems if "1e+300" in problem]
    assert len(said) == 1 and "a number of seconds from -1e+09 to 1e+09" in said[0], spool.problems
    assert not any("time goes forward" in problem for problem in spool.problems), spool.problems


def test_a_thousand_frames_refused_for_one_reason_are_one_sentence(spool):
    # Review V6 of stage 9: 100,000 refused frames were 100,000 warnings, each
    # naming its frame, and 57 s spent saying them.
    _manifest(spool, ["a"])
    _write(spool, 0, 0.0, {"a": _pose(0)})
    for index in range(1, 1001):
        spool.put(pc_feed.frame_name(index), b'{"index": %d, "time": "soon"}' % index, atomic=True)
    _write(spool, 1001, 0.04, {"a": _pose(1001)})
    assert [index for index, _frame, _data in spool.drain()] == [0, 1001]
    (said,) = spool.problems
    assert said.startswith("frame 1 is not one") and said.endswith(" - and 999 more like it"), said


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
