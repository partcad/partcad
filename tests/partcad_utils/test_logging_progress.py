#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How far an action has got: `Action.progress`, and `progress` for the action open in this context.

The ANSI footer shows it as ``[42%]`` on the action's line (see
`tests/partcad_service_json_rpc/test_ansi_rendering.py`); a plain log says it as
a ``PROGRESS`` line each time it passes another tenth of the way, which is
what is pinned here, with the default ``ops`` every backend starts from.
"""

import logging
import threading
from unittest import mock

import pytest

from partcad_utils import logging as pc_logging


@pytest.fixture
def said(caplog):
    """The PROGRESS lines logged, in order."""
    logger = logging.getLogger("partcad")
    logger.addHandler(caplog.handler)
    level = logger.level
    logger.setLevel(logging.INFO)
    try:
        yield lambda: [r.getMessage() for r in caplog.records if r.getMessage().startswith("PROGRESS:")]
    finally:
        logger.setLevel(level)
        logger.removeHandler(caplog.handler)


def test_progress_is_said_every_tenth_of_the_way(said):
    with pc_logging.Action("Download", "img") as action:
        for fraction in (0.0, 0.04, 0.1, 0.19, 0.55, 0.99, 1.0):
            action.progress(fraction)
    assert said() == [
        "PROGRESS: Download: img: 0%",
        "PROGRESS: Download: img: 10%",
        "PROGRESS: Download: img: 55%",
        "PROGRESS: Download: img: 99%",
        "PROGRESS: Download: img: 100%",
    ]


def test_an_item_is_named_as_a_done_line_names_it(said):
    with pc_logging.Action("Download", "img", "layers") as action:
        action.progress(0.5)
    assert said() == ["PROGRESS: Download: img: layers: 50%"]


def test_progress_goes_to_the_action_open_in_this_context(said):
    """For code that does the work but did not open the action, and has no `Action` to call."""
    with pc_logging.Action("Install", "sandbox"):
        with pc_logging.Action("Download", "img"):
            pc_logging.progress(0.3)
        pc_logging.progress(0.7)
    pc_logging.progress(0.9)  # nothing open: nothing said
    assert said() == ["PROGRESS: Download: img: 30%", "PROGRESS: Install: sandbox: 70%"]


def test_another_thread_has_actions_of_its_own(said):
    def elsewhere():
        pc_logging.progress(0.5)

    with pc_logging.Action("Download", "img"):
        thread = threading.Thread(target=elsewhere)
        thread.start()
        thread.join()
    assert said() == []


def test_out_of_range_is_held_in_range(said):
    with pc_logging.Action("Download", "img") as action:
        action.progress(-1)
        action.progress(7)
    assert said() == ["PROGRESS: Download: img: 0%", "PROGRESS: Download: img: 100%"]


def test_a_backend_is_told_every_report():
    """Every tenth is the plain log's choice; a footer redrawing in place wants each one."""
    with mock.patch.object(pc_logging.ops, "action_progress") as told:
        with pc_logging.Action("Download", "img") as action:
            action.progress(0.01)
            action.progress(0.02)
    assert [call.args for call in told.call_args_list] == [
        ("Download", "img", None, 0.01),
        ("Download", "img", None, 0.02),
    ]


def test_entering_gives_the_action_and_the_process():
    with pc_logging.Process("Open", "cube.step") as process, pc_logging.Action("Download", "img") as action:
        assert isinstance(process, pc_logging.Process)
        assert isinstance(action, pc_logging.Action)


