#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The feed both ends agree on ('partcad_utils.feed'), and PartCAD's end of it ('partcad.feeds').

What a frame and a manifest are, the producer's side (atomic, numbered, at the
feed's rate, never failing the run), and the spool attacked as a record was in
stage 3: a link in place of a frame, a frame too large, a name that is no frame's,
a FIFO, the spool itself swapped for a link - each removed unread and said, and
nothing followed. And frames as cache entries: stored under the run's key and
their number, read back in order, a missing one a miss.
"""

import asyncio
import filecmp
import json
import os
import sys

import pytest

import partcad
from partcad import feeds
from partcad_utils import feed

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "partcad", "unit"))
import fifo_watchdog  # noqa: E402
import test_sim_check as sim_fixtures  # noqa: E402

sys.path.pop(0)


def test_the_sandbox_s_copy_is_byte_identical():
    """The producer's side runs in a sandbox, which cannot import partcad_utils: its copy is this one."""
    here = os.path.join(os.path.dirname(feed.__file__), "feed.py")
    there = os.path.join(os.path.dirname(partcad.__file__), "wrappers", "feed.py")
    assert filecmp.cmp(here, there, shallow=False), "copy src/partcad_utils/feed.py over src/partcad/wrappers/feed.py"


def test_a_frame_is_named_by_its_number_and_nothing_else_is_one():
    assert feed.frame_name(0) == "frame-00000000.json"
    assert feed.frame_index("frame-00000123.json") == 123
    for name in ("frame-1.json", "frame-00000001.json.tmp", ".frame-00000001.json.partial", "manifest.json", "../x"):
        assert feed.frame_index(name) is None, name
    with pytest.raises(feed.FeedError):
        feed.frame_name(-1)
    with pytest.raises(feed.FeedError):
        feed.frame_name(feed.MAX_FRAMES)


def _frame(index=0, **overrides):
    found = {"index": index, "time": 0.04 * index, "bodies": {"block": {"pos": [0, 0, 10.0], "quat": [1, 0, 0, 0]}}}
    found.update(overrides)
    return json.dumps(found).encode()


def test_a_frame_is_held_to_what_one_is():
    decoded = feed.decode_frame(_frame(3), 3)
    assert decoded == {"index": 3, "time": 0.12, "bodies": {"block": {"pos": [0.0, 0.0, 10.0], "quat": [1.0, 0, 0, 0]}}}
    bad = [
        _frame(4),  # named 3, says 4
        _frame(3, time=-1),
        _frame(3, time="soon"),
        _frame(3, bodies={"block": {"pos": [0, 0], "quat": [1, 0, 0, 0]}}),
        _frame(3, bodies={"block": {"pos": [0, 0, float("inf")], "quat": [1, 0, 0, 0]}}),
        _frame(3, bodies={"block": {"pos": [0, 0, 0], "quat": [0, 0, 0, 0]}}),
        _frame(3, bodies={"": {"pos": [0, 0, 0], "quat": [1, 0, 0, 0]}}),
        _frame(3, bodies={"block": {"pos": [True, 0, 0], "quat": [1, 0, 0, 0]}}),
        b"[1, 2]",
        b"\xff not json",
        b" " * (feed.MAX_FRAME_BYTES + 1),
    ]
    for data in bad:
        with pytest.raises(feed.FeedError):
            feed.decode_frame(data, 3)


def test_a_manifest_is_held_to_what_one_is():
    good = feed.encode(feed.manifest(25, ["block"], [{"kind": "plane", "z": 0}], timestep=0.002))
    decoded = feed.decode_manifest(good)
    assert decoded["rate"] == 25.0 and decoded["added"] == [{"kind": "plane", "z": 0}] and decoded["timestep"] == 0.002
    for change in ({"version": 2}, {"kind": "raster"}, {"rate": 0}, {"rate": 5000}, {"unit": "m"},
                   {"added": [{"kind": "dragon"}]}):  # fmt: skip
        with pytest.raises(feed.FeedError):
            feed.decode_manifest(feed.encode({**feed.manifest(25), **change}))


def test_the_producer_writes_numbered_frames_atomically_at_its_rate(tmp_path):
    producer = feed.Producer({"feed": {"spool": str(tmp_path), "rate": 10}})
    times = [0.0, 0.05, 0.1, 0.1999999999, 0.25, 0.3]
    for time in times:
        if producer.due(time):
            producer.frame(time, {"block": {"pos": [0, 0, time], "quat": [1, 0, 0, 0]}})
    # Due at 0, 0.1, 0.2 (within the slack), 0.3.
    assert sorted(os.listdir(tmp_path)) == sorted([feed.MANIFEST] + [feed.frame_name(i) for i in range(4)])
    assert [feed.decode_frame((tmp_path / feed.frame_name(i)).read_bytes(), i)["time"] for i in range(4)] == [
        0.0,
        0.1,
        0.1999999999,
        0.3,
    ]
    assert feed.decode_manifest((tmp_path / feed.MANIFEST).read_bytes())["bodies"] == ["block"]


