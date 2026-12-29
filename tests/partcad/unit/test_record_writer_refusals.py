#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the record's writer refuses to write ('record.Result', 'record.read'), each said where it is written.

A solver package writes its result with 'record.Result', in its own sandbox,
and a result the writer lets through is one every reader then has to take. So
it refuses, as it is written and naming what is wrong: points that are none or
not numbers, triangles and cells that name points it does not have, a step that
says no time, a field per neither a point nor a face, more fields or limits than
a result has, a peak placed nowhere, a default range that is no range - and
what is read back of a record that kept nothing is nothing. Standard library
only, as the writer is.
"""

import json
import math
import os
import sys

import pytest

import partcad

WRAPPERS = os.path.join(os.path.dirname(partcad.__file__), "wrappers")
if WRAPPERS not in sys.path:
    sys.path.append(WRAPPERS)

import record  # noqa: E402

TRIANGLE = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]


def _result():
    return record.Result(TRIANGLE, [(0, 1, 2)])


@pytest.mark.parametrize(
    "points, triangles, said",
    [
        ([], [(0, 1, 2)], "A result has between 1 and %d points, not 0" % record.MAX_POINTS),
        ([(0.0, 0.0)] * 3, [(0, 1, 2)], "A result's points are three finite numbers each"),
        ([(0.0, 0.0, math.nan)] * 3, [(0, 1, 2)], "A result's points are three finite numbers each"),
        (TRIANGLE, [], "A result's triangles are three indices of its points each, and there is one at least"),
        (TRIANGLE, [(0, 1, 3)], "A result's triangles are three indices of its points each"),
    ],
    ids=["no point", "two numbers", "no number", "no triangle", "a point it does not have"],
)
def test_a_surface_that_is_none_is_refused(points, triangles, said):
    with pytest.raises(ValueError, match=said.replace("(", r"\(").replace(")", r"\)")):
        record.Result(points, triangles)


def test_cells_are_held_to_their_corners_and_its_points():
    with pytest.raises(ValueError, match="cells have 4, 5, 6 or 8 corners, not 7"):
        record.Result(TRIANGLE, [(0, 1, 2)], cells=[0] * 7, corners=7)
    with pytest.raises(ValueError, match="cells name its points, 4 corners each"):
        record.Result(TRIANGLE, [(0, 1, 2)], cells=[0, 1, 2], corners=4)
    with pytest.raises(ValueError, match="cells name its points, 4 corners each"):
        record.Result(TRIANGLE, [(0, 1, 2)], cells=[0, 1, 2, 9], corners=4)


def test_a_step_says_a_finite_time_and_is_numbered_within_bounds():
    with pytest.raises(ValueError, match="Step 0's time is not a finite number"):
        _result().step(0, time=math.inf)
    with pytest.raises(ValueError, match="Step 1's frequency is not a finite number"):
        _result().step(1, mode=1, frequency=math.nan)
    with pytest.raises(ValueError, match="A step is a number from 0 to"):
        _result().step(record.STEP_NUMBERS)


def test_a_field_is_per_point_or_per_face_and_a_result_holds_so_many():
    with pytest.raises(ValueError, match="Field 'p' is per point or per face, not 'cell'"):
        _result().field("p", [1.0, 2.0, 3.0], unit="MPa", location="cell")
    result = _result()
    for k in range(record.MAX_FIELDS):
        result.field("f%d" % k, [1.0, 2.0, 3.0], unit="MPa")
    with pytest.raises(ValueError, match="A result has at most %d fields" % record.MAX_FIELDS):
        result.field("one_more", [1.0, 2.0, 3.0], unit="MPa")


def test_a_result_holds_so_many_limits_and_a_peak_is_placed_somewhere():
    result = _result().field("s", [1.0, 2.0, 3.0], unit="MPa")
    with pytest.raises(ValueError, match="Where the peak of 's' is, is three finite numbers"):
        result.limit("s", 10.0, 3.0, "MPa", at=[0.0, math.nan, 0.0])
    with pytest.raises(ValueError, match="Where the peak of 's' is, is three finite numbers"):
        result.limit("s", 10.0, 3.0, "MPa", at=[0.0, 0.0])
    for _ in range(record.MAX_LIMITS):
        result.limit("s", 10.0, 3.0, "MPa", at=[1.0, 0.0, 0.0])
    assert result.limits[0]["at"] == [1.0, 0.0, 0.0]
    with pytest.raises(ValueError, match="A result has at most %d limits" % record.MAX_LIMITS):
        result.limit("s", 10.0, 3.0, "MPa")


@pytest.mark.parametrize("range", [[1.0, 0.0], [0.0, math.inf], [2.0, 2.0]])
def test_a_default_range_is_two_finite_numbers_low_first(range):
    with pytest.raises(ValueError, match="A default range is 'auto', 'allowable' or two finite numbers, low first"):
        _result().default("s", range)


def test_a_default_range_said_is_kept_as_numbers():
    assert _result().default("s", (0, 5)).chosen == {"field": "s", "range": [0.0, 5.0]}
    assert _result().default("s", "allowable").chosen == {"field": "s", "range": "allowable"}


def test_what_is_read_of_a_record_that_kept_nothing_is_nothing(tmp_path):
    assert record.read(str(tmp_path)) is None
    (tmp_path / record.MANIFEST).write_text("{broken")
    assert record.read(str(tmp_path)) is None
    (tmp_path / record.MANIFEST).write_text("[1, 2]")
    assert record.read(str(tmp_path)) is None
    (tmp_path / record.MANIFEST).write_text(json.dumps({"version": 1}))
    assert record.read(str(tmp_path)) == {"version": 1}


def test_what_a_record_keeps_of_a_directory_leaves_out_links_and_what_is_no_file(tmp_path, capsys):
    if not hasattr(os, "symlink") or not hasattr(os, "mkfifo"):
        pytest.skip("links and named pipes are what this leaves out, and this platform makes neither here")
    (tmp_path / "kept.txt").write_text("kept")
    os.symlink(tmp_path / "kept.txt", tmp_path / "link")
    os.mkfifo(tmp_path / "pipe")
    left = record._left_out(str(tmp_path), ["kept.txt", "link", "pipe", "gone"])
    assert left == ["link", "pipe"]
    said = capsys.readouterr().err
    assert "record: not kept, a link: " in said and "record: not kept, not a regular file: " in said
