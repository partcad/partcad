#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A run's frames read back for drawing ('run_poses.Poses'): what is taken, what is passed over, and what is said.

The renderer of a run reads the directory PartCAD put its frames in - in the
render's sandbox, which the daemon's tests reach only through that sandbox.
Here the reader is called in process: a manifest that is no manifest is said
once and read no more; the run's end is read for its error, and a marker that
says nothing is an end all the same; a frame PartCAD refused (an empty file in
its place) holds the picture before it, but nothing before the first frame
drawn; a frame that is no frame is passed over and said; and a box is inside a
frame to within a millionth of the frame's size. No CAD stack in the process.
"""

import json
import os
import sys

import pytest

import partcad as pc
from partcad import output

WRAPPERS = os.path.join(os.path.dirname(pc.__file__), "wrappers")
RENDER = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
for directory in (WRAPPERS, RENDER):
    if directory not in sys.path:
        sys.path.append(directory)

import feed  # noqa: E402 - the sandbox's copy, as the renderer imports it
import run_poses  # noqa: E402


def _bodies(z):
    return {"block": {"pos": [0.0, 0.0, z], "quat": [1.0, 0.0, 0.0, 0.0]}}


def _spool(directory, frames, manifest=True):
    """A directory as PartCAD puts a run's frames in it: each of 'frames' a frame's bytes, or b'' for one it refused."""
    directory.mkdir()
    if manifest:
        (directory / feed.MANIFEST).write_bytes(feed.encode(feed.manifest(10, ["block"])))
    for index, data in enumerate(frames):
        (directory / feed.frame_name(index)).write_bytes(data)
    return directory


def _frame(index, z=10.0):
    return feed.encode(feed.frame(index, index / 10.0, _bodies(z)))


def test_a_manifest_that_is_no_manifest_is_said_once_and_read_no_more(tmp_path):
    spool = _spool(tmp_path / "run", [], manifest=False)
    (spool / feed.MANIFEST).write_bytes(b'{"version": 7}')
    warnings = []
    poses = run_poses.Poses(str(spool), warnings=warnings)
    assert poses.manifest() is None
    assert poses.manifest() is None
    assert warnings == ["the feed's manifest is not one: a feed's manifest is of version 1, not 7"]

    good = run_poses.Poses(str(_spool(tmp_path / "good", [])), warnings=[])
    assert good.manifest()["bodies"] == ["block"]
    assert run_poses.Poses(str(_spool(tmp_path / "none", [], manifest=False)), warnings=[]).manifest() is None


@pytest.mark.parametrize(
    "said, error",
    [(json.dumps({"error": "the solver diverged", "frames": 3}), "the solver diverged"), ('{"frames": 3}', None)],
    ids=["failed", "ended"],
)
def test_the_end_of_a_run_is_read_for_its_error(tmp_path, said, error):
    spool = _spool(tmp_path / "run", [])
    poses = run_poses.Poses(str(spool), warnings=[])
    assert poses.ended() is False
    (spool / run_poses.END).write_text(said)
    assert poses.ended() is True and poses.error == error


def test_an_end_that_says_nothing_readable_is_an_end_all_the_same(tmp_path):
    spool = _spool(tmp_path / "run", [])
    (spool / run_poses.END).write_bytes(b"\xff\xfe not json")
    poses = run_poses.Poses(str(spool), warnings=[])
    assert poses.ended() is True and poses.error is None
    (spool / run_poses.END).write_text("[1, 2]")
    assert poses.ended() is True and poses.error is None


def test_a_frame_refused_holds_the_picture_before_it_but_none_before_the_first_drawn(tmp_path):
    spool = _spool(tmp_path / "run", [b"", _frame(1), b"", _frame(3), b'{"index": 4}', _frame(5)])
    warnings = []
    poses = run_poses.Poses(str(spool), warnings=warnings)
    assert poses.frame(0) is run_poses.REFUSED
    assert poses.frame(4) == {}
    read = list(poses.frames(0, None))
    # The refused frame 0 comes before any drawn: left out. Frame 2 after one: held. Frame 4 is no frame: passed over.
    assert [f if f is run_poses.REFUSED else f["index"] for f in read] == [1, run_poses.REFUSED, 3, 5]
    assert [f["index"] for f in run_poses.frames_of(read)] == [1, 3, 5]
    assert any(w.startswith("frame 4 of the feed is not one, and is passed over: ") for w in warnings)
    assert repr(run_poses.HELD) == "HELD" and repr(run_poses.REFUSED) == "REFUSED"


def test_a_run_read_after_it_is_over_stops_at_the_first_frame_that_is_not_there(tmp_path):
    spool = _spool(tmp_path / "run", [_frame(0), _frame(1)])
    (spool / feed.frame_name(3)).write_bytes(_frame(3))
    poses = run_poses.Poses(str(spool), warnings=[])
    assert [f["index"] for f in poses.frames(0, None)] == [0, 1]
    assert [f["index"] for f in poses.frames(1, 2)] == [1]


def test_a_run_read_live_ends_with_its_marker_or_when_nothing_comes(tmp_path, monkeypatch):
    monkeypatch.setattr(run_poses, "POLL_SECONDS", 0.001)
    spool = _spool(tmp_path / "run", [_frame(0), _frame(1)])
    (spool / run_poses.END).write_text(json.dumps({"error": None, "frames": 2}))
    poses = run_poses.Poses(str(spool), live=True, warnings=[])
    assert [f["index"] for f in poses.frames(0, None)] == [0, 1]

    quiet = _spool(tmp_path / "quiet", [_frame(0)])
    warnings = []
    poses = run_poses.Poses(str(quiet), live=True, idle=0.05, warnings=warnings)
    assert [f["index"] for f in poses.frames(0, None)] == [0]
    assert warnings == ["the run handed over nothing for 0 s, and the video was closed with what came"]


@pytest.mark.parametrize(
    "box, inside",
    [
        (((0, 0, 0), (1, 1, 1)), True),
        (((-1e-7, 0, 0), (1, 1, 1)), True),
        (((-1e-3, 0, 0), (1, 1, 1)), False),
        (((0, 0, 0), (1, 1, 1.01)), False),
    ],
    ids=["inside", "within a millionth", "past the slack below", "past the frame above"],
)
def test_a_box_is_inside_a_frame_to_within_a_millionth_of_its_size(box, inside):
    assert run_poses.within(box, ((0, 0, 0), (1, 1, 1))) is inside