def test_a_producer_asked_for_no_feed_writes_nothing_and_one_that_cannot_write_stops_without_failing(tmp_path):
    idle = feed.Producer({})
    assert not idle.active and not idle.due(0.0)
    idle.frame(0.0, {})
    gone = feed.Producer({"feed": {"spool": str(tmp_path / "missing")}})
    gone.frame(0.0, {"block": {"pos": [0, 0, 0], "quat": [1, 0, 0, 0]}})
    assert not gone.active and "could not be written" in gone.problem


# --- PartCAD's end: the spool ------------------------------------------------


class _Ctx:
    def __init__(self, state):
        self.user_config = type("C", (), {"internal_state_dir": str(state)})()


def _write(spool, name, data):
    with open(os.path.join(spool.path, name), "wb") as f:
        f.write(data)


def test_a_spool_is_made_inside_the_cache_directory_and_taken_out_of_in_order(tmp_path):
    with feeds.Spool(_Ctx(tmp_path)) as spool:
        assert os.path.dirname(spool.path) == os.path.join(str(tmp_path), "cache", "feeds")
        _write(spool, feed.MANIFEST, feed.encode(feed.manifest(25, ["block"])))
        for index in (2, 0, 1):
            _write(spool, feed.frame_name(index), _frame(index))
        _write(spool, ".frame-00000003.json.partial", b"{")
        taken = spool.drain()
        assert [index for index, _frame_, _data in taken] == [0, 1, 2]
        assert spool.manifest["bodies"] == ["block"]
        # Taken out: what is left is the frame still being written.
        assert os.listdir(spool.path) == [".frame-00000003.json.partial"]
        assert spool.problems == []
        path = spool.path
    assert not os.path.exists(path)


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="links, FIFOs and descriptors")
def test_the_spool_is_attacked_as_a_record_was_and_nothing_is_followed(tmp_path):
    secret = tmp_path / "secret.json"
    secret.write_bytes(_frame(0))
    with feeds.Spool(_Ctx(tmp_path / "state")) as spool:
        os.symlink(secret, os.path.join(spool.path, feed.frame_name(0)))
        _write(spool, feed.frame_name(1), b" " * (feed.MAX_FRAME_BYTES + 1))
        fifo = os.path.join(spool.path, feed.frame_name(2))
        os.mkfifo(fifo)
        _write(spool, feed.frame_name(3), _frame(4))
        _write(spool, feed.frame_name(4), _frame(4))
        _write(spool, "stray.bin", b"anything")
        os.mkdir(os.path.join(spool.path, feed.frame_name(5)))
        _write(spool, feed.frame_name(6), _frame(6))
        # A reader that follows the FIFO fails here in seconds, rather than hanging the suite (review V10 of stage 9).
        taken = fifo_watchdog.within(spool.drain, [fifo])
        # Each number taken in its turn, whatever was in its place: only the frames that are frames are kept.
        assert [index for index, _f, _d in taken] == [4, 6]
        said = " | ".join(spool.problems)
        assert "frame-00000000.json' is not a regular file of the spool" in said
        assert "frame-00000001.json' is %d bytes" % (feed.MAX_FRAME_BYTES + 1) in said
        assert "frame 3 is not one" in said and "'stray.bin' is no frame of the feed" in said
        # All of it removed, and the link's target untouched.
        assert os.listdir(spool.path) == []
        assert secret.read_bytes() == _frame(0)


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="links and descriptors")
def test_a_spool_swapped_for_a_link_is_read_as_it_was_opened(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / feed.frame_name(2)).write_bytes(_frame(2))
    with feeds.Spool(_Ctx(tmp_path / "state")) as spool:
        _write(spool, feed.frame_name(0), _frame(0))
        _write(spool, feed.frame_name(1), _frame(1))
        moved = spool.path + ".moved"
        os.rename(spool.path, moved)
        os.symlink(elsewhere, spool.path)
        taken = spool.drain()
        # The directory opened, wherever its path points now: frames 0 and 1, never 'elsewhere's frame 2.
        assert [index for index, _f, _d in taken] == [0, 1]
        assert (elsewhere / feed.frame_name(2)).exists()
        os.remove(spool.path)
        os.rename(moved, spool.path)