def test_when_a_process_ends_under_the_footer_its_footer_is_already_gone():
    """What the command writes once its process is over goes straight to the terminal.

    Written before the renderer had drawn the end, it landed under the footer,
    and the erase took its last line instead: `pc ide open` lost "Saved your
    changes to ..." that way.
    """
    import io

    from partcad_utils import logging_ansi_terminal

    terminal = io.StringIO()
    logger = logging.getLogger("partcad")
    level = logger.level
    logger.setLevel(logging.INFO)
    logging_ansi_terminal.init(stream=terminal)
    try:
        with pc_logging.Process("Open", "cube.step", "freecad"):
            with pc_logging.Action("Download", "img") as action:
                action.progress(0.5)
                pc_logging.info("working")
        drawn = terminal.getvalue()
        assert logging_ansi_terminal.log_queue.unfinished_tasks == 0
        # The DONE line came before the end, and the end erased the footer last.
        assert "DONE: Open: cube.step: freecad:" in drawn
        # The last thing written: up a line and erase it, for each footer line.
        assert drawn.endswith("\u001b[1A\u001b[2K")
    finally:
        logging_ansi_terminal.fini()
        logger.setLevel(level)


def test_waiting_for_a_renderer_that_has_stopped_drawing_gives_up():
    """A renderer whose thread died must not hang the command at the end of its process."""
    import queue

    from partcad_utils import logging_ansi_terminal

    stuck = queue.Queue()
    stuck.put("never drawn")
    with (
        mock.patch.object(logging_ansi_terminal, "log_queue", stuck),
        mock.patch.object(logging_ansi_terminal, "listener", object()),
    ):
        logging_ansi_terminal.drain(seconds=0.1)


def test_a_late_report_does_not_mute_the_next_action_of_the_same_name(said):
    with pc_logging.Action("Download", "img"):
        pass
    pc_logging.default_action_progress(pc_logging.ops, "Download", "img", None, 1.0)  # late
    with pc_logging.Action("Download", "img") as action:
        action.progress(0.2)
    assert said() == ["PROGRESS: Download: img: 100%", "PROGRESS: Download: img: 20%"]


def test_a_count_reaches_the_backend_and_a_client_with_its_fraction(said):
    """So many of so many - frames of a video - which "Save to ..." says in words (the review of H6).

    Carried beside the fraction only where it is a count: a logging plugin from
    before it is still called with four arguments. The plain line is the same.
    """
    from partcad_utils import logging_remote_server

    with mock.patch.object(pc_logging.ops, "action_progress") as told:
        with pc_logging.Action("Video", "//p", "arm"):
            pc_logging.progress(0.25, done=30, of=120)
            pc_logging.progress(0.5)
            # Not a count: carried as a fraction alone.
            pc_logging.progress(0.5, done=3, of=0)
            pc_logging.progress(0.5, done=5, of=4)
            pc_logging.progress(0.5, done=True, of=2)
            pc_logging.progress(0.5, done=1.5, of=2)
    assert [(call.args, call.kwargs) for call in told.call_args_list] == [
        (("Video", "//p", "arm", 0.25), {"done": 30, "of": 120}),
        (("Video", "//p", "arm", 0.5), {}),
        (("Video", "//p", "arm", 0.5), {}),
        (("Video", "//p", "arm", 0.5), {}),
        (("Video", "//p", "arm", 0.5), {}),
        (("Video", "//p", "arm", 0.5), {}),
    ]

    # The plain log says the fraction, as it always has.
    with pc_logging.Action("Video", "//p", "arm"):
        pc_logging.progress(0.25, done=30, of=120)
    assert said() == ["PROGRESS: Video: //p: arm: 25%"]

    # And the event a daemon forwards carries the count, a client from before it passing it over.
    events = []
    logger = logging.getLogger("partcad")
    handler = logging_remote_server._ForwardHandler(events.append)  # pylint: disable=protected-access
    logger.addHandler(handler)
    try:
        logging_remote_server._action_progress("Video", "//p", "arm", 0.25, done=30, of=120)
        logging_remote_server._action_progress("Video", "//p", "arm", 0.5)
    finally:
        logger.removeHandler(handler)
    assert events == [
        {
            "kind": "action_progress",
            "op": "Video",
            "package": "//p",
            "item": "arm",
            "progress": 0.25,
            "done": 30,
            "of": 120,
        },
        {"kind": "action_progress", "op": "Video", "package": "//p", "item": "arm", "progress": 0.5},
    ]
