#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'pc qual sim render' of a plugin that writes its poses (docs/design/export-and-render.md, 4.2 to 4.4, 9).

The daemon's method against a real scene - the built-in 'subject' world holding
a real 10 mm cube, a body named 'subject' - and a fixture plugin that writes a
poses feed with the producer's side of 'partcad_utils.feed', falling 0.4 mm a
frame, and counts its runs. The sandbox is this interpreter ('HostRuntime'),
the wrapper, the plugin and the renderer run for real, and the frames land in a
files cache of the test's own.

Specifications 5 (a render does not run the producer: another view, size or
stretch draws from the frames the cache holds), 9 (a moment is a frame, refused
past the end with the run's length), 15 (one viewpoint, said once) and 17 (a feed
is live and leaves no files: the client is told of each frame, a video drawn live
grows on the client, and a run stopped halfway leaves the video of what ran),
the last through a recording client: the daemon's own logging backend
forwarding to a hook, as it forwards to a connection.
"""

import base64
import glob
import json
import logging
import os
import shutil
import struct
import sys

import pytest
from PIL import Image

import partcad
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

sys.path.append(os.path.join(os.path.dirname(partcad.__file__), "builtin", "render"))
import video_encode  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "partcad", "unit"))
import handed_out  # noqa: E402 - a helper of these tests, beside 'test_sim_check'
import test_sim_check as sim_fixtures  # noqa: E402
import test_sim_feed as feed_fixtures  # noqa: E402
import webm_codec  # noqa: E402 - a helper of these tests, beside 'handed_out'

sys.path.pop(0)

from partcad_cli.click import exported  # noqa: E402

pytestmark = pytest.mark.cad

PACKAGE = """\
name: //sim
simulation:
  feeding:
    path: feeding_sim.py
    format: stubfmt
    nickname: Feeding simulator
    feed: poses
export:
  stubfmt:
    path: write_scene.py
    extension: txt
parts:
  block:
    type: step
    path: cube.step
    render:
      png:
        viewport_origin: [0, -1, 0.2]
        viewport_up: [0, 0, 1]
    qual:
      sim:
        falls:
          desc: The block falls
          path: :feeding
          validation: after["bodies"]["subject"]["pos"][2] < 0
"""

# Falls 0.4 mm a frame for 'steps' frames, at the feed's rate; fails after frame
# 'fail_after' where asked; counts its runs in PC_TEST_RUNS; and, where
# PC_TEST_GATE names a file, waits after frame 8 until it is there, then says
# in '<gate>.seen' whether it went on because it was let or because it gave up.
FEEDING_SIMULATOR = """
import os
import time

import feed


def pose(k):
    found = {"subject": {"pos": [0.0, 0.0, -0.4 * k], "quat": [1.0, 0.0, 0.0, 0.0]}}
    if os.environ.get("PC_TEST_EXTRA_BODY"):
        # A body PartCAD did not name, which the plugin names in its manifest as well.
        found[os.environ["PC_TEST_EXTRA_BODY"]] = {"pos": [1.0, 2.0, 3.0], "quat": [1.0, 0.0, 0.0, 0.0]}
    return found


def process(path, request):
    with open(os.environ["PC_TEST_RUNS"], "a") as f:
        f.write("run\\n")
    if os.environ.get("PC_TEST_PIDFILE"):
        with open(os.environ["PC_TEST_PIDFILE"], "w") as f:
            f.write(str(os.getpid()))
    producer = feed.Producer(request)
    producer.manifest(sorted(pose(0)), [{"kind": "plane", "origin": [0, 0, -20], "normal": [0, 0, 1]}])
    if request.get("fail_first"):
        raise RuntimeError("the stub simulator diverged before its first frame")
    steps = int(request.get("steps", 25))
    for k in range(steps + 1):
        if request.get("spoil") is not None and k == int(request["spoil"]):
            # A frame at a time no drawing holds, written whole under its
            # number as a frame is: PartCAD refuses it as it lands.
            name = feed.frame_name(producer.count)
            partial = os.path.join(producer.spool, "." + name + ".partial")
            with open(partial, "wb") as f:
                f.write(feed.encode(dict(feed.frame(producer.count, 0.0, pose(k)), time=1e30)))
            os.replace(partial, os.path.join(producer.spool, name))
            producer.count += 1
            continue
        producer.frame(k / producer.rate, pose(k))
        if request.get("fail_after") is not None and k == int(request["fail_after"]):
            raise RuntimeError("the stub simulator diverged at frame %d" % k)
        gate = os.environ.get("PC_TEST_GATE")
        if gate and k == 8:
            deadline = time.monotonic() + 60
            while not os.path.exists(gate) and time.monotonic() < deadline:
                time.sleep(0.05)
            with open(gate + ".seen", "w") as f:
                f.write("true" if os.path.exists(gate) else "false")
    return {
        "success": True,
        "before": {"time": 0.0, "bodies": pose(0)},
        "after": {"time": steps / producer.rate, "bodies": pose(steps)},
    }
"""


@pytest.fixture
def fed(tmp_path, monkeypatch):
    import build123d as bd

    root = tmp_path / "workspace"
    root.mkdir()
    bd.export_step(bd.Box(10, 10, 10), str(root / "cube.step"))
    (root / "feeding_sim.py").write_text(FEEDING_SIMULATOR, encoding="utf-8")
    (root / "write_scene.py").write_text("output = {'success': True}\n", encoding="utf-8")
    (root / "partcad.yaml").write_text(PACKAGE, encoding="utf-8")
    runs = tmp_path / "runs.txt"
    runs.write_text("")
    monkeypatch.setenv("PC_TEST_RUNS", str(runs))
    monkeypatch.chdir(root)
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(str(root))
    sim_fixtures._equip(session.partcad_ctx, tmp_path, monkeypatch)
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    return session, runs


def _render(session, **params):
    handed_out.needs_a_video_encoder(params)
    return handed_out.read(operations.qual_sim_render(session, {"object": "block", **params}))


def _runs(runs):
    return runs.read_text().count("run")


def _file(answer, tmp_path, name):
    (entry,) = answer["exports"]
    path = tmp_path / name
    path.write_bytes(entry["files"][0]["content"])
    return path


@pytest.fixture
def asked(monkeypatch):
    """Every request a render script was handed, as it was handed it."""
    from partcad import record_render

    seen = []
    original = record_render.render_async

    async def recording(ctx, shape, impl, inputs, request, path, **kwargs):
        # As the script is handed it: the type as layered, the request over it.
        seen.append(dict(impl.parameters, **request))
        return await original(ctx, shape, impl, inputs, request, path, **kwargs)

    monkeypatch.setattr(record_render, "render_async", recording)
    return seen


@pytest.fixture
def unhurried(monkeypatch):
    """A watch that keeps up within a minute rather than a second ('run_render.KEEP_UP_SECONDS').

    For the tests of what is done with a watch that passed over no frame: on a machine the whole suite shares, a
    drawing more than a second late is passed over (review V11 of stage 9), and the watch is then a preview - which
    is not what those tests are about. What a watch passes over to keep up is held in 'test_run_poses'."""
    from partcad import run_render

    monkeypatch.setattr(run_render, "KEEP_UP_SECONDS", 60.0)


def test_a_fed_run_is_drawn_from_any_viewpoint_size_and_stretch_without_running_it_again(fed, tmp_path):
    """Specification 5."""
    session, runs = fed
    sheet = _render(session, format="png", credit=False)
    assert sheet["failed"] == [] and _runs(runs) == 1
    with Image.open(_file(sheet, tmp_path, "sheet.png")) as image:
        assert image.size[0] >= 1600
    front = _render(session, format="png", view="front", at=0.4, size="320x240")
    video = _render(session, format="webm", size="160x120", **{"from": 0.2, "to": 0.6})
    assert front["failed"] == [] and video["failed"] == []
    with Image.open(_file(front, tmp_path, "front.png")) as image:
        assert image.size == (320, 240)
    found = video_encode.discover(str(_file(video, tmp_path, "run.webm")))
    assert (found["width"], found["height"]) == (160, 120)
    assert abs(found["duration"] - 0.4) < 0.05
    # Drawn from the frames the cache holds: the simulator ran once.
    assert _runs(runs) == 1


def test_a_moment_past_the_end_is_refused_with_the_run_s_length(fed, caplog):
    """Specification 9: the run is 26 frames at 25 a second - 1.04 s long, as a recording of it would be."""
    session, runs = fed
    with caplog.at_level(logging.ERROR):
        answer = _render(session, format="png", at=3)
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    assert any("the run is 1.04 s long, so there is no frame at 3 s" in r.getMessage() for r in caplog.records)


def test_a_run_its_bound_cut_says_so_wherever_its_length_is_said(fed, monkeypatch, caplog, asked):
    """'simulation.maxFrames': the length a refusal says, and the sheet, say the run was cut, when and by what."""
    session, runs = fed
    monkeypatch.setattr(session.partcad_ctx.user_config, "simulation_max_frames", 10)
    with caplog.at_level(logging.ERROR):
        answer = _render(session, format="png", at=3)
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    assert any(
        "the run is 0.4 s long (cut at t = 0.36 s by the 10 frames a run keeps: 'simulation.maxFrames', "
        "PC_SIMULATION_MAX_FRAMES), so there is no frame at 3 s" in r.getMessage()
        for r in caplog.records
    )
    assert _render(session, format="png")["failed"] == []
    rows = [row["text"] for row in (asked[-1].get("sheet") or {}).get("legend_rows") or ()]
    assert "Drawn up to t = 0.36 s: a run keeps 10 frames ('simulation.maxFrames')" in rows
    assert _runs(runs) == 1


def test_a_range_asked_of_a_run_that_hands_over_no_values_is_refused_saying_why(fed, caplog):
    """Review V8 of stage 9: a run drawn from its poses is in its own colours - '--range' colours nothing of it."""
    session, _runs = fed
    with caplog.at_level(logging.ERROR):
        answer = _render(session, format="png", at=0.4, range="0:1")
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    said = "\n".join(r.getMessage() for r in caplog.records)
    assert (
        "'range' is what the colours of a run's values span, and this run hands over none: its plugin hands "
        "over where its bodies are ('feed: poses')" in said
    ), said


def test_a_frame_the_cache_no_longer_holds_runs_the_simulation_again(fed):
    """A frame is a cache entry nothing else refers to: one that is gone is a miss, as any other (4.3)."""
    session, runs = fed
    assert _render(session, format="png")["failed"] == []
    assert _runs(runs) == 1
    cache_dir = os.path.join(session.partcad_ctx.user_config.internal_state_dir, "cache")
    entries = [path for path in glob.glob(os.path.join(cache_dir, "**", "*"), recursive=True) if "frame-" in path]
    assert entries, "the frames are cache entries"
    os.remove(entries[len(entries) // 2])
    answer = _render(session, format="webm", size="160x120")
    assert answer["failed"] == [] and _runs(runs) == 2


def test_a_look_reads_and_stages_only_the_frames_it_draws(fed, monkeypatch):
    """A frame the cache no longer holds is a miss only where it is drawn: '--at 0.2' is frame 5, and 12 is not read."""
    from partcad import feeds, run_render

    session, runs = fed
    assert _render(session, format="png")["failed"] == []
    assert _runs(runs) == 1
    cache_dir = os.path.join(session.partcad_ctx.user_config.internal_state_dir, "cache")
    (twelve,) = [
        path for path in glob.glob(os.path.join(cache_dir, "**", "*"), recursive=True) if feeds.entry_name(12) in path
    ]
    os.remove(twelve)
    staged = []
    real = run_render.Fuser.put_frames

    def put_frames(self, frames):
        frames = list(frames)
        staged.extend(index for index, _frame in frames)
        return real(self, frames)

    monkeypatch.setattr(run_render.Fuser, "put_frames", put_frames)
    answer = _render(session, format="png", at=0.2)
    assert answer["failed"] == [] and _runs(runs) == 1
    assert staged == [5]
    # A stretch that holds frame 12 is a miss, and runs it again.
    staged.clear()
    answer = _render(session, format="webm", size="160x120", **{"from": 0.4, "to": 0.6})
    assert answer["failed"] == [] and _runs(runs) == 2


def test_a_look_is_drawn_from_the_frames_it_names(fed):
    from partcad import run_render

    assert list(run_render.wanted({"at": 0.2}, 26, 25.0)) == [5]
    assert list(run_render.wanted({"at": 0.039}, 26, 25.0)) == [0]
    assert list(run_render.wanted({"at": 9.0}, 26, 25.0)) == [25]
    assert list(run_render.wanted({"from": 0.4, "to": 0.6}, 26, 25.0)) == [10, 11, 12, 13, 14]
    assert list(run_render.wanted({}, 26, 25.0)) == list(range(26))
    assert list(run_render.wanted({"at": "soon"}, 26, 25.0)) == list(range(26))


def test_one_viewpoint_aims_the_design_and_both_renders_of_its_run(fed, asked):
    """Specification 15: the object's 'render: png:' camera aims the sheet and the video alike, unless nearer says otherwise."""
    session, _runs_file = fed
    _render(session, format="png", credit=False)
    _render(session, format="webm", size="160x120")
    sheet, video = asked
    assert sheet["viewport_origin"] == [0, -1, 0.2] and video["viewport_origin"] == [0, -1, 0.2]
    # The simulation's own 'render:' is nearer, and says otherwise for the video.
    block = session.partcad_ctx.get_part("//sim:block")
    block.config["qual"]["sim"]["falls"]["render"] = {"webm": {"viewport_origin": [1, 0, 0]}}
    del asked[:]
    _render(session, format="webm", size="160x120")
    _render(session, format="png", credit=False)
    video, sheet = asked
    assert video["viewport_origin"] == [1, 0, 0] and sheet["viewport_origin"] == [0, -1, 0.2]