# --- Frames as cache entries ---------------------------------------------------


def test_frames_are_cache_entries_under_the_run_s_key_and_a_missing_one_is_a_miss(tmp_path):
    cache = sim_fixtures._cache(tmp_path, "artifacts")
    frames = feeds.Frames(cache, "run-key")
    taken = [(i, feed.decode_frame(_frame(i), i), _frame(i)) for i in range(3)]
    assert asyncio.run(frames.store_async(taken)) == 3
    assert asyncio.run(frames.store_manifest_async(feed.manifest(25, ["block"])))
    again = feeds.Frames(cache, "run-key")
    assert [f["index"] for f in asyncio.run(again.read_async([0, 1, 2]))] == [0, 1, 2]
    assert asyncio.run(again.manifest_async())["bodies"] == ["block"]
    # Another run's key holds none of them; a frame the cache does not hold is a miss.
    assert asyncio.run(feeds.Frames(cache, "other-key").read_async([0])) is None
    assert asyncio.run(again.read_async([0, 1, 2, 3])) is None
    # And a cache that is off stores and reads nothing.
    assert not feeds.Frames(None, "run-key").enabled


def test_frames_are_stored_and_read_in_batches_of_batch(tmp_path, monkeypatch):
    """A run of minutes is thousands of frames: asked of the cache 'BATCH' at a time, never all in one request."""
    from partcad import cache_artifacts

    cache = sim_fixtures._cache(tmp_path, "artifacts")
    stored, read = [], []
    real_store, real_restore = cache_artifacts.store_entries_async, cache_artifacts.restore_entries_async

    async def store(cache_, hash_, entries, *args, **kwargs):
        stored.append(len(entries))
        return await real_store(cache_, hash_, entries, *args, **kwargs)

    async def restore(cache_, hash_, names, *args, **kwargs):
        read.append(len(names))
        return await real_restore(cache_, hash_, names, *args, **kwargs)

    monkeypatch.setattr(cache_artifacts, "store_entries_async", store)
    monkeypatch.setattr(cache_artifacts, "restore_entries_async", restore)
    count = 2 * feeds.BATCH + 7
    frames = feeds.Frames(cache, "run-key")
    taken = [(i, feed.decode_frame(_frame(i), i), _frame(i)) for i in range(count)]
    assert asyncio.run(frames.store_async(taken)) == count
    assert stored == [feeds.BATCH, feeds.BATCH, 7]
    assert len(asyncio.run(frames.read_async(range(count)))) == count
    assert read == [feeds.BATCH, feeds.BATCH, 7]


def test_frames_a_producer_hands_over_past_the_bound_are_not_kept_and_the_time_reached_is_said(tmp_path):
    """A producer that ignores 'simulation.maxFrames': PartCAD keeps none past it, and knows when it was reached."""
    told = []

    class Listener(feeds.Listener):
        def frames(self, manifest, frames):
            told.extend(index for index, _frame in frames)

    with feeds.Spool(_Ctx(tmp_path)) as spool:
        run = feeds.Run(spool, feeds.Frames(None, None), 25.0, Listener(), limit=4)

        async def producer():
            _write(spool, feed.MANIFEST, feed.encode(feed.manifest(25, ["block"])))
            for index in range(7):
                _write(spool, feed.frame_name(index), _frame(index))

        asyncio.run(run.watch_async(producer()))
        assert run.count == 4 and told == [0, 1, 2, 3]
        assert run.reached == pytest.approx(3 / 25.0)
        assert run.summary()["cut"] == {"frames": 4, "time": pytest.approx(0.12)}


# --------------------------------------------------------------------------- #
# What a message quotes of a feed: bounded and escaped (W9); the frame name (W10)
# --------------------------------------------------------------------------- #


def test_a_value_a_feed_message_quotes_is_bounded_and_escaped():
    from partcad_utils import feed as pc_feed

    huge = [float("inf")] + [1.0] * 100000
    with pytest.raises(pc_feed.FeedError) as said:
        pc_feed.decode_frame(
            pc_feed.json.dumps(
                {"index": 0, "time": 0.0, "bodies": {"b": {"pos": [1.0, 2.0, 3.0], "quat": "x" * 300000}}}
            )
            .encode()
            .replace(b'"x', b'"x'),
            0,
        )
    assert len(str(said.value)) < 300
    text = pc_feed.quote(huge)
    assert len(text) < 140 and "characters)" in text
    escaped = pc_feed.quote("body\x1b[31m\nred")
    assert "\x1b" not in escaped and "\n" not in escaped and "\\x1b" in escaped
    with pytest.raises(pc_feed.FeedError) as named:
        pc_feed.decode_frame(
            pc_feed.encode({"index": 0, "time": 0.0, "bodies": {"b\x1b[2J": {"pos": [1, 2], "quat": [1, 0, 0, 0]}}}), 0
        )
    assert "\x1b" not in str(named.value) and "\\x1b" in str(named.value)


