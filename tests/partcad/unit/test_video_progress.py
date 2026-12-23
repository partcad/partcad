#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A video of a result says what it draws, how long it may take and how far it has got (review N4).

A video of a million-point result takes minutes, which is longer than a client
waits for a daemon that says nothing. Its renderer writes how far it has got
beside the file it writes ('render_result._Progress'); the daemon reads that as
it waits ('record_render._drawn_watched'), and its first answer opens the line
saying what is drawn and a window sized by the work, so that the client waits
for it; every answer after moves the action's progress. What is pinned here is
the daemon's half, through the log hook the daemon forwards to its client.
"""

import asyncio
import json
import logging
import os

import pytest

from partcad import record_render
from partcad_utils import logging_remote_server, timeouts


@pytest.fixture
def announced():
    """Everything the daemon's log hook would send a client, in order."""
    events = []
    logging_remote_server.init(events.append)
    try:
        yield events
    finally:
        logging_remote_server.fini()


def _says(path, done, of=5, triangles=70, work=400_000_000):
    with open(path + ".partial", "w", encoding="utf-8") as f:
        json.dump({"done": done, "of": of, "triangles": triangles, "work": work}, f)
    os.replace(path + ".partial", path)


class _Renderer:
    """A shape whose renderer writes how far it has got, as 'render_result' does, a little at a time."""

    project_name = "//pub/beam"
    name = "beam"

    def __init__(self, said=(0, 2, 5), pause=0.8):
        self.said, self.pause = said, pause

    async def _run_implementation_async(self, ctx, impl, script, request, path):
        for done in self.said:
            _says(request["progress"], done)
            await asyncio.sleep(self.pause)
        return {"success": True, "exception": None}


def test_a_video_says_what_it_draws_opens_a_window_for_its_work_and_says_how_far_it_has_got(
    tmp_path, announced, caplog
):
    full = {"progress": str(tmp_path / ".x.webm.progress")}
    with caplog.at_level(logging.INFO, logger="partcad"):
        answer = asyncio.run(
            record_render._drawn_watched(_Renderer(), None, None, None, full, str(tmp_path / "x.webm"))
        )
    assert answer == {"success": True, "exception": None}
    said = [e["message"] for e in announced if e["kind"] == "log"]
    assert said.count("//pub/beam:beam: drawing a video of 5 frames of 70 triangles") == 1, said
    windows = [
        (e["kind"], e[timeouts.SECONDS], e.get(timeouts.REASON)) for e in announced if e["kind"] in timeouts.KINDS
    ]
    # Twice the work at what a frame of a million points is drawn at: 2 * 400 million / 2 million a second.
    assert windows == [
        (timeouts.START, 400.0, "drawing a video of 5 frames"),
        (timeouts.END, 400.0, "drawing a video of 5 frames"),
    ], windows
    # Inside the action it moves, and to its end.
    progress = [e[logging_remote_server.PROGRESS] for e in announced if e["kind"] == "action_progress"]
    assert progress and progress[-1] == 1.0 and 0.4 in progress, progress
    # And of what count: so many of the frames drawn, which "Save to ..." says
    # in words (the review of H6).
    counted = [(e.get("done"), e.get("of")) for e in announced if e["kind"] == "action_progress"]
    assert (2, 5) in counted and counted[-1] == (5, 5), counted
    starts = [(e["op"], e["item"]) for e in announced if e["kind"] == "action_start"]
    assert ("Video", "beam") in starts, starts
    # What it wrote is gone once it is over.
    assert not os.path.exists(full["progress"])


def test_a_short_video_still_waits_a_minute_and_a_renderer_that_says_nothing_opens_no_window(tmp_path, announced):
    full = {"progress": str(tmp_path / ".x.webm.progress")}
    asyncio.run(
        record_render._drawn_watched(_Renderer(said=(0,), pause=0.8), None, None, None, full, str(tmp_path / "x.webm"))
    )
    windows = [(e["kind"], e[timeouts.SECONDS]) for e in announced if e["kind"] == timeouts.START]
    assert windows == [(timeouts.START, max(60.0, 2.0 * 400_000_000 / record_render.WORK_PER_SECOND))]
    del announced[:]

    class Silent(_Renderer):
        async def _run_implementation_async(self, ctx, impl, script, request, path):
            # A sandbox sharing no files with this machine: nothing is written here.
            await asyncio.sleep(0.8)
            return {"success": True, "exception": None}

    answer = asyncio.run(record_render._drawn_watched(Silent(), None, None, None, full, str(tmp_path / "y.webm")))
    assert answer["success"]
    assert [e for e in announced if e["kind"] in timeouts.KINDS] == []