def test_a_fed_run_asked_no_viewpoint_is_drawn_from_the_simulation_s_own_over_its_scene_s(
    fed, asked, tmp_path, monkeypatch
):
    """Review E2 of the N re-check (specification 15): a run drawn from its poses and asked for no viewpoint is drawn
    from where its pictures are taken - the simulation's own 'render:' over its scene's 'render: png:' - and from
    the drawing's own corner where neither says one, as before. Asked for the 'webm', the simulation's own 'png' is
    its camera too."""
    session, runs = fed

    def drawn():
        del asked[:]
        _render(session, format="webm", size="160x120")
        (request,) = asked
        return request.get("viewport_origin")

    # Nothing says one - the built-in world, and a block whose design says no camera: the drawing's own corner,
    # as before, with nothing put in its request.
    del session.partcad_ctx.get_part("//sim:block").config["render"]
    assert drawn() is None
    # A scene of the package's own rendered from A, and a block saying no camera of its design.
    root = os.path.dirname(session.partcad_ctx.get_project("//sim").config_path)
    builtin = os.path.join(os.path.dirname(partcad.__file__), "builtin", "scene")
    shutil.copy(os.path.join(builtin, "subject.assy"), os.path.join(root, "world.assy"))
    with open(os.path.join(root, "partcad.yaml"), encoding="utf-8") as f:
        declared = f.read()
    declared = declared.replace(
        "    render:\n      png:\n        viewport_origin: [0, -1, 0.2]\n        viewport_up: [0, 0, 1]\n", "", 1
    )
    assert "viewport_origin" not in declared
    declared = declared.replace(
        "          path: :feeding\n", "          path: :feeding\n          scene: //sim:world\n", 1
    )
    declared += (
        "scenes:\n"
        "  world:\n"
        "    type: assy\n"
        "    path: world.assy\n"
        "    render: {png: {viewport_origin: [50, 50, 300], viewport_up: [0, 1, 0]}}\n"
        "    parameters:\n"
        "      subject: {type: string, default: ''}\n"
        "      subject_kind: {type: string, default: part}\n"
        "      subject_offset: {type: string, default: '0 0 0 0 0 1 0'}\n"
    )
    with open(os.path.join(root, "partcad.yaml"), "w", encoding="utf-8") as f:
        f.write(declared)
    session.partcad_ctx = partcad.Context(root)
    sim_fixtures._equip(session.partcad_ctx, tmp_path, monkeypatch)
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    # The scene's.
    assert drawn() == [50.0, 50.0, 300.0]
    # The package's 'simulation: render: png:', the simulation's own, over the scene's.
    package = session.partcad_ctx.get_project("//sim")
    package.config_obj.setdefault("simulation", {})["render"] = {"png": {"viewport_origin": [0, -300, 40]}}
    assert drawn() == [0.0, -300.0, 40.0]
    # The 'qual: sim:' entry's over the package's.
    block = session.partcad_ctx.get_part("//sim:block")
    block.config["qual"]["sim"]["falls"]["render"] = {"png": {"viewport_origin": [0, -200, 60]}}
    assert drawn() == [0.0, -200.0, 60.0]
    # Asked for one, that one.
    del asked[:]
    _render(session, format="webm", size="160x120", viewport_origin=[1, 2, 3])
    assert asked[0]["viewport_origin"] == [1, 2, 3]
    # Run once in each world - a world is part of a run's question - and drawn from every viewpoint after from the
    # frames the cache holds: no viewpoint is part of a fed run's question.
    assert _runs(runs) == 2


@pytest.fixture
def client(monkeypatch):
    """A recording client: the daemon's logging backend forwarding to a hook, as it forwards to a connection."""
    from partcad_utils import logging as pc_logging
    from partcad_utils import logging_remote_server

    events = []
    monkeypatch.setattr(pc_logging.ops, "feed_event", logging_remote_server._feed_event)
    handler = logging_remote_server._ForwardHandler(events.append)
    monkeypatch.setattr(logging_remote_server, "_forward_handler", handler)
    logger = logging.getLogger("partcad")
    logger.addHandler(handler)
    try:
        yield events
    finally:
        logger.removeHandler(handler)


def _feed(events):
    return [event for event in events if str(event.get("kind", "")).startswith("feed_")]


def test_a_client_that_asked_is_told_of_each_frame_and_the_video_grows_on_it(fed, client, tmp_path):
    """Specification 17, and 9 of the record: 'live' asks for the feed's events; a poses frame is in the event itself."""
    from partcad_utils import feed, logging_remote_client

    session, _runs_file = fed
    answer = _render(session, format="webm", size="160x120", live=True)
    assert answer["failed"] == []
    events = _feed(client)
    kinds = [event["kind"] for event in events]
    # The start before anything, the end once and last of all: after the last
    # frame, and after the last piece of the video drawn beside the run.
    assert kinds[0] == feed.START_EVENT and kinds.count(feed.END_EVENT) == 1
    end = kinds.index(feed.END_EVENT)
    assert end == len(kinds) - 1
    frames = [event for event in events if event["kind"] == feed.FRAME_EVENT]
    assert [event["index"] for event in frames] == list(range(26))
    assert frames[10]["bodies"]["subject"]["pos"][2] == pytest.approx(-4.0)
    assert {event["simulation"] for event in events} == {"falls"}
    assert events[end]["frames"] == 26 and events[end]["error"] is None
    # The video drawn beside the run grew on the client as it went, under the
    # name the answer carries: piece by piece, each where the last one ended
    # while the run was drawn - it is written as a stream, nothing gone back
    # over (review of the re-check, W4), so what a client holds at any moment
    # plays as far as it got. Once it is closed it is written again as a file
    # that says how long it is (review D12), and what changed is sent again
    # over what came: the one time a piece goes back.
    pieces = [event for event in events if event["kind"] == feed.VIDEO_EVENT]
    assert pieces and pieces[0]["offset"] == 0
    reach, back = 0, None
    for at, piece in enumerate(pieces):
        if back is None and piece["offset"] < reach:
            back = at
        if back is None:
            assert piece["offset"] == reach
        reach = max(reach, piece["offset"] + len(base64.b64decode(piece["data"])))
    assert back is not None and back > 1, "the finished file was never sent: %s" % back
    out = tmp_path / "out"
    out.mkdir()
    growing = exported.Growing(str(out))
    for event in events:
        growing.event("log", event)
    growing.close()
    name = answer["exports"][0]["stem"] + ".webm"
    assert pieces[0]["name"] == name
    # When the end arrives, what grew is the answer's file, byte for byte (W2).
    whole = answer["exports"][0]["files"][0]["content"]
    assert events[end]["name"] == name and events[end]["video_size"] == len(whole)
    assert (out / name).read_bytes() == whole
    assert video_encode.discover(str(out / name))["width"] == 160
    # It says its length, and has its index: what the Multibody tab's player shows the length of.
    head = whole[: whole.index(b"\x1f\x43\xb6\x75")]
    assert b"\x44\x89" in head and b"\x1c\x53\xbb\x6b" in whole
    # A client that knows nothing of them passes them over, saying nothing.
    for event in events:
        logging_remote_client.handle(event)
    # Asked no codec, it is its type's own, VP9: what is saved (review E1).
    assert webm_codec.of(whole) == "vp9"


