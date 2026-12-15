#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A simulation plugin that writes a poses feed (docs/design/export-and-render.md, 4.2 and 4.3).

With a fixture plugin that feeds slowly enough to be watched: it writes its
frames with the producer's side of 'partcad_utils.feed' and, where the test asks,
waits for a file before going on - which the test writes once it has been told
of the frames before it. So "live" is held to what it means (frames handed over
while the plugin is still running) without a sleep sized to a machine. The
sandbox is this interpreter ('HostRuntime'), the wrapper and the plugin run for
real, and the frames land in a files cache of the test's own.
"""

import asyncio
import json
import os
import sys

import pytest

import partcad as pc
from partcad import feeds, simulation

sys.path.insert(0, os.path.dirname(__file__))
import test_sim_check as sim_fixtures  # noqa: E402

sys.path.pop(0)

# A plugin that writes where the block is at each frame, falling 0.4 of a
# millimetre a frame from ten, at the feed's rate - and, asked to, waits after
# frame 'gate_after' for 'gate' to exist, and fails after frame 'fail_after'.
FEEDING_SIMULATOR = """
import os
import time

import feed


def pose(k):
    return {"block": {"pos": [0.0, 0.0, 10.0 - 0.4 * k], "quat": [1.0, 0.0, 0.0, 0.0]}}


def process(path, request):
    producer = feed.Producer(request)
    with open(os.path.join(path, "asked.json"), "w") as f:
        import json

        json.dump({key: request.get(key) for key in ("feed", "snapshot", "video")}, f)
    producer.manifest(["block"], [{"kind": "plane", "origin": [0, 0, 0], "normal": [0, 0, 1]}])
    steps = int(request.get("steps", 10))
    for k in range(steps + 1):
        time_ = k / producer.rate
        if producer.due(time_):
            producer.frame(time_, pose(k))
        if request.get("stray") and k == 1 and producer.active:
            with open(os.path.join(producer.spool, "stray.bin"), "w") as f:
                f.write("not a frame")
        if request.get("fail_after") is not None and k == int(request["fail_after"]):
            raise RuntimeError("the stub simulator diverged at frame %d" % k)
        if request.get("gate") and k == int(request.get("gate_after", 4)):
            deadline = time.monotonic() + 120
            while not os.path.exists(request["gate"]) and time.monotonic() < deadline:
                time.sleep(0.05)
    return {
        "success": True,
        "before": {"time": 0.0, "bodies": pose(0)},
        "after": {"time": steps / producer.rate, "bodies": pose(steps)},
    }
