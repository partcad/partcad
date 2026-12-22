#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A simulation whose plugin says 'feed: mesh': its frames taken while it runs, kept as files, read back by number.

The plugin is the bending plate of 'mesh_plate.py' - 50 frames of 441 points,
a value each, its triangles said once - run through 'simulation.run_async' as a
real one is, in the host sandbox and in one that is sent files.
"""

import asyncio
import os
import sys
import types

import pytest

from partcad import feeds
from partcad_utils import feed as pc_feed

sys.path.insert(0, os.path.dirname(__file__))
import mesh_plate  # noqa: E402
import test_sim_feed  # noqa: E402

sys.path.pop(0)


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    return mesh_plate.context(tmp_path, monkeypatch)


class Recorder(feeds.Listener):
    def __init__(self):
        self.batches = []
        self.ended = []

    def frames(self, manifest, frames):
        self.batches.append((manifest, [(index, dict(frame)) for index, frame in frames]))

    def end(self, error=None):
        self.ended.append(error)

    @property
    def headers(self):
        return [frame for _manifest, batch in self.batches for _index, frame in batch]


def test_a_plugin_that_feeds_a_mesh_is_asked_for_it_and_its_frames_are_kept(ctx):
    recorder = Recorder()
    result = mesh_plate.run(ctx, recorder)
    assert result.error is None, result.error
    summary = result.result["feed"]
    assert summary["kind"] == pc_feed.MESH
    assert summary["frames"] == mesh_plate.FRAMES
    assert summary["triangles_at"] == [0]
    assert summary["points"] == mesh_plate.SIDE**2
    assert summary["triangles"] == 2 * (mesh_plate.SIDE - 1) ** 2
    assert summary["manifest"]["value"] == {"name": "deflection", "unit": "mm"}
    # The listener was told of each frame by its header: no array.
    headers = recorder.headers
    assert [header["index"] for header in headers] == list(range(mesh_plate.FRAMES))
    assert all("bodies" not in header and header["points"] == 441 for header in headers)
    assert recorder.ended == [None]
    # Each frame is in the cache as the file the plugin wrote, read back into a drawing's spool.
    frames = feeds.Frames(ctx.cache_artifacts, result.artifact_key, kind=pc_feed.MESH)
    drawing_ctx = types.SimpleNamespace(user_config=ctx.user_config)
    with feeds.Spool(drawing_ctx, "draw", kind=pc_feed.MESH) as drawing:
        back = asyncio.run(frames.restore_async([0, 49], drawing))
        assert [header["index"] for header in back] == [0, 49]
        data = open(os.path.join(drawing.path, pc_feed.mesh_frame_name(49)), "rb").read()
        header = pc_feed.decode_mesh_header(data, 49, len(data))
        assert header["triangles"] == 0 and header["values"]
    # Nothing of the run's spool is left.
    assert [n for n in os.listdir(os.path.join(ctx.user_config.internal_state_dir, "cache", "feeds"))] == []
    # The verdict reads what the plugin answered.
    assert result.passed is not False


def test_a_mesh_run_read_back_from_the_cache_hands_over_nothing_and_says_its_feed(ctx):
    first = mesh_plate.run(ctx)
    assert first.error is None, first.error
    recorder = Recorder()
    again = mesh_plate.run(ctx, recorder)
    assert again.error is None
    assert recorder.headers == []
    assert again.result["feed"] == first.result["feed"]


def test_a_mesh_run_that_fails_halfway_has_handed_over_what_ran(ctx):
    recorder = Recorder()
    result = mesh_plate.run(ctx, recorder, params={"fail_after": 9})
    assert result.error is not None
    assert [header["index"] for header in recorder.headers] == list(range(10))
    assert recorder.ended and "cracked at frame 9" in str(recorder.ended[0])


def test_a_sandbox_sent_files_hands_a_mesh_feed_over_while_the_plugin_runs(ctx, tmp_path, monkeypatch):
    """Upload mode: the spool is in the container, and 'collect' takes the mesh frames out of there as it writes."""
    service = test_sim_feed.uploading.__wrapped__(ctx, tmp_path, monkeypatch)
    recorder = Recorder()
    result = mesh_plate.run(ctx, recorder, params={"slow": 0.01})
    assert result.error is None, result.error
    assert [header["index"] for header in recorder.headers] == list(range(mesh_plate.FRAMES))
    assert pc_feed.mesh_frame_name(4) in service.collected
    frames = feeds.Frames(ctx.cache_artifacts, result.artifact_key, kind=pc_feed.MESH)
    with feeds.Spool(types.SimpleNamespace(user_config=ctx.user_config), "draw", kind=pc_feed.MESH) as drawing:
        assert [h["index"] for h in asyncio.run(frames.restore_async(range(50), drawing))] == list(range(50))
    assert not service.module._LIVE  # pylint: disable=protected-access


def test_frames_refused_by_their_headers_are_said_refused_when_the_run_ends(ctx, caplog):
    """Review V9 of stage 9: they were counted as frames the cache could not store, and what could not be drawn of
    the run was found at its first render."""
    import logging

    with caplog.at_level(logging.WARNING):
        result = mesh_plate.run(ctx, params={"spoil": 5})
    assert result.error is None, result.error
    said = caplog.text
    assert "frame 5 is not one" in said and "1e+300" in said, said
    assert "could not be stored in the cache" not in said, said
    # Which, and what is drawn of the run without it (review W1 of stage 9: "a video or a glTF of a stretch holding
    # it cannot be drawn" - and then neither could be drawn of the whole run, for want of a frame it never had).
    assert (
        "1 frame it handed over was refused, as said above (frame 5): it is left out - a video or a glTF of the run "
        "is drawn from the 49 frames it kept, the picture before it held in its place, and a picture of it cannot "
        "be drawn" in said
    ), said
    # The frames after it were taken; its number is kept with the run, and what was said of the feed.
    assert result.result["feed"]["frames"] == mesh_plate.FRAMES
    assert result.result["feed"]["refused"] == [[5, 5]]
    assert any("(frame 5)" in line for line in result.result["feed"]["warnings"])


@pytest.mark.parametrize("by_descriptor", [True, False], ids=["held", "as-on-windows"])
def test_a_spool_swapped_for_a_link_is_said_and_what_the_run_left_beside_it_is_removed(
    ctx, tmp_path, caplog, monkeypatch, by_descriptor
):
    """Review V9 of stage 9: nothing was read from what the link named, and nothing was said; and the plugin's renamed
    spool stayed in the feeds directory for good.

    And where nothing is held, which is Windows: there the spool was listed and
    emptied by its path, through the link, and the file in the directory it
    named was "no frame of the feed: removed unread" (CI, Windows, Python
    3.15); and nothing the run left beside it was removed at all.
    """
    import logging

    from partcad import records

    if by_descriptor and not feeds.no_follow.BY_DIRECTORY:
        pytest.skip("this platform holds no directory by a descriptor: the 'as-on-windows' case is the one it has")
    if not by_descriptor:
        monkeypatch.setattr(records, "_BY_DIRECTORY", False)
        monkeypatch.setattr(feeds.no_follow, "BY_DIRECTORY", False)
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "precious.txt").write_text("mine")
    with caplog.at_level(logging.WARNING):
        result = mesh_plate.run(ctx, params={"swap": 10, "victim": str(victim)})
    said = caplog.text
    assert "its spool was replaced by a link while the run went on: nothing was read through what is there now" in (
        said
    ), said
    # What the link named is as it was, but for what the plugin itself wrote through it - and not even looked into.
    assert (victim / "precious.txt").read_text() == "mine"
    assert "precious.txt" not in said, said
    # Nothing of the run is left in the feeds directory: not the spool renamed, not the link in its place.
    feeds_dir = os.path.join(ctx.user_config.internal_state_dir, feeds.SPOOLS)
    assert [name for name in os.listdir(feeds_dir) if not name.endswith(".lock")] == [], os.listdir(feeds_dir)
    # The frames taken are those written before the swap - all of them where
    # the spool is held. By its path, only those taken before it: after it the
    # path names the link, and the spool renamed is reached by nothing.
    if by_descriptor:
        assert result.result["feed"]["frames"] == 10, result.result["feed"]
    else:
        assert result.result["feed"]["frames"] <= 10, result.result["feed"]