def test_a_run_watched_in_the_codec_the_editor_plays_grows_in_it_and_closes_saying_its_length(fed, client, tmp_path):
    """Review E1 of the N re-check: the Digital Thread watches a run asking its WebM in VP8, the codec its player
    plays. What grew on the client is VP8 from its first piece, and once closed it is the answer's file, byte for byte,
    with a Duration and Cues (review D12, again on VP8): the player says its length and seeks in it."""
    from partcad_utils import feed

    session, _runs_file = fed
    answer = _render(session, format="webm", size="160x120", live=True, codec="vp8")
    assert answer["failed"] == []
    events = _feed(client)
    pieces = [event for event in events if event["kind"] == feed.VIDEO_EVENT]
    assert pieces and pieces[0]["offset"] == 0
    assert webm_codec.of(base64.b64decode(pieces[0]["data"])) == "vp8"
    # What came before a piece went back over what came is the stream, and only the stream: the closed file's cue
    # points came after. Read as the stream's growth, they reached the editor's player - which appends what comes as a
    # stream - inside a cluster, and it stopped (review E1).
    streamed, back = bytearray(), False
    for piece in pieces:
        if piece["offset"] < len(streamed):
            back = True
            break
        streamed += base64.b64decode(piece["data"])
    assert back and b"\x1c\x53\xbb\x6b" not in bytes(streamed)
    out = tmp_path / "out"
    out.mkdir()
    growing = exported.Growing(str(out))
    for event in events:
        growing.event("log", event)
    growing.close()
    whole = answer["exports"][0]["files"][0]["content"]
    grown = (out / (answer["exports"][0]["stem"] + ".webm")).read_bytes()
    assert grown == whole and webm_codec.of(whole) == "vp8"
    head = whole[: whole.index(b"\x1f\x43\xb6\x75")]
    assert b"\x44\x89" in head and b"\x1c\x53\xbb\x6b" in whole
    played = tmp_path / "played.webm"
    played.write_bytes(whole)
    assert video_encode.discover(str(played))["duration"] == pytest.approx(1.0, abs=0.1)


@pytest.fixture
def drawn(monkeypatch):
    """The videos drawn, one entry each, by the file type's format: what was read back from the cache is not here."""
    from partcad.shape import Shape

    made = []
    original = Shape._run_implementation_async

    async def counting(self, ctx, impl, script, request, final_filepath):
        if str(request.get("output_format") or "").lower() == "video":
            made.append(impl.format_name)
        return await original(self, ctx, impl, script, request, final_filepath)

    monkeypatch.setattr(Shape, "_run_implementation_async", counting)
    return made


def _content(answer):
    return answer["exports"][0]["files"][0]["content"]


def _staying(session, steps=10):
    """The block falls 'steps' frames of 0.4 mm: ten stay inside the picture a run is framed on as it starts (the
    10 mm block with as much room again around it), twenty-five - the stub's own - leave it."""
    block = session.partcad_ctx.get_part("//sim:block")
    block.config["qual"]["sim"]["falls"]["params"] = {"steps": steps}


def _frames(content, tmp_path, name):
    """The frames of a video as arrays of pixels, 160 by 120, at 25 a second."""
    import numpy as np

    path = tmp_path / name
    path.write_bytes(content)
    return [np.asarray(frame, dtype=np.int16) for frame in video_encode.decode_frames(str(path), 160, 120, 25)]


def _drawn_whole(monkeypatch):
    """Render requests asked from now on draw again rather than read the render cache - their run read back as ever."""
    from partcad import cache_artifacts

    # A render is read back with the files its type wrote beside it
    # ('record_render', 'cache_artifacts.restore_files_async'); a run with
    # 'restore_async', which is left as it is.
    async def unread(_store, _key, _path):
        return None

    monkeypatch.setattr(cache_artifacts, "restore_files_async", unread)


def test_a_stored_watch_and_a_whole_draw_of_the_same_run_agree_frame_for_frame(
    fed, client, drawn, tmp_path, monkeypatch, unhurried
):
    """Review H4 of the G re-check: a watch that passed over nothing was stored as the run's video, and served - but
    framed otherwise than a whole draw of that run, the stack about half the size: the answer to one request depended
    on whether the run had been watched. A whole draw is framed as a live one is - on where the bodies start, with
    room - wherever the run stays inside that, so the two are one video."""
    session, runs = fed
    _staying(session)
    watched = _render(session, format="webm", size="160x120", codec="vp8", live=True, keep_up=True)
    assert watched["failed"] == [] and "skipped" not in watched["exports"][0]
    served = _render(session, format="webm", size="160x120", codec="vp8")
    assert _content(served) == _content(watched) and drawn == ["webm"]
    _drawn_whole(monkeypatch)
    whole = _render(session, format="webm", size="160x120", codec="vp8")
    assert drawn == ["webm", "webm"] and _runs(runs) == 1
    live, after = _frames(_content(watched), tmp_path, "live.webm"), _frames(_content(whole), tmp_path, "whole.webm")
    assert len(live) == len(after) == 11, (len(live), len(after))
    for index, (one, other) in enumerate(zip(live, after)):
        # The same pictures, encoded twice: what differs is the encoder's, a level or two in a pixel.
        assert abs(one - other).mean() < 2.0, (index, abs(one - other).mean())


def test_a_watch_a_body_left_the_picture_of_is_not_the_run_s_video(fed, client, drawn, tmp_path, unhurried):
    """Review H4: a run that goes further than the picture it starts in leaves the picture drawn live, and is framed
    on all it went through drawn whole - so the watch is not stored, and the request draws the whole video, once."""
    session, runs = fed
    watched = _render(session, format="webm", size="160x120", codec="vp8", live=True, keep_up=True)
    assert watched["failed"] == [] and "skipped" not in watched["exports"][0] and drawn == ["webm"]
    whole = _render(session, format="webm", size="160x120", codec="vp8")
    assert drawn == ["webm", "webm"] and _runs(runs) == 1 and _content(whole) != _content(watched)
    assert _content(_render(session, format="webm", size="160x120", codec="vp8")) == _content(whole)
    assert drawn == ["webm", "webm"]


def test_a_watch_that_kept_up_is_the_run_s_video_and_saving_it_draws_nothing_again(fed, client, drawn, unhurried):
    """Review G3 of the D re-check: the file a completed watch grew was not what the cache held, so the first
    'qual.sim.render -t webm' after it - "Save to ..." - drew everything again (55.3 s on four cores). A watch that
    passed over no frame IS the run's video: stored as the answer to the same request without 'live', and read back."""
    from partcad_utils import feed

    session, runs = fed
    # A run that stays inside the picture it starts in (review H4: one that leaves it is drawn whole, below).
    _staying(session)
    watched = _render(session, format="webm", size="160x120", codec="vp8", live=True, keep_up=True)
    assert watched["failed"] == [] and "skipped" not in watched["exports"][0]
    (end,) = [event for event in _feed(client) if event["kind"] == feed.END_EVENT]
    assert "skipped" not in end and end["frames"] == 11
    assert drawn == ["webm"]
    saved = _render(session, format="webm", size="160x120", codec="vp8")
    # Neither run again nor drawn again: the watched file, byte for byte.
    assert drawn == ["webm"] and _runs(runs) == 1
    assert _content(saved) == _content(watched)


def test_a_watch_s_renderer_is_ready_before_the_run_is_started(fed, client, monkeypatch):
    """Review H5 of the G re-check: a watch's renderer was started by the run's first frame, and was three seconds
    behind it before it drew anything - on a new state directory, the whole install of its sandbox behind. It is now
    started, and waited for until it says it is ready, before the plugin is."""
    from partcad import run_render

    session, runs = fed
    _staying(session)
    order = []
    original = run_render._until_ready

    async def waiting(holder):
        assert holder.get("ready"), "the renderer was not asked to say it is ready"
        order.append(("asked", _runs(runs)))
        await original(holder)
        # Seen ready - not given up on, nor ended - and the plugin not started yet.
        order.append(("ready", "ready" not in holder, _runs(runs)))

    monkeypatch.setattr(run_render, "_until_ready", waiting)
    answer = _render(session, format="webm", size="160x120", codec="vp8", live=True, keep_up=True)
    assert answer["failed"] == [] and _runs(runs) == 1
    assert order == [("asked", 0), ("ready", True, 0)], order
    # Read back from the cache, the run is not made: nothing is made ready for it.
    del order[:]
    assert _render(session, format="webm", size="120x90", codec="vp8", live=True, keep_up=True)["failed"] == []
    assert order == [] and _runs(runs) == 1