def test_the_window_closes_and_the_file_goes_when_the_renderer_fails(tmp_path, announced):
    full = {"progress": str(tmp_path / ".x.webm.progress")}

    class Failing(_Renderer):
        async def _run_implementation_async(self, ctx, impl, script, request, path):
            _says(request["progress"], 1)
            await asyncio.sleep(0.8)
            raise RuntimeError("the renderer died")

    with pytest.raises(RuntimeError, match="the renderer died"):
        asyncio.run(record_render._drawn_watched(Failing(), None, None, None, full, str(tmp_path / "x.webm")))
    assert [e["kind"] for e in announced if e["kind"] in timeouts.KINDS] == [timeouts.START, timeouts.END]
    assert not os.path.exists(full["progress"])


def test_a_video_drawn_as_its_run_goes_says_so_once_and_how_many_of_the_frames_landed_it_has_drawn(
    tmp_path, announced, caplog
):
    """Review H5 of the G re-check: a second watch drew a whole video for 46 s with no word. A video of a run says how
    far it has got as a video of a result does; drawn as the run goes, its end is not known, so it says it draws the
    run as it goes - once - and its progress is the frames drawn of the frames the run has handed over so far."""

    class Live(_Renderer):
        async def _run_implementation_async(self, ctx, impl, script, request, path):
            for done, landed in ((0, 4), (2, 8), (8, 8)):
                with open(request["progress"] + ".partial", "w", encoding="utf-8") as f:
                    json.dump(
                        {"done": done, "of": None, "triangles": None, "work": 0, "live": True, "landed": landed}, f
                    )
                os.replace(request["progress"] + ".partial", request["progress"])
                await asyncio.sleep(0.8)
            return {"success": True, "exception": None}

    full = {"progress": str(tmp_path / ".x.webm.progress")}
    with caplog.at_level(logging.INFO, logger="partcad"):
        asyncio.run(record_render._drawn_watched(Live(), None, None, None, full, str(tmp_path / "x.webm")))
    said = [e["message"] for e in announced if e["kind"] == "log"]
    assert said.count("//pub/beam:beam: drawing the video of the run as it goes") == 1, said
    progress = [e[logging_remote_server.PROGRESS] for e in announced if e["kind"] == "action_progress"]
    assert progress[0] == 0.0 and 0.25 in progress and progress[-1] == 1.0, progress
    # No window of its own: the run's is the one it is inside.
    assert [e for e in announced if e["kind"] in timeouts.KINDS] == []


def test_a_simulation_s_video_is_said_of_the_simulation_and_its_action_and_window_are_of_the_object_simulated(
    tmp_path, announced, caplog
):
    """Review W4 of stage 9: '-t webm' of a mesh run logged '//builtin/scene:subject;subject=//:cube,...: drawing a
    video of 40 frames of its triangles' - said of the scene the run is drawn in, which nobody asked for. What the
    drawing says is said of the simulation ('who'), and its action and its window are of the object simulated
    ('subject'), as everything else said of the run is."""

    class Scene(_Renderer):
        project_name = "//builtin/scene"
        name = "subject;subject=//pub/beam:beam,viewpoint=default"

    full = {"progress": str(tmp_path / ".x.webm.progress")}
    with caplog.at_level(logging.INFO, logger="partcad"):
        _drawn_as_a_simulation(Scene(), full, tmp_path)
    said = [e["message"] for e in announced if e["kind"] == "log"]
    assert said.count("//pub/beam:beam: the simulation 'falls': drawing a video of 5 frames of 70 triangles") == 1, said
    assert not any("//builtin/scene" in each for each in said), said
    windows = [timeouts.subject(e) for e in announced if e["kind"] in timeouts.KINDS]
    assert windows == ["//pub/beam:beam", "//pub/beam:beam"], windows
    starts = [(e["op"], e["item"]) for e in announced if e["kind"] == "action_start"]
    assert ("Video", "beam") in starts and not any("scene" in str(item) for _op, item in starts), starts


def _drawn_as_a_simulation(shape, full, tmp_path):
    asyncio.run(
        record_render._drawn_watched(
            shape,
            None,
            None,
            None,
            full,
            str(tmp_path / "x.webm"),
            who="//pub/beam:beam: the simulation 'falls'",
            subject=("//pub/beam", "beam"),
        )
    )
