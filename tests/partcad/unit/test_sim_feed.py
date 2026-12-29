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
    if request.get("pidfile"):
        with open(request["pidfile"], "w") as f:
            f.write(str(os.getpid()))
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
        if request.get("junk") and k == 1 and producer.active:
            # Frames that are none, under the numbers it hands over next: the
            # frames after them are those whose time has come by then.
            for index in range(producer.count, producer.count + int(request["junk"])):
                partial = os.path.join(producer.spool, ".junk.partial")
                with open(partial, "w") as f:
                    f.write('{"index": %d, "time": "soon"}' % index)
                os.replace(partial, os.path.join(producer.spool, feed.frame_name(index)))
            producer.count += int(request["junk"])
        if request.get("fail_after") is not None and k == int(request["fail_after"]):
            raise RuntimeError("the stub simulator diverged at frame %d" % k)
        if request.get("gate") and k == int(request.get("gate_after", 4)):
            deadline = time.monotonic() + 60
            while not os.path.exists(request["gate"]) and time.monotonic() < deadline:
                time.sleep(0.05)
            # Whether it went on because it was let, or because it gave up.
            with open(os.path.join(path, "gate.json"), "w") as f:
                f.write("true" if os.path.exists(request["gate"]) else "false")
    return {
        "success": True,
        "before": {"time": 0.0, "bodies": pose(0)},
        "after": {"time": steps / producer.rate, "bodies": pose(steps)},
    }
"""

PACKAGE = sim_fixtures.PACKAGE.replace(
    "  boxed:\n",
    "  feeding:\n    path: feeding_sim.py\n    format: stubfmt\n    feed: poses\n  boxed:\n",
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
    assert open(os.path.join(str(result.record), "gate.json")).read() == "true"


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


def test_a_run_whose_frames_are_refused_by_the_thousand_says_how_many_when_it_ends(ctx, caplog):
    """Review W4 of stage 9: a run handing over 100,000 frames that were none said the one sentence of them as they
    were refused (review V6) and nothing when it ended. It ends saying how many, and which, once."""
    import logging

    with caplog.at_level(logging.WARNING):
        result = _run(ctx, params={"junk": 1000, "steps": 1010})
    assert result.error is None
    said = [r.getMessage() for r in caplog.records if "it handed over were refused" in r.getMessage()]
    assert len(said) == 1, said
    assert "1000 frames it handed over were refused, as said above (frames 2 to 1001): they are left out" in said[0]
    # Frames 0 and 1, and 1002 to 1010.
    assert "drawn from the 11 frames it kept" in said[0], said
    assert result.result["feed"]["refused"] == [[2, 1001]]
    # And as they were refused: one sentence, not a thousand.
    refusals = [r.getMessage() for r in caplog.records if "is not one" in r.getMessage()]
    assert len(refusals) == 1 and refusals[0].endswith(" - and 999 more like it"), refusals


def test_a_run_read_back_from_the_cache_says_its_feed_and_runs_nothing(ctx):
    first = _run(ctx)
    again = _run(ctx)
    assert again.result["feed"] == first.result["feed"]
    # 'fresh' runs it again whatever the cache holds: what a render whose
    # frames are gone asks for.
    recorder = Recorder()
    _run(ctx, recorder, fresh=True)
    assert recorder.indices == list(range(11))


# --------------------------------------------------------------------------- #
# Many frames: the descriptor limit, a store that fails, the bound              #
# --------------------------------------------------------------------------- #

# Stores and reads back 'count' frames through a files cache of its own, under a
# descriptor limit of 'limit': what a run of minutes asks of the cache.
_MANY_FRAMES = """
import asyncio, json, resource, sys, types

from partcad import feeds
from partcad.cache import Cache
from partcad_utils import feed