def test_a_watch_asked_at_its_pane_s_size_and_rate_is_the_video_saved_at_them(fed, client, drawn, tmp_path, unhurried):
    """Review H5: the Multibody tab asks a watch at its pane's size and at no more frames a second than are drawn
    there, and asks "Save to ..." of a run it watched at the same - so that a watch that is the run's video is read
    back, as before (review G3), and at another rate is another video."""
    session, runs = fed
    _staying(session)
    watched = _render(session, format="webm", size="160x120", fps=10, codec="vp8", live=True, keep_up=True)
    assert watched["failed"] == [] and "skipped" not in watched["exports"][0]
    saved = _render(session, format="webm", size="160x120", fps=10, codec="vp8")
    assert drawn == ["webm"] and _runs(runs) == 1 and _content(saved) == _content(watched)
    path = tmp_path / "watched.webm"
    path.write_bytes(_content(watched))
    # Ten frames a second of the run's 0.44 s: five, a tenth of a second each.
    assert video_encode.discover(str(path))["duration"] == pytest.approx(0.5, abs=0.05)
    # At the type's own rate it is another video, drawn once.
    whole = _render(session, format="webm", size="160x120", codec="vp8")
    assert drawn == ["webm", "webm"] and _runs(runs) == 1 and _content(whole) != _content(watched)


def test_a_run_that_fails_before_its_first_frame_says_its_own_error_and_its_renderer_stands_down(fed, client):
    """Review H5: the renderer is started before the run, so a run that fails before it hands over a frame leaves
    one waiting for frames that never come. It stands down; the answer is the run's own error, not the renderer's."""
    session, runs = fed
    block = session.partcad_ctx.get_part("//sim:block")
    block.config["qual"]["sim"]["falls"]["params"] = {"fail_first": True}
    answer = _render(session, format="webm", size="160x120", codec="vp8", live=True, keep_up=True)
    assert _runs(runs) == 1 and answer["failed"] == ["//sim:block: the simulation 'falls'"]
    said = [event["message"] for event in client if event.get("kind") == "log" and event["levelno"] >= logging.WARNING]
    assert any("diverged before its first frame" in line for line in said), said
    assert not any("handed over no frame" in line for line in said), said


def test_a_video_pc_drew_as_the_run_went_is_its_answer_the_next_time_too(fed, client, drawn):
    """The same for 'pc qual sim render -t webm', which grows its file as the run goes and never passes a frame over:
    the next ask of the same video - its run read back - is the file, not a second drawing of it."""
    session, runs = fed
    _staying(session)
    first = _render(session, format="webm", size="160x120", live=True)
    assert first["failed"] == [] and "skipped" not in first["exports"][0]
    again = _render(session, format="webm", size="160x120")
    assert drawn == ["webm"] and _runs(runs) == 1 and _content(again) == _content(first)
    # Another look is another question, drawn once.
    _render(session, format="webm", size="120x90")
    assert drawn == ["webm", "webm"]


def test_a_watch_that_fell_behind_is_a_preview_that_says_so_and_is_not_kept(fed, client, drawn, tmp_path, caplog):
    """Review G3: a watch shows the run as it happens. Its 101 frames land at once, before the renderer has drawn the
    first: it goes to the newest, holding the picture before it, so that the video lasts as long as the run. The
    answer, the feed's end and the file's title say it is a preview; it is not stored, and the whole video is drawn
    when it is asked for - once."""
    from partcad_utils import feed

    session, runs = fed
    block = session.partcad_ctx.get_part("//sim:block")
    block.config["qual"]["sim"]["falls"]["params"] = {"steps": 100}
    with caplog.at_level(logging.INFO):
        watched = _render(session, format="webm", size="160x120", codec="vp8", live=True, keep_up=True)
    skipped = watched["exports"][0].get("skipped")
    assert isinstance(skipped, int) and 0 < skipped < 101
    (end,) = [event for event in _feed(client) if event["kind"] == feed.END_EVENT]
    assert end["skipped"] == skipped and end["frames"] == 101
    preview = tmp_path / "preview.webm"
    preview.write_bytes(_content(watched))
    head = _content(watched)[: _content(watched).index(b"\x1f\x43\xb6\x75")]
    assert b"\x7b\xa9" in head and ("PartCAD preview: %d of 101 frames" % skipped).encode() in head
    # As long as the run: the frames passed over are the picture before them, held.
    assert video_encode.discover(str(preview))["duration"] == pytest.approx(101 / 25.0, abs=0.1)
    said = [r.getMessage() for r in caplog.records if "a preview" in r.getMessage()]
    assert said and ("%d of its 101 frames" % skipped) in said[0], said
    whole = _render(session, format="webm", size="160x120", codec="vp8")
    assert drawn == ["webm", "webm"] and _runs(runs) == 1 and "skipped" not in whole["exports"][0]
    assert b"PartCAD preview" not in _content(whole)
    # Drawn once: asked again, it is read back.
    _render(session, format="webm", size="160x120", codec="vp8")
    assert drawn == ["webm", "webm"]


def test_keep_up_is_a_flag_and_only_a_watch_keeps_up(fed, client, drawn):
    """'keep_up' without 'live' draws the run afterwards, whole: there is nothing landing to keep up with."""
    session, _runs_file = fed
    with pytest.raises(JsonRpcError) as refused:
        _render(session, format="webm", live=True, keep_up="sometimes")
    assert "keep_up" in refused.value.message
    block = session.partcad_ctx.get_part("//sim:block")
    block.config["qual"]["sim"]["falls"]["params"] = {"steps": 100}
    answer = _render(session, format="webm", size="160x120", keep_up=True)
    assert answer["failed"] == [] and "skipped" not in answer["exports"][0]


def test_a_feed_event_is_never_a_log_record(fed, client):
    """Thousands a run: every handler of the logger - an error tracker's among them - would see each."""

    class Records(logging.Handler):
        def __init__(self):
            super().__init__(logging.DEBUG)
            self.kinds = []

        def emit(self, record):
            self.kinds.append(getattr(record, "pc_event", None))

    records = Records()
    logging.getLogger("partcad").addHandler(records)
    try:
        session, _runs_file = fed
        _render(session, format="webm", size="160x120", live=True)
    finally:
        logging.getLogger("partcad").removeHandler(records)
    assert _feed(client), "the client was told of the feed"
    assert not [kind for kind in records.kinds if str(kind).startswith("feed_")]


def test_a_run_read_back_from_the_cache_tells_a_client_nothing_live(fed, client):
    session, runs = fed
    _render(session, format="png")
    del client[:]
    _render(session, format="webm", size="160x120", live=True)
    assert _runs(runs) == 1
    assert [event for event in _feed(client) if event["kind"] != "feed_video"] == []


def test_a_client_that_did_not_ask_is_told_nothing(fed, client):
    session, _runs_file = fed
    _render(session, format="webm", size="160x120")
    assert _feed(client) == []


def test_a_run_that_fails_halfway_leaves_the_video_of_what_ran(fed, caplog, tmp_path):
    """Specification 17: the video plays what ran, and the command fails."""
    session, runs = fed
    block = session.partcad_ctx.get_part("//sim:block")
    block.config["qual"]["sim"]["falls"]["params"] = {"fail_after": 12}
    with caplog.at_level(logging.ERROR):
        answer = _render(session, format="webm", size="160x120")
    assert len(answer["failed"]) == 1 and len(answer["exports"]) == 1
    found = video_encode.discover(str(_file(answer, tmp_path, "partial.webm")))
    assert found["width"] == 160 and abs(found["duration"] - 13 / 25.0) < 0.1
    said = [r.getMessage() for r in caplog.records if "the video plays what ran" in r.getMessage()]
    assert said and "(0.52 s)" in said[0], said


def test_no_frame_is_left_anywhere_but_in_the_cache(fed, tmp_path):
    """Specification 17: the output is the video, and the spools PartCAD wrote are gone."""
    session, _runs_file = fed
    _render(session, format="webm", size="160x120")
    spools = os.path.join(session.partcad_ctx.user_config.internal_state_dir, "cache", "feeds")
    assert os.listdir(spools) == []
    leftovers = [
        path
        for path in glob.glob(str(tmp_path / "**" / "frame-*.json"), recursive=True)
        if os.sep + "cache" + os.sep not in path
    ]
    assert leftovers == []