@pytest.mark.parametrize("name", ["frame-00000003.json\n", "frame-00000003.json\r", " frame-00000003.json"])
def test_a_name_with_anything_after_or_before_it_is_no_frame(name):
    from partcad_utils import feed as pc_feed

    assert pc_feed.frame_index(name) is None
    assert pc_feed.frame_index("frame-00000003.json") == 3


@pytest.fixture(params=["here", "as-on-windows"])
def opener(request, monkeypatch):
    """'feed.open_frame' as it opens here, and as it does where there is no O_NOFOLLOW (Windows)."""
    if request.param == "as-on-windows":
        monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    elif not hasattr(os, "O_NOFOLLOW"):
        pytest.skip("this platform has no O_NOFOLLOW: the 'as-on-windows' case is the one it has")
    return feed.open_frame


def _readable(opened):
    if opened is None:
        return None
    with opened as f:
        return f.read()


@pytest.mark.skipif(not hasattr(os, "symlink") or sys.platform == "win32", reason="symbolic links")
def test_a_frame_is_read_through_no_link_and_never_waited_on(tmp_path, opener):
    """CI, Windows: a link at a frame's name was read as the frame - there is no O_NOFOLLOW there."""
    secret = tmp_path / "secret.json"
    secret.write_bytes(b"not yours")
    (tmp_path / "frame-0.json").write_bytes(b"0")
    os.symlink(str(secret), str(tmp_path / "frame-1.json"))
    (tmp_path / "frame-2.json").mkdir()
    assert _readable(opener(str(tmp_path / "frame-0.json"))) == b"0"
    assert opener(str(tmp_path / "frame-1.json")) is None
    assert opener(str(tmp_path / "frame-2.json")) is None
    assert opener(str(tmp_path / "frame-3.json")) is None
    if hasattr(os, "mkfifo"):
        os.mkfifo(str(tmp_path / "frame-4.json"))
        assert fifo_watchdog.within(lambda: opener(str(tmp_path / "frame-4.json")), [tmp_path / "frame-4.json"]) is None


@pytest.mark.skipif(not hasattr(os, "symlink") or sys.platform == "win32", reason="symbolic links")
@pytest.mark.parametrize("afterwards", ["left", "put back"])
def test_a_frame_swapped_for_a_link_as_it_is_opened_is_not_read(tmp_path, monkeypatch, afterwards):
    """Where there is no O_NOFOLLOW the file opened is held to the one at the name before: a link put there in between is not read.

    Nor is it when the frame is put back once the link has been opened: what is
    asked is the descriptor, not the name again (review of 5204dc4b: asking the
    name a second time let exactly that through).
    """
    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    secret = tmp_path / "secret.json"
    secret.write_bytes(b"not yours")
    frame = tmp_path / "frame-0.json"
    frame.write_bytes(b"0")
    aside = tmp_path / ".frame-0.aside"
    real_open = os.open

    def swapping(path, flags, *args, **kwargs):
        if str(path) != str(frame):
            return real_open(path, flags, *args, **kwargs)
        os.rename(str(frame), str(aside))
        os.symlink(str(secret), str(frame))
        handle = real_open(path, flags, *args, **kwargs)
        if afterwards == "put back":
            os.remove(str(frame))
            os.rename(str(aside), str(frame))
        return handle

    monkeypatch.setattr(os, "open", swapping)
    assert feed.open_frame(str(frame)) is None


def test_a_plain_file_is_one_file_to_lstat_and_to_fstat(tmp_path):
    """What 'open_frame' holds a file opened to where there is no O_NOFOLLOW: the name and the descriptor agree on it.

    Run on every system CI runs on, Windows among them - no link is made here -
    because Python has filled 'st_dev' and 'st_ino' differently for a name and
    for a descriptor there (3.12 changed how), and a disagreement would leave
    every frame unread.
    """
    frame = tmp_path / "frame-0.json"
    frame.write_bytes(b"0")
    handle = os.open(str(frame), os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        assert feed._identity(os.lstat(str(frame))) == feed._identity(os.fstat(handle))
    finally:
        os.close(handle)
    # And the file is read, as it is where there is no O_NOFOLLOW.
    with feed.open_frame(str(frame)) as opened:
        assert opened.read() == b"0"