"""

PACKAGE = sim_fixtures.PACKAGE.replace(
    "  boxed:\n",
    "  feeding:\n    path: feeding_sim.py\n    format: stubfmt\n    feeds: [poses]\n  boxed:\n",
).replace(
    "          path: :stub\n          validation: after",
    "          path: :feeding\n          validation: after",
)


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    sim_fixtures.write_package(root, PACKAGE)
    (root / "feeding_sim.py").write_text(FEEDING_SIMULATOR, encoding="utf-8")
    context = pc.Context(str(root))
    sim_fixtures._equip(context, tmp_path, monkeypatch)
    monkeypatch.setattr(context.user_config, "internal_state_dir", str(tmp_path / "state"), raising=False)
    return context


def _run(ctx, listener=None, params=None, viewport=None, fresh=False):
    block = ctx.get_project("//sim").get_part("block")
    (declaration,) = simulation.of_shape(block)
    if params:
        declaration.params.update(params)
    return asyncio.run(
        simulation.run_async(ctx, block, "part", declaration, viewport=viewport, listener=listener, fresh=fresh)
    )


class Recorder(feeds.Listener):
    def __init__(self, gate=None, after=4):
        self.batches = []
        self.ended = []
        self.gate = gate
        self.after = after

    def frames(self, manifest, frames):
        self.batches.append((manifest, [index for index, _frame in frames]))
        if self.gate and any(index >= self.after for index, _frame in frames):
            # Told of the frames before the gate while the plugin waits on it:
            # live. Only now may it go on.
            with open(self.gate, "w") as f:
                f.write("go")

    def end(self, error=None):
        self.ended.append(error)

    @property
    def indices(self):
        return [index for _manifest, batch in self.batches for index in batch]


def test_a_plugin_that_feeds_is_asked_for_its_poses_and_no_picture(ctx):
    result = _run(ctx)
    assert result.error is None and result.passed, result.error
    asked = json.loads(open(os.path.join(str(result.record), "asked.json")).read())
    assert asked["snapshot"] is None and asked["video"] is None
    assert asked["feed"]["kind"] == "poses" and asked["feed"]["rate"] == simulation.FEED_RATE
    summary = result.result["feed"]
    assert summary["frames"] == 11 and summary["manifest"]["added"][0]["kind"] == "plane"
    # Every frame is a cache entry under the run's key, read back in order.
    frames = asyncio.run(feeds.Frames(ctx.cache_artifacts, result.artifact_key).read_async(range(11)))
    assert [frame["bodies"]["block"]["pos"][2] for frame in frames] == [10.0 - 0.4 * k for k in range(11)]
    # And nowhere else: the spool is gone, and no frame is in the record.
    spools = os.path.join(ctx.user_config.internal_state_dir, "cache", "feeds")
    assert os.listdir(spools) == []
    assert not [name for name in os.listdir(str(result.record)) if name.startswith("frame-")]


def test_frames_are_handed_over_while_the_plugin_still_runs(ctx, tmp_path):
    gate = str(tmp_path / "gate")
    recorder = Recorder(gate=gate, after=4)
    result = _run(ctx, recorder, params={"gate": gate, "gate_after": 4})
    assert result.error is None, result.error
    # The plugin waited after frame 4 until it had been told of it: so frames
    # 0 to 4 were handed over before it went on, and the rest after.
    assert recorder.indices == list(range(11))
    assert recorder.ended == [None]
    assert recorder.batches[0][0]["bodies"] == ["block"]


def test_the_viewpoint_and_the_size_leave_the_question_of_a_run_that_feeds(ctx, monkeypatch):
    first = _run(ctx)
    second = _run(ctx, viewport={"viewport_origin": [0, -1, 0], "viewport_up": [0, 0, 1]})
    assert first.artifact_key == second.artifact_key
    monkeypatch.setattr(ctx.user_config, "simulation_video_resolution", "480p", raising=False)
    assert _run(ctx).artifact_key == first.artifact_key


def test_a_run_that_fails_halfway_has_handed_over_what_ran(ctx):
    recorder = Recorder()
    result = _run(ctx, recorder, params={"fail_after": 5})
    assert "diverged at frame 5" in (result.error or "")
    assert recorder.indices == list(range(6))
    assert recorder.ended and "diverged" in recorder.ended[0]
    # Stored as they landed, under the key the run would have had.
    frames = asyncio.run(feeds.Frames(ctx.cache_artifacts, result.artifact_key).read_async(range(6)))
    assert [frame["index"] for frame in frames] == list(range(6))


def test_what_is_no_frame_in_the_spool_is_removed_unread_and_said(ctx, caplog):
    import logging

    with caplog.at_level(logging.WARNING):
        result = _run(ctx, params={"stray": True})
    assert result.error is None
    assert any("'stray.bin' is no frame of the feed" in r.getMessage() for r in caplog.records)
    assert result.result["feed"]["frames"] == 11


def test_a_run_read_back_from_the_cache_says_its_feed_and_runs_nothing(ctx):
    first = _run(ctx)
    again = _run(ctx)
    assert again.result["feed"] == first.result["feed"]
    # 'fresh' runs it again whatever the cache holds: what a render whose
    # frames are gone asks for.
    recorder = Recorder()
    _run(ctx, recorder, fresh=True)
    assert recorder.indices == list(range(11))