def test_a_glb_of_a_fed_run_animates_its_body_and_carries_no_credit(fed, tmp_path):
    """4.5: 'pc qual sim render -t glb' - node animations from the poses, geometry once, no credit, no legend."""
    import json

    sys.path.append(os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
    import gltf_document

    session, runs = fed
    answer = _render(session, format="glb")
    assert answer["failed"] == [] and answer["extension"] == "glb"
    document, _binary = gltf_document.split_glb(_file(answer, tmp_path, "run.glb").read_bytes())
    document = json.loads(document) if isinstance(document, (bytes, str)) else document
    (animation,) = document["animations"]
    assert {document["nodes"][c["target"]["node"]]["name"] for c in animation["channels"]} == {"subject"}
    assert document["accessors"][animation["samplers"][0]["input"]]["count"] == 26
    assert "credit" not in json.dumps(document).lower()
    assert _runs(runs) == 1


def _nodes(answer, tmp_path):
    """'({name: node}, document)' of the glTF an answer carries."""
    import json

    sys.path.append(os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
    import gltf_document

    assert answer["failed"] == [], answer
    document, _binary = gltf_document.split_glb(_file(answer, tmp_path, "still.glb").read_bytes())
    document = json.loads(document) if isinstance(document, (bytes, str)) else document
    return {node["name"]: node for node in document["nodes"]}, document


def test_a_glb_at_a_moment_is_the_scene_then_with_nothing_moving(fed, tmp_path):
    """The 3D sub-tab of Qualification > Multibody: each body a node named as the state names it, where it was."""
    session, runs = fed
    for at, z in (("before", 0.0), ("after", -10.0), (0.4, -4.0)):
        answer = _render(session, format="glb", at=at)
        assert answer["exports"][0]["stem"] == "block.falls.%s" % at
        nodes, document = _nodes(answer, tmp_path)
        assert nodes["subject"]["translation"] == pytest.approx([0.0, 0.0, z])
        assert "animations" not in document
    # Asked as an analysis's, it is the same one; and nothing was run again.
    asked = {"object": "block", "analyses": ["multibody"], "format": "glb", "at": "after"}
    assert (
        _nodes(handed_out.read(operations.cae_render(session, asked)), tmp_path)[0]["subject"]["translation"][2] == -10
    )
    assert _runs(runs) == 1


def test_a_glb_of_a_moment_and_of_a_stretch_at_once_is_refused(fed, caplog):
    session, _runs_file = fed
    answer = _render(session, format="glb", at="after", **{"from": 0.1})
    assert answer["failed"] and "'--at' is one moment of the run" in caplog.text


def test_the_scene_a_run_left_needs_no_feed(fed, tmp_path, monkeypatch, caplog):
    """An engine that hands over no poses still reports where every body ended: the scene is PartCAD's own."""
    session, runs = fed
    root = os.getcwd()
    with open(os.path.join(root, "partcad.yaml"), encoding="utf-8") as f:
        config = f.read()
    with open(os.path.join(root, "partcad.yaml"), "w", encoding="utf-8") as f:
        f.write(config.replace("    feed: poses\n", ""))
    simulator = (
        "import os\n"
        "def process(path, request):\n"
        "    open(os.environ['PC_TEST_RUNS'], 'a').write('run\\n')\n"
        "    touches = [{'kind': 'contact', 'from': 'world', 'at': [1.0, 2.0, -9.0 + s], 'force': [0, 0, 1]} for s in (0, .1)]\n"
        "    touches.append({'kind': 'gravity', 'from': 'subject', 'at': [0.0, 0.0, 50.0], 'force': [0, 0, -1]})\n"
        "    at = lambda z: {'time': 0.0, 'bodies': {'subject': {'pos': [0.0, 0.0, z], 'quat': [1.0, 0.0, 0.0, 0.0],\n"
        "                                                        'loads': touches}}}\n"
        "    unposed = {'time': 0.0, 'bodies': {'subject': {'mass': 1.0}}}\n"
        "    return {'success': True, 'before': unposed, 'after': at(-7.0)}\n"
    )
    with open(os.path.join(root, "feeding_sim.py"), "w", encoding="utf-8") as f:
        f.write(simulator)
    context = partcad.Context(root)
    context.cache_artifacts = session.partcad_ctx.cache_artifacts
    # The engine is run by this interpreter, as 'fed' has it: a sandbox of its own knows no PC_TEST_RUNS.
    sim_fixtures._equip(context, tmp_path, monkeypatch)
    session.partcad_ctx = context
    nodes, document = _nodes(_render(session, format="glb", at="after"), tmp_path)
    assert nodes["subject"]["translation"] == pytest.approx([0.0, 0.0, -7.0]) and "animations" not in document
    assert _runs(runs) == 1
    # And the floor it rests on, which such an engine adds and never says: where the body touched the world.
    (ground,) = [
        document["accessors"][primitive["attributes"]["POSITION"]]
        for primitive in document["meshes"][nodes["world"]["mesh"]]["primitives"]
    ]
    assert ground["min"][2] == ground["max"][2] == pytest.approx(-8.95)
    # The whole run in 3D is still made of a feed, and a state that places nothing is no scene.
    assert _render(session, format="glb")["failed"]
    assert "feed: poses" in caplog.text
    assert _render(session, format="glb", at="before")["failed"]
    assert "says where no body is" in caplog.text


def test_the_simulation_tab_is_shown_pictures_and_a_recording_partcad_drew(fed, monkeypatch):
    """A plugin that writes its poses draws nothing: what the tab opens on is drawn by PartCAD, as renders (4.3)."""
    import io

    import numpy as np

    session, runs = fed
    monkeypatch.setattr(session.partcad_ctx.user_config, "simulation_video_resolution", "480p", raising=False)
    answer = handed_out.read(operations.qual_simulate(session, {"object": "block", "inline": True}))
    (entry,) = answer["simulations"]
    assert entry["error"] is None if "error" in entry else True
    images = entry["images"]
    assert sorted(images) == ["after", "before"]
    pictures = [
        np.asarray(Image.open(io.BytesIO(images[moment]["content"])).convert("RGB")) for moment in ("before", "after")
    ]
    assert pictures[0].shape == pictures[1].shape and (pictures[0] != pictures[1]).any()
    assert _runs(runs) == 1
    try:
        video_encode.backend()
    except video_encode.GStreamerError:
        # No encoder here (the dev container, a runner without one): the
        # pictures are the tab's all the same, and the recording is left out.
        assert entry.get("recording") is None
        return
    assert entry["recording"]["extension"] == "webm"
    path = os.path.join(os.path.dirname(str(runs)), "tab.webm")
    with open(path, "wb") as f:
        f.write(entry["recording"]["content"])
    found = video_encode.discover(path)
    assert (found["width"], found["height"]) == (854, 480)


def test_a_tab_on_a_machine_that_encodes_no_video_is_shown_its_pictures_without_the_recording(fed, monkeypatch, caplog):
    """The recording failing to encode took the two pictures drawn before it down with it: the tab opened on nothing."""
    session, runs = fed
    # An encoder that is none of the two, in the process that encodes - the
    # sandbox's, which is told by its environment: the video fails there as it
    # does on a machine with neither, and the pictures need no encoder.
    monkeypatch.setenv(video_encode.ENCODER_VAR, "none-here")
    with caplog.at_level(logging.WARNING):
        answer = handed_out.read(operations.qual_simulate(session, {"object": "block", "inline": True}))
    (entry,) = answer["simulations"]
    assert sorted(entry["images"]) == ["after", "before"]
    assert entry.get("recording") is None
    said = [record.getMessage() for record in caplog.records if "without its recording" in record.getMessage()]
    assert len(said) == 1 and "'none-here'" in said[0], said
    assert _runs(runs) == 1


def test_the_verdict_after_a_watch_is_the_verdict_alone_drawn_of_nothing_and_run_once(fed, monkeypatch):
    """Review D4: after the tab watched a run its verdict is asked with 'pictures' false - and comes from the cache at
    once, drawing neither picture nor a second video of the run the tab has just watched."""
    from partcad import run_render

    session, runs = fed
    watched = _render(session, format="webm", size="160x120", live=True)
    assert watched["failed"] == [] and _runs(runs) == 1
    drawn = []
    monkeypatch.setattr(run_render, "pictures_async", lambda *a, **k: drawn.append(a) or {})
    answer = handed_out.read(operations.qual_simulate(session, {"object": "block", "inline": True, "pictures": False}))
    (entry,) = answer["simulations"]
    assert drawn == [] and _runs(runs) == 1
    assert "images" not in entry and "recording" not in entry
    assert entry["passed"] is not None or entry.get("validation") is None
    assert "viewport" in entry
    with pytest.raises(JsonRpcError) as refused:
        operations.qual_simulate(session, {"object": "block", "inline": True, "pictures": "some"})
    assert "pictures" in refused.value.message


# --------------------------------------------------------------------------- #
# A sandbox that is sent its files                                             #
# --------------------------------------------------------------------------- #


@pytest.fixture
def uploading(fed, tmp_path, monkeypatch):
    """The context's sandbox made one that is sent files, through the real container service.

    The plugin and the renderer both run in it, as they do in the 'docker'
    sandbox in upload mode: the spool is collected out of it while the run goes
    on, and the frames that land after the renderer started are sent into it.
    """
    import importlib.util
    import json

    from partcad import runtime_python_remote
    from partcad_utils import container_service

    session, _runs_file = fed
    ctx = session.partcad_ctx
    monkeypatch.setenv("PC_CONTAINER_ALLOWED_COMMANDS", json.dumps({"python": sys.executable}))
    monkeypatch.setenv("PC_CONTAINER_SANDBOX_ROOT", str(tmp_path / "pc-sandbox"))
    monkeypatch.setenv("PC_CONTAINER_STORE", str(tmp_path / "pc-store"))
    spec = importlib.util.spec_from_file_location("pc_container_json_rpc_fed", container_service.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    service = feed_fixtures._ContainerService(module, ("test_fed_renders", str(tmp_path)))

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


def _let_go_on_the_first_piece(events, gate):
    """A thread writing 'gate' once 'events' holds a piece of the video: what lets the held run go on."""
    import threading
    import time

    from partcad_utils import feed

    def watch():
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if any(event.get("kind") == feed.VIDEO_EVENT for event in list(events)):
                with open(gate, "w") as f:
                    f.write("go")
                return
            time.sleep(0.02)

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    return watcher


def test_in_a_sandbox_sent_its_files_the_video_grows_on_the_client_while_the_run_goes_on(
    fed, client, uploading, tmp_path, monkeypatch
):
    """4.3 in upload mode: frames sent in as they land ('deliver'), the video read out as it grows ('tail').

    The run is held after frame 8 until the client has a piece of the video, so
    that piece reached it while the run went on; and the video plays all 26
    frames, so every frame that landed after the renderer started reached it.
    """
    from partcad_utils import feed

    session, _runs_file = fed
    gate = str(tmp_path / "gate")
    monkeypatch.setenv("PC_TEST_GATE", gate)
    watcher = _let_go_on_the_first_piece(client, gate)
    answer = _render(session, format="webm", size="160x120", live=True)
    watcher.join(timeout=5)
    assert answer["failed"] == []
    with open(gate + ".seen") as f:
        assert f.read() == "true"
    events = _feed(client)
    kinds = [event["kind"] for event in events]
    assert kinds.index(feed.VIDEO_EVENT) < kinds.index(feed.END_EVENT)
    frames = [event for event in events if event["kind"] == feed.FRAME_EVENT]
    assert [event["index"] for event in frames] == list(range(26))
    pieces = [event for event in events if event["kind"] == feed.VIDEO_EVENT]
    assert pieces[0]["offset"] == 0
    assert kinds[-1] == feed.END_EVENT
    # What grew on the client is the video the answer carries, byte for byte:
    # read out of the sandbox while it ran, the rest here once it was back, and
    # what the encoder went back over sent again where it was (W2).
    out = tmp_path / "out"
    out.mkdir()
    growing = exported.Growing(str(out))
    for event in events:
        growing.event("log", event)
    growing.close()
    name = answer["exports"][0]["stem"] + ".webm"
    whole = answer["exports"][0]["files"][0]["content"]
    assert (out / name).read_bytes() == whole
    found = video_encode.discover(str(out / name))
    assert found["width"] == 160 and abs(found["duration"] - 26 / 25.0) < 0.1
    # Sent in and read out while the renderer ran - the end last of all.
    asked = [method for method, _params in uploading.asked]
    assert "deliver" in asked and "tail" in asked
    delivered = [name for method, params in uploading.asked if method == "deliver" for name in params["files"]]
    assert delivered[-1] == "end.json" and "frame-00000025.json" in delivered
    # Each command declared what is asked of it and nothing else (V12): the
    # run its spool for 'collect', the renderer the spool it reads for
    # 'deliver' and its video for 'tail' - each under an id of its own, which
    # every such call carried. Told apart by what each collects, not by which
    # was declared first: sent its files, the renderer is not waited for, and
    # starts beside the run in either order.
    declared = [live for live in uploading.declared if live and (live["collect"] or live["deliver"] or live["tail"])]
    assert len(declared) == 2, declared
    (run,) = [live for live in declared if live["collect"]]
    (render,) = [live for live in declared if not live["collect"]]
    assert len(run["collect"]) == 1 and run["deliver"] == [] and run["tail"] == []
    assert render["collect"] == [] and len(render["deliver"]) == 1 and len(render["tail"]) == 1
    assert render["tail"][0].endswith(".webm") and run["id"] != render["id"]
    for method, params in uploading.asked:
        if method not in ("collect", "deliver", "tail"):
            continue
        expected = run if method == "collect" else render
        assert params["live"] == expected["id"], method
        assert (params.get("directory") or params.get("file")) in expected[method], method
    # Nothing is left on either side.
    assert not uploading.module._LIVE
    assert os.listdir(os.path.join(session.partcad_ctx.user_config.internal_state_dir, "cache", "feeds")) == []


@pytest.mark.parametrize("sandbox", ["mounted", "sent its files"])
def test_a_run_watched_while_another_s_directory_is_being_read_is_whole_and_takes_nothing_from_it(
    fed, client, tmp_path, monkeypatch, request, sandbox
):
    """The run is given a directory beside the one somebody reads ('records.own'): its frames, its video and its
    pictures come out as from the usual one, held after frame 8 until a piece of its video has reached the client."""
    from partcad import records, simulation
    from partcad_utils import feed

    if sandbox != "mounted":
        request.getfixturevalue("uploading")
    session, runs = fed
    place = simulation.run_directory(session.partcad_ctx, "//sim:block", "falls")
    gate = str(tmp_path / "gate")
    monkeypatch.setenv("PC_TEST_GATE", gate)
    with records.own(place) as read:
        assert read == place
        records.empty(read)
        with open(os.path.join(read, "snapshot-after.png"), "w") as f:
            f.write("another run's")
        watcher = _let_go_on_the_first_piece(client, gate)
        answer = _render(session, format="webm", size="160x120", live=True)
        watcher.join(timeout=5)
        assert answer["failed"] == []
        with open(gate + ".seen") as f:
            assert f.read() == "true"
        frames = [event["index"] for event in _feed(client) if event["kind"] == feed.FRAME_EVENT]
        assert frames == list(range(26))
        found = video_encode.discover(str(_file(answer, tmp_path, "run.webm")))
        assert found["width"] == 160 and abs(found["duration"] - 26 / 25.0) < 0.1
        # And drawn again from the frames the cache holds, the run read back
        # into a directory of its own as well.
        sheet = _render(session, format="png")
        assert sheet["failed"] == [] and _runs(runs) == 1
        assert os.listdir(read) == ["snapshot-after.png"]
        with open(os.path.join(read, "snapshot-after.png")) as f:
            assert f.read() == "another run's"
    left = [name for name in os.listdir(os.path.dirname(place)) if not name.endswith(records.LOCK_SUFFIX)]
    assert left == [os.path.basename(place)]


def test_a_service_too_old_to_send_into_draws_the_video_once_the_run_is_over(fed, client, uploading, tmp_path):
    """A service before 'deliver' and 'tail' (6): the video is drawn afterwards, from the same frames, and whole."""
    from partcad_utils import feed

    session, _runs_file = fed
    uploading.protocol = lambda: 6
    answer = _render(session, format="webm", size="160x120", live=True)
    assert answer["failed"] == []
    kinds = [event["kind"] for event in _feed(client)]
    assert feed.VIDEO_EVENT not in kinds and kinds.count(feed.END_EVENT) == 1
    asked = [method for method, _params in uploading.asked]
    assert "deliver" not in asked and "tail" not in asked
    found = video_encode.discover(str(_file(answer, tmp_path, "after.webm")))
    assert found["width"] == 160 and abs(found["duration"] - 26 / 25.0) < 0.1


def test_a_picture_of_a_frame_is_the_size_the_command_line_says_else_the_type_s(fed, tmp_path, caplog):
    """W11: the object's 'render: png: width:' was read only under '--size', and then beat it."""
    session, _runs_file = fed
    block = session.partcad_ctx.get_part("//sim:block")
    block.config["render"]["png"]["width"] = 300
    told = _render(session, format="png", at=0.2, size="640x480")
    assert told["failed"] == []
    assert Image.open(_file(told, tmp_path, "told.png")).size[0] == 640
    own = _render(session, format="png", at=0.2)
    assert own["failed"] == []
    assert Image.open(_file(own, tmp_path, "own.png")).size[0] == 300


def test_a_style_a_picture_of_a_frame_does_not_read_is_said(fed, caplog):
    """From the command line the daemon says it ('reads no --style'); from a 'render:' section the picture says it."""
    session, _runs_file = fed
    with caplog.at_level(logging.WARNING):
        answer = _render(session, format="png", at=0.2, style="lines")
    assert answer["failed"] == []
    said = [r.getMessage() for r in caplog.records if "style" in r.getMessage()]
    assert said and "reads no --style; it is not used" in said[0]


def test_a_style_a_render_section_gives_a_picture_of_a_frame_is_said_by_the_picture():
    import render_run

    request = {"style": "lines", "size": "64x48"}
    assert render_run._frame_size(request) == (64, 48)
    render_run._frame_size(request)
    assert request["_warnings"] == [
        "'style: lines' is not read by a picture of a run drawn from its poses, which is drawn shaded"
    ]
    assert render_run._frame_size({"style": "shaded", "width": 300}) == (300, render_run.FRAME_SIZE[1])


def test_a_render_stopped_halfway_stops_the_run_closes_the_video_of_what_ran_and_says_so_last(
    fed, client, tmp_path, monkeypatch
):
    """W3 and W2, with the client stopping halfway: its request cancelled once a piece of the video reached it.

    The run is stopped at once - its plugin killed where it waits - and told
    over; the renderer is given the time to draw what landed and close the
    file; and the end comes last, when what grew on the client is that file,
    byte for byte, and plays for as long as what ran.
    """
    import threading
    import time

    import psutil

    from partcad import records
    from partcad_utils import feed, interruption

    session, _runs_file = fed
    monkeypatch.setattr(session.partcad_ctx, "get_python_runtime", lambda *a, **k: feed_fixtures._KillingHostRuntime())
    # The plugin waits a minute after frame 8 for a gate nobody opens.
    monkeypatch.setenv("PC_TEST_GATE", str(tmp_path / "never"))
    pidfile = tmp_path / "plugin.pid"
    monkeypatch.setenv("PC_TEST_PIDFILE", str(pidfile))
    closed = {}
    remove = records.remove_staging

    def keeping(directory):
        # The file the renderer closed, as it was when the request let go of it
        # - drawn in a directory of its own inside the staging one.
        for where, _dirs, names in os.walk(str(directory)):
            for name in names:
                if name.endswith(".webm"):
                    with open(os.path.join(where, name), "rb") as f:
                        closed["bytes"] = f.read()
        return remove(directory)

    monkeypatch.setattr(records, "remove_staging", keeping)
    scope = interruption.Scope()

    def stop_on_the_first_piece():
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if any(event.get("kind") == feed.VIDEO_EVENT for event in list(client)):
                scope.interrupt("the client stopped")
                return
            time.sleep(0.02)

    watcher = threading.Thread(target=stop_on_the_first_piece, daemon=True)
    watcher.start()
    started = time.monotonic()
    with interruption.serving(scope):
        with pytest.raises(interruption.Interrupted):
            _render(session, format="webm", size="160x120", live=True)
    watcher.join(timeout=5)
    assert time.monotonic() - started < 50
    pid = int(pidfile.read_text())
    assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE

    events = _feed(client)
    kinds = [event["kind"] for event in events]
    assert kinds.count(feed.END_EVENT) == 1 and kinds[-1] == feed.END_EVENT
    end = events[-1]
    assert end["error"] and end["frames"] == 9
    out = tmp_path / "out"
    out.mkdir()
    growing = exported.Growing(str(out))
    for event in events:
        growing.event("log", event)
    growing.close()
    grown = (out / end["name"]).read_bytes()
    assert len(grown) == end["video_size"] and grown == closed["bytes"]
    # The video of what ran: the nine frames that landed, at 25 a second.
    found = video_encode.discover(str(out / end["name"]))
    assert found["width"] == 160 and abs(found["duration"] - 9 / 25.0) < 0.1


# A client as 'pc qual sim render' is one: asks for a run's video live, grows it with 'Growing', and waits after a
# first Ctrl-C for what 'Growing.closing' says. Run as a process of its own, so that Ctrl-C is a real SIGINT.
# What 'pc' exits with once Ctrl-C has stopped it: click's "Aborted." and 1.
ABORTED = 1

# 'pc qual sim render' itself - the command, its 'closing' and all - with only its
# connection aimed at the socket the test serves (review H8 of the G re-check: a
# client of the test's own passed 'closing' itself, so a 'pc' that did not wait on
# the first Ctrl-C passed it).
_CTRL_C_CLIENT = r"""
import os, socket, sys

path, out, marker, source = sys.argv[1:5]
import partcad_client

if os.path.dirname(os.path.dirname(os.path.abspath(partcad_client.__file__))) != source:
    sys.exit(3)
from partcad_cli.click import exported
from partcad_client import client as _client
from partcad_client.client import DaemonClient
from partcad_utils import feed


def connect(*args, **kwargs):
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    connection.connect(path)
    return DaemonClient(connection.makefile("rb"), connection.makefile("wb"), timeout=0)


_client.connect = connect
grow = exported.Growing.event


def event(self, method, params):
    grow(self, method, params)
    if isinstance(params, dict) and params.get("kind") == feed.VIDEO_EVENT and not os.path.exists(marker):
        with open(marker, "w") as f:
            f.write("grown")


exported.Growing.event = event
from partcad_cli.click.command import cli

sys.argv = ["pc", "--no-ansi", "qual", "sim", "render", "-t", "webm", "--size", "160x120", "-O", out, "block"]
cli()
"""


@pytest.fixture
def served(fed, monkeypatch):
    """The fed session served on a socket, as the daemon serves it: '(socket path, session)'.

    Its log forwarded to whichever client is being served, as the daemon's is
    ('Session._log_hook'), and the plugin's run killed where it waits when it is
    stopped, as every real sandbox's is; the run waits after frame 8 for a gate
    nobody opens. Besides 'qual.sim.render', 'noop': a request that waits its turn
    behind whatever is being served, as every request does ('transport.dispatch').
    """
    import socket
    import tempfile
    import threading
    import time

    from partcad_service_json_rpc.transport.socket_server import SocketServer
    from partcad_utils import logging as pc_logging
    from partcad_utils import logging_remote_server

    session, _runs_file = fed
    monkeypatch.setattr(session.partcad_ctx, "get_python_runtime", lambda *a, **k: feed_fixtures._KillingHostRuntime())
    gate = tempfile.mkdtemp(prefix="pc-g2-", dir="/tmp" if os.name != "nt" else None)
    monkeypatch.setenv("PC_TEST_GATE", os.path.join(gate, "never"))
    monkeypatch.setattr(pc_logging.ops, "feed_event", logging_remote_server._feed_event)
    handler = logging_remote_server._ForwardHandler(session._log_hook)
    monkeypatch.setattr(logging_remote_server, "_forward_handler", handler)
    logger = logging.getLogger("partcad")
    logger.addHandler(handler)
    path = os.path.join(gate, "socket")

    def context_create(served_session, params):
        # The context 'pc' asks for is the fed one.
        served_session.contexts["fed"] = served_session.partcad_ctx
        return {"context": "fed"}

    server = SocketServer(
        session,
        {"qual.sim.render": operations.qual_sim_render, "noop": lambda s, p: "done", "context.create": context_create},
    )
    threading.Thread(target=server.serve_unix, args=(path,), daemon=True).start()
    deadline = time.monotonic() + 30
    while True:
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.connect(path)
            break
        except (ConnectionRefusedError, FileNotFoundError):
            assert time.monotonic() < deadline
            time.sleep(0.02)
        finally:
            probe.close()
    try:
        yield path, session
    finally:
        server.stop()
        logger.removeHandler(handler)
        shutil.rmtree(gate, ignore_errors=True)


def _ctrl_c_client(path, tmp_path):
    """The client above, started: '(process, output directory, marker, its standard error's file)'."""
    import subprocess

    import partcad_client

    source = os.path.dirname(os.path.dirname(os.path.abspath(partcad_client.__file__)))
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join([source] + [p for p in [environment.get("PYTHONPATH")] if p])
    environment["PC_TELEMETRY_TYPE"] = "none"
    out = tmp_path / "out"
    out.mkdir()
    marker = tmp_path / "grown"
    err = tmp_path / "client.err"
    with open(err, "wb") as stderr:
        child = subprocess.Popen(
            [sys.executable, "-c", _CTRL_C_CLIENT, path, str(out), str(marker), source],
            stdout=subprocess.DEVNULL,
            stderr=stderr,
            env=environment,
        )
    return child, out, marker, err


def _wait_for(predicate, seconds, what):
    import time

    deadline = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < deadline, what
        time.sleep(0.05)


def _answered_next(path):
    """How long the daemon takes to answer the next request, of another client: seconds."""
    import socket
    import time

    from partcad_utils.framing import read_message, write_message

    started = time.monotonic()
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    # Longer than any bound below, shorter than the five minutes a closing nobody stopped goes on for.
    connection.settimeout(90)
    connection.connect(path)
    stream = connection.makefile("rwb")
    try:
        write_message(stream, {"jsonrpc": "2.0", "id": 1, "method": "noop"})
        while True:
            message = read_message(stream)
            assert message is not None, "the daemon closed the connection"
            if message.get("id") == 1:
                assert message.get("result") == "done", message
                return time.monotonic() - started
    finally:
        stream.close()
        connection.close()


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals, AF_UNIX")
def test_ctrl_c_on_a_render_waits_for_the_video_of_what_ran_and_leaves_one_that_plays_it(served, tmp_path, monkeypatch):
    """Review G2 of the D re-check, specification 17: Ctrl-C of 'pc qual sim render' leaves a WebM that plays what ran.

    'pc' printed 'Aborted.' and left 0.1 s after a real SIGINT, with a file of
    16 frames, no Duration and no Cues, while the daemon went on closing it for
    nobody. Now the first Ctrl-C says the video is being closed and waits for it,
    writing what arrives: the file is then the one the renderer closed, byte for
    byte - it says how long it is, has its index, and plays the nine frames that
    ran - and the daemon is free for the next request as soon as the client has gone.
    """
    handed_out.needs_an_encoder()
    import signal

    from partcad import records

    path, _session = served
    closed = {}
    remove = records.remove_staging

    def keeping(directory):
        # The file the renderer closed, as it was when the request let go of it
        # - drawn in a directory of its own inside the staging one.
        for where, _dirs, names in os.walk(str(directory)):
            for name in names:
                if name.endswith(".webm"):
                    with open(os.path.join(where, name), "rb") as f:
                        closed["bytes"] = f.read()
        return remove(directory)

    monkeypatch.setattr(records, "remove_staging", keeping)
    child, out, marker, err = _ctrl_c_client(path, tmp_path)
    try:
        _wait_for(marker.exists, 120, "no piece of the video reached the client")
        child.send_signal(signal.SIGINT)
        assert child.wait(150) == ABORTED, err.read_text()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    said = err.read_text()
    assert exported.Growing.CLOSING in said and said.rstrip().endswith("Aborted.")
    assert _answered_next(path) < 30
    (video,) = list(out.glob("*.webm"))
    grown = video.read_bytes()
    assert grown == closed["bytes"]
    # It says how long it is, and has its index.
    head = grown[: grown.index(b"\x1f\x43\xb6\x75")]
    assert b"\x44\x89" in head and b"\x1c\x53\xbb\x6b" in grown
    found = video_encode.discover(str(video))
    assert found["width"] == 160 and abs(found["duration"] - 9 / 25.0) < 0.1
    # And plays what ran: the nine frames that landed before the run was stopped.
    assert len(list(video_encode.decode_frames(str(video), 160, 120, 25))) == 9


def _slow_to_close(monkeypatch):
    """The renderer takes five minutes more to close the video once it has drawn it: what is closing is stopped or is not."""
    import asyncio

    from partcad import record_render

    original = record_render.render_async

    async def slow(*args, **kwargs):
        result = await original(*args, **kwargs)
        await asyncio.sleep(300)
        return result

    monkeypatch.setattr(record_render, "render_async", slow)


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals, AF_UNIX")
def test_a_second_ctrl_c_leaves_at_once_and_the_daemon_stops_closing_the_video(served, tmp_path, monkeypatch):
    """Review G2: a second Ctrl-C leaves the file as it is, at once, and tells the daemon to stop closing it.

    The next request was answered 31.1 s after 'pc' had gone: the daemon closed a
    video for nobody, and every other client waited behind it.
    """
    handed_out.needs_an_encoder()
    import signal
    import time

    path, _session = served
    _slow_to_close(monkeypatch)
    child, _out, marker, err = _ctrl_c_client(path, tmp_path)
    try:
        _wait_for(marker.exists, 120, "no piece of the video reached the client")
        child.send_signal(signal.SIGINT)
        _wait_for(lambda: exported.Growing.CLOSING in err.read_text(), 60, "the client did not say it waits")
        time.sleep(2)
        assert child.poll() is None, "the client left on the first Ctrl-C"
        left = time.monotonic()
        child.send_signal(signal.SIGINT)
        assert child.wait(30) == ABORTED, err.read_text()
        assert time.monotonic() - left < 10
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    # Well within the five minutes the closing would have gone on for.
    assert _answered_next(path) < 60


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals, AF_UNIX")
def test_a_client_killed_while_it_waits_for_the_video_has_the_closing_stopped(served, tmp_path, monkeypatch):
    """Review G2: a client that has gone - killed while it waited - is noticed, and the closing stops for nobody."""
    handed_out.needs_an_encoder()
    import signal

    path, _session = served
    _slow_to_close(monkeypatch)
    child, _out, marker, err = _ctrl_c_client(path, tmp_path)
    try:
        _wait_for(marker.exists, 120, "no piece of the video reached the client")
        child.send_signal(signal.SIGINT)
        _wait_for(lambda: exported.Growing.CLOSING in err.read_text(), 60, "the client did not say it waits")
        child.kill()
        child.wait(30)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    assert _answered_next(path) < 60


def test_a_watch_its_client_stopped_watching_stops_at_once_and_closes_nothing(fed, client, tmp_path, monkeypatch):
    """Review D2: a watch the Digital Thread cancels ('close_on_cancel': false) is stopped at once - run and
    renderer - and nobody is kept waiting while the video of what ran is closed: the tab that stopped watching is
    waiting for none of it. The renderer is given no time to close (Ctrl-C of 'pc' keeps its time: the test above)."""
    import threading
    import time

    import psutil

    from partcad_utils import feed, interruption

    session, _runs_file = fed
    monkeypatch.setattr(session.partcad_ctx, "get_python_runtime", lambda *a, **k: feed_fixtures._KillingHostRuntime())
    monkeypatch.setenv("PC_TEST_GATE", str(tmp_path / "never"))
    pidfile = tmp_path / "plugin.pid"
    monkeypatch.setenv("PC_TEST_PIDFILE", str(pidfile))
    graces = []
    original = interruption.interruptible

    def interruptible(coroutine, grace=None):
        graces.append(grace)
        return original(coroutine, grace=grace)

    monkeypatch.setattr(interruption, "interruptible", interruptible)
    scope = interruption.Scope()

    def stop_on_the_first_piece():
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if any(event.get("kind") == feed.VIDEO_EVENT for event in list(client)):
                scope.interrupt("the client stopped watching")
                return
            time.sleep(0.02)

    watcher = threading.Thread(target=stop_on_the_first_piece, daemon=True)
    watcher.start()
    with interruption.serving(scope):
        with pytest.raises(interruption.Interrupted):
            _render(session, format="webm", size="160x120", live=True, close_on_cancel=False)
    watcher.join(timeout=5)
    pid = int(pidfile.read_text())
    assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    # Every sandbox of the request - the plugin's and the renderer's - was stopped where it waited, none given time.
    assert graces and feed.CLOSE_SECONDS not in graces and not any(graces)


def test_close_on_cancel_is_a_flag(fed):
    session, _runs_file = fed
    with pytest.raises(JsonRpcError) as refused:
        _render(session, format="webm", live=True, close_on_cancel="sometimes")
    assert "close_on_cancel" in refused.value.message


# --- The trajectory, written by PartCAD from the poses (7.2) -------------------------


def _export(session, **params):
    return handed_out.read(operations.qual_sim_export(session, {"object": "block", **params}))


def test_the_trajectory_is_every_frame_s_poses_as_a_csv_written_from_the_feed(fed, tmp_path):
    import trajectory

    session, runs = fed
    answer = _export(session, format="csv")
    assert answer["failed"] == []
    rows = trajectory.read(_file(answer, tmp_path, "run.csv").read_text(encoding="utf-8"))
    # 26 frames of the one body, falling 0.4 mm each.
    assert len(rows) == 26
    assert list(rows[0]) == list(trajectory.COLUMNS)
    assert [row["body"] for row in rows] == ["subject"] * 26
    assert [float(row["z_mm"]) for row in rows] == pytest.approx([-0.4 * k for k in range(26)])
    assert [int(row["frame"]) for row in rows] == list(range(26))
    assert float(rows[1]["time_s"]) > 0 and float(rows[0]["qw"]) == 1.0
    # A picture of the same run afterwards is drawn from the frames the cache holds: run once.
    _render(session, format="png", at=0.2)
    assert _runs(runs) == 1


def test_the_trajectory_of_a_run_read_back_from_the_cache_runs_nothing_again(fed, tmp_path):
    session, runs = fed
    first = _file(_export(session, format="csv"), tmp_path, "first.csv").read_bytes()
    second = _file(_export(session, format="csv"), tmp_path, "second.csv").read_bytes()
    assert first == second
    assert _runs(runs) == 1


def test_a_type_no_plugin_keeps_and_partcad_does_not_write_is_refused_before_anything_runs(fed):
    session, runs = fed
    with pytest.raises(operations.JsonRpcError, match="keeps"):
        _export(session, format="xyz")
    assert _runs(runs) == 0


def test_a_cut_run_read_back_from_the_cache_says_its_frames_end_where_it_was_cut(fed, monkeypatch, caplog, tmp_path):
    """A trajectory of a cached cut run was ten frames of twenty-six, with no word (review of stage 6, L2)."""
    session, runs = fed
    monkeypatch.setattr(session.partcad_ctx.user_config, "simulation_max_frames", 10)
    with caplog.at_level(logging.WARNING):
        _export(session, format="csv")
    # As it ran: said by the run, once.
    assert [r.getMessage() for r in caplog.records if "frames a run keeps" in r.getMessage()]
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        answer = _export(session, format="csv")
    assert _runs(runs) == 1 and answer["failed"] == []
    said = [r.getMessage() for r in caplog.records if "its run was cut at" in r.getMessage()]
    assert len(said) == 1
    assert said[0].endswith(
        ": its run was cut at t = 0.36 s by the 10 frames a run keeps ('simulation.maxFrames', "
        "PC_SIMULATION_MAX_FRAMES): what is handed out of it ends there"
    )


@pytest.mark.parametrize("name", ["=1+1", "@SUM(A1)"])
def test_the_trajectory_holds_only_the_bodies_partcad_named(fed, tmp_path, monkeypatch, caplog, name):
    """A body a plugin names besides PartCAD's - a formula, to a spreadsheet - is refused, named (review of stage 6, L3)."""
    import trajectory

    session, _runs = fed
    monkeypatch.setenv("PC_TEST_EXTRA_BODY", name)
    with caplog.at_level(logging.WARNING):
        answer = _export(session, format="csv")
    assert answer["failed"] == []
    rows = trajectory.read(_file(answer, tmp_path, "run.csv").read_text(encoding="utf-8"))
    assert {row["body"] for row in rows} == {"subject"} and len(rows) == 26
    said = [r.getMessage() for r in caplog.records if "no body PartCAD named" in r.getMessage()]
    assert len(said) == 1 and "frame 0 names '%s'" % name in said[0]


def test_a_section_of_a_run_drawn_from_its_poses_is_refused_rather_than_dropped(fed):
    """Found while holding the MCP tools to a real daemon (review Q1 of stage 8 part A): '--section' of a fed run was
    read nowhere, and the picture of the whole run came back as if it had been cut."""
    session, _runs = fed
    with pytest.raises(JsonRpcError) as refused:
        operations.qual_sim_render(session, {"object": "block", "format": "png", "section": {"z": [0, 5]}})
    assert "a run drawn from its poses is drawn whole" in str(refused.value)
    with pytest.raises(JsonRpcError) as refused:
        operations.qual_sim_render(session, {"object": "block", "format": "png", "section": "q"})
    assert "section" in str(refused.value).lower()


def test_a_type_that_takes_mesh_frames_is_refused_of_a_run_that_hands_over_poses(fed, tmp_path, monkeypatch, caplog):
    """Stage 9: 'frames: mesh' is a type's word on what it takes, and a poses run has no mesh to hand it."""
    session, runs = fed
    root = tmp_path / "workspace"
    (root / "frames_type.py").write_text("def process(path, request):\n    return {'success': True}\n")
    text = (
        (root / "partcad.yaml")
        .read_text(encoding="utf-8")
        .replace(
            "simulation:\n",
            "simulation:\n  render:\n    meshseq:\n      path: frames_type.py\n      extension: json\n      frames: mesh\n",
            1,
        )
    )
    (root / "partcad.yaml").write_text(text, encoding="utf-8")
    before = session.partcad_ctx
    session.partcad_ctx = partcad.Context(str(root))
    sim_fixtures._equip(session.partcad_ctx, tmp_path, monkeypatch)  # pylint: disable=protected-access
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", before.user_config.internal_state_dir)
    with caplog.at_level(logging.ERROR):
        answer = _render(session, format="//sim:meshseq")
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    said = "\n".join(r.getMessage() for r in caplog.records)
    assert "'meshseq' takes the frames of a mesh ('frames: mesh'), and this run's plugin hands over its poses" in said


def test_a_refused_frame_is_left_out_and_the_run_is_drawn_whole_from_the_frames_it_kept(fed, client, tmp_path, caplog):
    """Review W1 of stage 9: a run with one frame PartCAD refused - here at a time no drawing holds - is drawn from
    the frames it kept, the picture before the refused one held in its place, and its plugin runs once; a picture of
    the refused frame is what cannot be drawn, in one sentence; and what was said of the feed is in every answer."""
    session, runs = fed
    block = session.partcad_ctx.get_part("//sim:block")
    block.config["qual"]["sim"]["falls"]["params"] = {"spoil": 5}
    # Watched as the run goes: whole, as long as the run, and nothing passed over.
    watched = _render(session, format="webm", size="160x120", codec="vp8", live=True)
    assert watched["failed"] == [] and _runs(runs) == 1 and "skipped" not in watched["exports"][0]
    warnings = watched.get("warnings") or []
    assert any("frame 5 is not one" in line and "1e+30" in line for line in warnings), warnings
    said = [line for line in warnings if "was refused" in line]
    assert said and "1 frame it handed over was refused, as said above (frame 5)" in said[0], warnings
    assert "drawn from the 25 frames it kept, the picture before it held in its place" in said[0], said
    assert len(_frames(_content(watched), tmp_path, "watched.webm")) == 26
    # Drawn afterwards, read back from the cache: no second run, the same length, and said again with the answer.
    whole = _render(session, format="webm", size="120x90", codec="vp8")
    glb = _render(session, format="glb")
    assert whole["failed"] == [] and glb["failed"] == [] and _runs(runs) == 1
    assert any("frame 5" in line for line in whole.get("warnings") or []), whole.get("warnings")
    found = video_encode.discover(str(_file(whole, tmp_path, "whole.webm")))
    assert abs(found["duration"] - 26 / 25.0) < 0.05, found
    data = _file(glb, tmp_path, "run.glb").read_bytes()
    (length,) = struct.unpack("<I", data[12:16])
    document = json.loads(data[20 : 20 + length])
    times = document["accessors"][document["animations"][0]["samplers"][0]["input"]]
    # Every frame kept, each at its own time: 26 frames, one refused.
    assert times["count"] == 25 and abs(times["max"][0] - 1.0) < 1e-6, times
    # A picture of the refused frame: refused, in one sentence, and the plugin not run again.
    with caplog.at_level(logging.ERROR):
        still = _render(session, format="png", at=0.2, credit=False)
    assert still["failed"] and _runs(runs) == 1
    assert "frame 5 of the run, at 0.2 s, was refused when the run handed it over" in caplog.text, caplog.text
    assert "running it again" not in caplog.text and "does not hold them" not in caplog.text
    # Any other frame's picture is drawn.
    assert _render(session, format="png", at=0.24, credit=False)["failed"] == []