directory, count, limit = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
resource.setrlimit(resource.RLIMIT_NOFILE, (limit, hard))
config = types.SimpleNamespace(
    cache=True, internal_state_dir=directory, cache_min_entry_size=1, cache_max_entry_size=1 << 20
)
frames = feeds.Frames(Cache("artifacts", config), "a-run-of-%d-frames" % count)
pose = {"block": {"pos": [0.0, 0.0, 1.0], "quat": [1.0, 0.0, 0.0, 0.0]}}
made = [(i, None, feed.encode(feed.frame(i, i / 25.0, pose))) for i in range(count)]
stored = asyncio.run(frames.store_async(made))
read = asyncio.run(frames.read_async(range(count)))
print(json.dumps({"stored": stored, "read": None if read is None else len(read), "problems": frames.problems}))
"""


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX descriptor limit")
@pytest.mark.parametrize("count, limit", [(1501, 1024), (251, 256), (5000, 256)])
def test_a_run_of_thousands_of_frames_is_stored_and_read_back_whole_under_the_usual_descriptor_limit(
    tmp_path, count, limit
):
    """Every frame at once ran out of descriptors: the first look worked, every later one ran the run again."""
    import subprocess

    # The 'partcad' under test, not whichever the interpreter's path finds.
    source = os.path.dirname(os.path.dirname(os.path.abspath(pc.__file__)))
    environment = dict(os.environ, PYTHONPATH=os.pathsep.join([source, os.environ.get("PYTHONPATH", "")]))
    done = subprocess.run(
        [sys.executable, "-c", _MANY_FRAMES, str(tmp_path / "state"), str(count), str(limit)],
        capture_output=True,
        text=True,
        timeout=600,
        env=environment,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    answer = json.loads(done.stdout.strip().splitlines()[-1])
    assert answer == {"stored": count, "read": count, "problems": []}


def test_a_run_whose_frames_were_not_all_stored_says_what_failed_and_is_not_cached(ctx, monkeypatch, caplog):
    import logging

    real = feeds.Frames.store_async

    async def failing(self, frames):
        frames = list(frames)
        if frames and frames[-1][0] >= 5:
            self.problems.append("[Errno 24] Too many open files")
            return 0
        return await real(self, frames)

    monkeypatch.setattr(feeds.Frames, "store_async", failing)
    with caplog.at_level(logging.WARNING):
        first = _run(ctx)
    assert first.error is None
    said = [r.getMessage() for r in caplog.records if "could not be stored in the cache" in r.getMessage()]
    assert said and "of its 11 frames" in said[0] and "Too many open files" in said[0]
    assert "is not cached and a later look runs it again" in said[0]
    assert not [r for r in caplog.records if "was replaced while it ran" in r.getMessage()]
    # Not cached: the next look runs it, and is told of every frame.
    monkeypatch.setattr(feeds.Frames, "store_async", real)
    recorder = Recorder()
    _run(ctx, recorder)
    assert recorder.indices == list(range(11))


def test_a_run_stops_at_the_frames_it_may_keep_and_says_when(ctx, monkeypatch, caplog):
    """'simulation.maxFrames': the plugin is told the bound, stops there and says so, and the run says the time it reached.

    The cut run is cached saying it was cut, and by what; a look that may keep
    no more reads it back, and one that may keep more runs it again.
    """
    import logging

    monkeypatch.setattr(ctx.user_config, "simulation_max_frames", 4)
    recorder = Recorder()
    with caplog.at_level(logging.INFO):
        result = _run(ctx, recorder)
    assert result.error is None
    assert recorder.indices == [0, 1, 2, 3]
    assert result.result["feed"]["frames"] == 4
    assert result.result["feed"]["cut"] == {"frames": 4, "time": pytest.approx(0.12)}
    asked = json.load(open(os.path.join(str(result.record), "asked.json")))
    assert asked["feed"]["limit"] == 4
    said = [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING and "frames a run keeps" in r.getMessage()
    ]
    assert len(said) == 1 and "reached the 4 frames a run keeps" in said[0] and "at t = 0.12 s" in said[0]

    # The same bound: read back, cut as it was, and not run again.
    caplog.clear()
    with caplog.at_level(logging.INFO):
        again = _run(ctx, Recorder())
    assert again.result["feed"]["cut"]["frames"] == 4
    assert not [r for r in caplog.records if "running it again" in r.getMessage()]

    # A bound that keeps more: what ran past the old one is asked for, so it runs.
    monkeypatch.setattr(ctx.user_config, "simulation_max_frames", 100)
    caplog.clear()
    recorder = Recorder()
    with caplog.at_level(logging.INFO):
        more = _run(ctx, recorder)
    assert [
        r for r in caplog.records if "was cut at 4 frames, and 100 may be kept now: running it again" in r.getMessage()
    ]
    assert recorder.indices == list(range(11))
    assert more.result["feed"]["frames"] == 11 and "cut" not in more.result["feed"]


def test_a_producer_the_bound_stops_says_so_once_and_writes_no_frame_past_it(tmp_path):
    from partcad_utils import feed as pc_feed

    spool = tmp_path / "spool"
    spool.mkdir()
    producer = pc_feed.Producer(
        {pc_feed.REQUEST_KEY: {pc_feed.SPOOL: str(spool), pc_feed.LIMIT: 2}, pc_feed.SPOOL_KEY: str(spool)}
    )
    for k in range(5):
        if producer.due(k / 25.0):
            producer.frame(k / 25.0, {"a": {"pos": [0, 0, k], "quat": [1, 0, 0, 0]}})
    producer.frame(9.0, {"a": {"pos": [0, 0, 9], "quat": [1, 0, 0, 0]}})
    assert sorted(os.listdir(spool)) == [pc_feed.CUT, pc_feed.frame_name(0), pc_feed.frame_name(1), pc_feed.MANIFEST]
    assert pc_feed.decode_cut((spool / pc_feed.CUT).read_bytes()) == {
        "version": pc_feed.VERSION,
        "frames": 2,
        "time": pytest.approx(0.08),
    }
    assert producer.cut == pytest.approx(0.08)


def test_the_bound_is_a_setting_of_its_own():
    from partcad_utils import feed as pc_feed
    from partcad_utils.user_config import UserConfig

    assert UserConfig().simulation_max_frames == 90000
    asked = {"feed": {"spool": "/s", "limit": 7}, "feed_spool": "/s"}
    assert pc_feed.requested(asked)["limit"] == 7
    for nonsense in (0, -1, True, "7", 10**9):
        assert pc_feed.requested({"feed": {"spool": "/s", "limit": nonsense}})["limit"] == pc_feed.MAX_FRAMES


# --------------------------------------------------------------------------- #
# A sandbox that is sent files                                                 #
# --------------------------------------------------------------------------- #


class _ContainerService:
    """The container's own service, loaded from its file and called in process, in frames.

    What a 'docker' sandbox in upload mode talks to, minus the container: the
    real 'execute' unpacking what it is sent, running the wrapper with this
    interpreter as "python" (prepended, as 'remote_sandbox' prepends the
    environment's) and sending back what it wrote - and the real 'collect',
    answered beside it.
    """

    def __init__(self, module, key):
        self.module = module
        self.key = key
        self.collected = []
        # Every call but 'execute', as '(method, params)', in the order made.
        self.asked = []
        # What each 'execute' declared may be asked of it while it runs.
        self.declared = []

    def protocol(self):
        return self.module.PROTOCOL

    def call(self, method, params, timeout=None):
        params = dict(params)
        if method == "execute":
            params["command"] = ["python"] + list(params["command"])
            self.declared.append(params.get("live"))
        else:
            self.asked.append((method, params))
        answer = self.module.dispatch({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, frames=True)
        if method == "collect":
            self.collected.extend(sorted(((answer.get("result") or {}).get("files") or {}).keys()))
        return answer

    def run(self, command, request, timeout=None, route=None):
        from partcad_utils import container_files

        return container_files.execute(self.call, self.key, command, request, timeout=timeout, route=route)


@pytest.fixture
def uploading(ctx, tmp_path, monkeypatch):
    """The context's sandbox made one that is sent files, through the real container service."""
    import importlib.util

    from partcad import runtime_python_remote
    from partcad_utils import container_service

    monkeypatch.setenv("PC_CONTAINER_ALLOWED_COMMANDS", json.dumps({"python": sys.executable}))
    monkeypatch.setenv("PC_CONTAINER_SANDBOX_ROOT", str(tmp_path / "pc-sandbox"))
    monkeypatch.setenv("PC_CONTAINER_STORE", str(tmp_path / "pc-store"))
    spec = importlib.util.spec_from_file_location("pc_container_json_rpc", container_service.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    service = _ContainerService(module, ("test_sim_feed", str(tmp_path)))

    class Uploading(runtime_python_remote.RemotePythonRuntime):
        def _client(self):
            return service

        def once(self):
            self.provisioned = True

        async def prepare_for_package(self, project, session=None):
            return None

        async def ensure_async(self, requirement, session=None, path=None, force=False):
            return None

    runtime = Uploading(ctx, image="partcad-test-image", endpoint="in-process")
    monkeypatch.setattr(ctx, "get_python_runtime", lambda *args, **kwargs: runtime)
    return service


def test_a_sandbox_sent_files_hands_the_frames_over_while_the_plugin_still_runs(ctx, uploading, tmp_path):
    """Upload mode: the spool is in the container, and 'collect' takes it out of there as the plugin writes."""
    gate = str(tmp_path / "gate")
    recorder = Recorder(gate=gate, after=4)
    result = _run(ctx, recorder, params={"gate": gate, "gate_after": 4})
    assert result.error is None, result.error
    # Let go because it had been told of frame 4 - which it could only have
    # been through 'collect', the command's answer being still to come.
    assert open(os.path.join(str(result.record), "gate.json")).read() == "true"
    assert recorder.indices == list(range(11))
    assert recorder.ended == [None]
    assert "frame-00000004.json" in uploading.collected
    # The run declared its spool, and only that, for 'collect' - under an id
    # every 'collect' was asked with (V12).
    (declared,) = [live for live in uploading.declared if live and live["collect"]]
    (spool,) = declared["collect"]
    assert os.path.dirname(spool) == os.path.join(ctx.user_config.internal_state_dir, "cache", "feeds")
    assert declared["deliver"] == [] and declared["tail"] == []
    collects = [params for method, params in uploading.asked if method == "collect"]
    assert collects and all(params["live"] == declared["id"] for params in collects)
    assert all(params["directory"] == declared["collect"][0] for params in collects)
    frames = asyncio.run(feeds.Frames(ctx.cache_artifacts, result.artifact_key).read_async(range(11)))
    assert [frame["index"] for frame in frames] == list(range(11))
    assert result.result["feed"]["manifest"]["bodies"] == ["block"]
    # Nothing of the feed is left on either side.
    assert os.listdir(os.path.join(ctx.user_config.internal_state_dir, "cache", "feeds")) == []
    assert not uploading.module._LIVE


def test_a_plugin_says_its_feed_once_and_it_is_no_parameter_of_it():
    """'feed: poses' or 'feed: mesh' (docs/design/export-and-render.md, 8): one of the kinds there are, held out of the request.

    A raster feed is the record's third kind, and not built: no kind of feed.
    """
    import types

    from partcad import output

    assert simulation.feed_of(types.SimpleNamespace(config={"feed": "poses"})) == "poses"
    assert simulation.feed_of(types.SimpleNamespace(config={"feed": "mesh"})) == "mesh"
    for said in ("raster", ["poses"], None, 3):
        assert simulation.feed_of(types.SimpleNamespace(config={"feed": said})) is None
    assert output.FEED_KEY in output.SIMULATION_KEYS


def test_the_schema_takes_the_feed_there_is_and_refuses_another():
    import jsonschema

    from partcad.lint.all import get_partcad_schema

    validator = jsonschema.Draft7Validator(get_partcad_schema())
    for kind in ("poses", "mesh"):
        good = {"simulation": {"mujoco": {"path": "s.py", "feed": kind}}}
        assert not list(validator.iter_errors(good)), kind
    bad = {"simulation": {"mujoco": {"path": "s.py", "feed": "raster"}}}
    assert list(validator.iter_errors(bad))


class _KillingHostRuntime(sim_fixtures.HostRuntime):
    """This interpreter as the sandbox, killing its process when its run is cancelled - as every real sandbox does."""

    async def run_async(self, command, stdin="", cwd=None, session=None, timeout=None):
        from partcad import process_output
        from partcad import runtime as pc_runtime

        process = await asyncio.create_subprocess_exec(
            sys.executable,
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            out, err = await process.communicate(pc_runtime.stdin_bytes(stdin))
        except asyncio.CancelledError:
            process.kill()
            await process.wait()
            raise
        return process.returncode, process_output.answer(out), process_output.decode(err)


def test_a_run_whose_request_is_stopped_stops_its_plugin_and_its_listener_is_told(ctx, tmp_path, monkeypatch):
    """W3: cancelled by its client, or its client gone, the plugin is stopped where it waits - not run on for nobody."""
    import time

    import psutil

    from partcad_utils import interruption

    monkeypatch.setattr(ctx, "get_python_runtime", lambda *args, **kwargs: _KillingHostRuntime())
    scope = interruption.Scope()
    pidfile = tmp_path / "plugin.pid"

    class Stopper(Recorder):
        def frames(self, manifest, frames):
            super().frames(manifest, frames)
            if any(index >= 4 for index, _frame in frames):
                scope.interrupt("the client went away")

    recorder = Stopper()
    started = time.monotonic()
    with interruption.serving(scope):
        with pytest.raises(interruption.Interrupted):
            # The plugin waits a minute after frame 4 for a gate nobody opens.
            _run(ctx, recorder, params={"gate": str(tmp_path / "never"), "gate_after": 4, "pidfile": str(pidfile)})
    assert time.monotonic() - started < 45
    pid = int(pidfile.read_text())
    assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    # Told the run is over, with why - so that what draws it closes what it drew.
    assert len(recorder.ended) == 1 and recorder.ended[0] is not None
    assert 4 in recorder.indices
