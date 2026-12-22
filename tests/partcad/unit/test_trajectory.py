#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The trajectory of a run, written from its frames: 'simulation: export: csv:' of '//builtin/render' (4.1, 7.2).

'trajectory.py' runs in the sandbox a render runs in, handed the directory
PartCAD put the run's frames in out of the cache; the daemon's tests reach it
through that sandbox, which is measured nowhere. Here it is called in process,
as a wrapper calls it, with frames written the way a producer writes them
('feed.Producer'): a row for each body each frame places, in the order of the
frames and of the bodies' names; the frames asked for and no more; a frame that
is no frame passed over and said; nothing left behind where nothing could be
written; and - with the scene's tree - no row of a body PartCAD did not name.
"""

import csv
import io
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

import feed  # noqa: E402 - the sandbox's copy, as the script imports it
import trajectory  # noqa: E402


def _frames(directory, bodies_of, count, rate=10.0):
    """'count' frames written into 'directory' as a plugin writes them, the spool made as the runtime makes it."""
    directory.mkdir()
    producer = feed.Producer({feed.REQUEST_KEY: {feed.SPOOL: str(directory), feed.RATE: rate}})
    for index in range(count):
        producer.frame(index / rate, bodies_of(index))
    assert producer.problem is None
    return directory


def _two_bodies(index):
    return {
        "lid": {"pos": [0.0, 0.0, 20.0 - index], "quat": [1.0, 0.0, 0.0, 0.0]},
        "base": {"pos": [1.5, 0.0, 0.0], "quat": [0.0, 0.0, 0.0, 1.0]},
    }


def _read(path):
    return list(csv.reader(io.StringIO(path.read_text(encoding="utf-8"))))


def test_a_row_for_each_body_each_frame_places_in_order(tmp_path):
    spool = _frames(tmp_path / "frames", _two_bodies, 3)
    out = tmp_path / "trajectory.csv"
    result = trajectory.process(str(out), {trajectory.POSES_KEY: str(spool)})
    assert result == {"success": True, "exception": None, "files": [], "rows": 6}
    rows = _read(out)
    assert rows[0] == list(trajectory.COLUMNS)
    assert rows[1:] == [
        ["0.0", "0", "base", "1.5", "0.0", "0.0", "0.0", "0.0", "0.0", "1.0"],
        ["0.0", "0", "lid", "0.0", "0.0", "20.0", "1.0", "0.0", "0.0", "0.0"],
        ["0.1", "1", "base", "1.5", "0.0", "0.0", "0.0", "0.0", "0.0", "1.0"],
        ["0.1", "1", "lid", "0.0", "0.0", "19.0", "1.0", "0.0", "0.0", "0.0"],
        ["0.2", "2", "base", "1.5", "0.0", "0.0", "0.0", "0.0", "0.0", "1.0"],
        ["0.2", "2", "lid", "0.0", "0.0", "18.0", "1.0", "0.0", "0.0", "0.0"],
    ]
    # What a test reads it back with says the same.
    assert trajectory.read(out.read_text(encoding="utf-8"))[3]["z_mm"] == "19.0"
    # Written whole: nothing is left beside it.
    assert set(os.listdir(tmp_path)) == {"frames", "trajectory.csv"}


def test_only_the_frames_the_run_says_it_handed_over_are_written(tmp_path):
    spool = _frames(tmp_path / "frames", _two_bodies, 5)
    out = tmp_path / "trajectory.csv"
    result = trajectory.process(str(out), {trajectory.POSES_KEY: str(spool), "feed_frames": 2})
    assert result["rows"] == 4
    assert {row[1] for row in _read(out)[1:]} == {"0", "1"}
    # A count that is no count is no bound.
    for count in (True, -1, "2", 2.0):
        result = trajectory.process(str(out), {trajectory.POSES_KEY: str(spool), "feed_frames": count})
        assert result["rows"] == 10, count


def test_a_frame_that_is_no_frame_is_passed_over_and_said(tmp_path):
    spool = _frames(tmp_path / "frames", _two_bodies, 3)
    (spool / feed.frame_name(1)).write_bytes(
        b'{"index": 1, "time": 0.1, "bodies": {"lid": {"pos": [0, 0], "quat": [1, 0, 0, 0]}}}'
    )
    out = tmp_path / "trajectory.csv"
    result = trajectory.process(str(out), {trajectory.POSES_KEY: str(spool)})
    assert result["success"] is True
    assert {row[1] for row in _read(out)[1:]} == {"0", "2"}
    assert result["warnings"] and all(isinstance(warning, str) for warning in result["warnings"])
    assert any("1" in warning for warning in result["warnings"])


def test_a_run_that_handed_over_nothing_is_refused_and_leaves_nothing(tmp_path):
    out = tmp_path / "trajectory.csv"
    result = trajectory.process(str(out), {})
    assert result["success"] is False
    assert result["exception"] == "The trajectory cannot be written: the run handed over no frames to write: None"
    result = trajectory.process(str(out), {trajectory.POSES_KEY: str(tmp_path / "missing")})
    assert "the run handed over no frames to write" in result["exception"]

    empty = tmp_path / "frames"
    empty.mkdir()
    (empty / feed.MANIFEST).write_bytes(feed.encode(feed.manifest(10)))
    result = trajectory.process(str(out), {trajectory.POSES_KEY: str(empty)})
    assert result == {
        "success": False,
        "exception": "The trajectory cannot be written: the run handed over no frame that places a body",
    }
    assert sorted(os.listdir(tmp_path)) == ["frames"]


def test_a_file_that_cannot_be_written_is_said_as_the_failure(tmp_path):
    spool = _frames(tmp_path / "frames", _two_bodies, 1)
    result = trajectory.process(str(tmp_path / "no" / "such" / "trajectory.csv"), {trajectory.POSES_KEY: str(spool)})
    assert result["success"] is False
    assert "No such file or directory" in result["exception"] or "cannot find the path" in result["exception"]


def test_rows_say_what_the_frames_said_and_no_figure_more():
    frames = [{"index": 7, "time": 0.3, "bodies": {"b": {"pos": [1, 2, 3], "quat": [1, 0, 0, 0]}}}]
    assert list(trajectory.rows(frames)) == [["0.3", "7", "b", "1.0", "2.0", "3.0", "1.0", "0.0", "0.0", "0.0"]]
    refused = {}
    assert list(trajectory.rows(frames, named={"a"}, refused=refused)) == []
    assert refused == {"b": 7}
    assert trajectory.named_bodies({}) is None


def _scene():
    import build123d as bd
    import ocp_serialize

    block = ocp_serialize.encode_shape(bd.Box(10, 10, 10).wrapped, name="//s:block", label="block")
    block = dict(block, location=[[0, 0, 15], [0, 0, 1], 0], cmf=None)
    floor = ocp_serialize.encode_shape(bd.Box(100, 100, 2).wrapped, name="//s:floor", label="floor")
    floor = dict(floor, location=[[0, 0, -1], [0, 0, 1], 0], fixed=True)
    tree = dict(ocp_serialize.encode_assembly([block, floor], name="//s:scene", label="scene"), kind="scene")
    return ocp_serialize.decode_tree(tree)


@pytest.mark.cad
@pytest.mark.parametrize("strangers", [["=1+1"], ["=1+1", "@SUM(A1)", "ghost", "zz"]])
def test_no_row_is_written_of_a_body_partcad_did_not_name(tmp_path, strangers):
    _whole, tree = _scene()
    named = {"block": {"pos": [0.0, 0.0, 15.0], "quat": [1.0, 0.0, 0.0, 0.0]}}

    def bodies_of(index):
        found = dict(named)
        if index >= 1:
            found.update({name: named["block"] for name in strangers})
        return found

    spool = _frames(tmp_path / "frames", bodies_of, 3)
    out = tmp_path / "trajectory.csv"
    result = trajectory.process(str(out), {trajectory.POSES_KEY: str(spool), "shape_tree": tree})
    assert result["success"] is True and result["rows"] == 3
    assert {row[2] for row in _read(out)[1:]} == {"block"}
    (warning,) = result["warnings"]
    assert warning.startswith("frame 1 names ")
    if len(strangers) == 1:
        assert warning.endswith("which is no body PartCAD named in the scene of this run: no row of it is written")
    else:
        assert " and more, which are no body " in warning and warning.endswith("no row of them is written")
