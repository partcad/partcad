#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A mesh feed's frames read back for drawing ('run_mesh.MeshFrames'): what is taken, what is refused, and how.

The renderer reads the spool PartCAD put a run's frames in, in the render's
sandbox; the daemon's tests reach it only there. Here the reader is called in
process on frames written by the producer's own writer ('feed.encode_mesh_frame'):
a manifest that is no manifest is said and read no more; a frame refused as it
landed is an empty file, which is no frame and is told apart; a frame's header
that is no header, a file not as long as its header says, a frame with no
triangles where no frame before it said some, or with other points than the
triangles it is drawn with, are each a FrameError naming the frame; and a
frame that says no triangles is drawn with those of the last one that did.
"""

import json
import os
import sys

import pytest

import partcad as pc
from partcad import output

np = pytest.importorskip("numpy")

WRAPPERS = os.path.join(os.path.dirname(pc.__file__), "wrappers")
RENDER = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
for directory in (WRAPPERS, RENDER):
    if directory not in sys.path:
        sys.path.append(directory)

import feed  # noqa: E402 - the sandbox's copy, as the renderer imports it
import run_mesh  # noqa: E402

SQUARE = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0)]


def _spool(directory, frames, manifest=True):
    """A mesh feed's spool: each of 'frames' bytes of a frame, or b'' for one PartCAD refused as it landed."""
    directory.mkdir()
    if manifest:
        (directory / feed.MANIFEST).write_bytes(feed.encode(feed.manifest(10, kind=feed.MESH)))
    for index, data in enumerate(frames):
        (directory / feed.mesh_frame_name(index)).write_bytes(data)
    return directory


def _frame(index, points=SQUARE, triangles=((0, 1, 2), (0, 2, 3)), values=None):
    return feed.encode_mesh_frame(index, index / 10.0, points, triangles, values=values)


def test_a_spool_of_a_mesh_feed_is_told_by_its_manifest(tmp_path):
    spool = _spool(tmp_path / "run", [_frame(0)])
    assert run_mesh.is_mesh({"poses": str(spool)}) is True
    assert run_mesh.is_mesh({"poses": str(tmp_path / "missing")}) is False
    assert run_mesh.is_mesh({}) is False
    poses = _spool(tmp_path / "poses", [], manifest=False)
    (poses / feed.MANIFEST).write_bytes(feed.encode(feed.manifest(10, ["block"])))
    assert run_mesh.is_mesh({"poses": str(poses)}) is False


def test_a_manifest_that_is_no_manifest_is_said_once_and_read_no_more(tmp_path):
    spool = _spool(tmp_path / "run", [], manifest=False)
    (spool / feed.MANIFEST).write_bytes(b"{}")
    frames = run_mesh.MeshFrames(str(spool))
    assert frames.manifest() is None and frames.manifest() is None
    assert len(frames.warnings) == 1 and frames.warnings[0].startswith("the feed's manifest is not one: ")
    assert run_mesh.MeshFrames(str(_spool(tmp_path / "none", [], manifest=False))).manifest() is None


def test_a_frame_refused_as_it_landed_is_no_frame_and_is_told_apart(tmp_path):
    frames = run_mesh.MeshFrames(str(_spool(tmp_path / "run", [_frame(0), b""])))
    assert frames.refused(1) is True and frames.refused(0) is False and frames.refused(9) is False
    assert frames.header(1) is None and frames.frame(1) is None
    assert frames.header(2) is None
    assert frames.count() == 2


def test_a_frame_that_says_no_triangles_is_drawn_with_those_of_the_last_that_did(tmp_path):
    frames = run_mesh.MeshFrames(str(_spool(tmp_path / "run", [_frame(0), _frame(1, triangles=None)])))
    second = frames.frame(1)
    assert second["triangles"].tolist() == [[0, 1, 2], [0, 2, 3]]
    # Read again from nothing: found by going back to the frame that said them.
    again = run_mesh.MeshFrames(frames.directory)
    assert again.frame(1)["triangles"].tolist() == [[0, 1, 2], [0, 2, 3]]


@pytest.mark.parametrize(
    "frames, index, said",
    [
        ([b"PCMESH\x00\x01" + b"\x04\x00\x00\x00" + b"[]  "], 0, "frame 0 of the run is not one: "),
        ([_frame(0, triangles=None)], 0, "frame 0 of the run says no triangles, and no frame before it does"),
        (
            [_frame(0), _frame(1, points=SQUARE[:3], triangles=None)],
            1,
            "frame 1 of the run has 3 points, and the triangles it has are of frame 0's 4",
        ),
    ],
    ids=["no header", "no triangles anywhere", "points not the triangles'"],
)
def test_a_frame_that_is_not_what_it_says_is_refused_naming_it(tmp_path, frames, index, said):
    reader = run_mesh.MeshFrames(str(_spool(tmp_path / "run", frames)))
    with pytest.raises(run_mesh.FrameError, match=said):
        reader.frame(index)


def test_a_frame_not_as_long_as_its_header_says_is_refused_before_its_arrays_are_read(tmp_path):
    data = _frame(0)
    reader = run_mesh.MeshFrames(str(_spool(tmp_path / "run", [data])))
    header = reader.header(0)
    (tmp_path / "run" / feed.mesh_frame_name(0)).write_bytes(data + b"\0\0\0\0")
    with pytest.raises(run_mesh.FrameError, match="frame 0 of the run is not as long as its header says"):
        reader._arrays(0, header, ["points"])
    os.remove(tmp_path / "run" / feed.mesh_frame_name(0))
    with pytest.raises(run_mesh.FrameError, match="frame 0 of the run is not there to read"):
        reader._arrays(0, header, ["points"])


def test_a_small_json_file_of_the_request_is_read_or_is_nothing(tmp_path):
    said = tmp_path / "said.json"
    said.write_text(json.dumps({"frames": 3}))
    assert run_mesh.read_json(str(said)) == {"frames": 3}
    said.write_bytes(b"\xff not json")
    assert run_mesh.read_json(str(said)) is None
    assert run_mesh.read_json(str(tmp_path / "missing.json")) is None
    assert run_mesh.read_json(None) is None
