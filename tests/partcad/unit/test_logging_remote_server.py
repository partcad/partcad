#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Unit tests for the server-side remote logging backend (partcad_utils).

The daemon uses this backend instead of the ANSI terminal renderer: rather than
drawing to a terminal, it forwards *structured* events (plain log records and
process/action start/end) to a hook, which the service ships to the client over
the JSON-RPC notification channel. It also tees real log records into a rotating
file, but never the pc_event control records.
"""

import io
import logging
import os
import re
import time

import pytest

import partcad_utils.logging as pc_logging
import partcad_utils.logging_remote_server as remote_server

_saved_level = logging.NOTSET


def setup_function():
    # The level is the shared ``partcad`` logger's, so put it back afterwards:
    # a test that lowers it would otherwise silence DEBUG for every test after.
    global _saved_level
    _saved_level = logging.getLogger("partcad").level
    logging.getLogger("partcad").setLevel(logging.DEBUG)


def teardown_function():
    remote_server.fini()
    logging.getLogger("partcad").setLevel(_saved_level)


def _collector():
    events = []
    return events, events.append


def test_log_record_forwarded_as_structured_event():
    events, hook = _collector()
    remote_server.init(hook)

    pc_logging.info("hello world")

    logs = [e for e in events if e["kind"] == "log"]
    assert any(e["message"] == "hello world" and e["levelname"] == "INFO" for e in logs)


def test_process_and_action_events_forwarded_in_order():
    events, hook = _collector()
    remote_server.init(hook)

    pc_logging.ops.process_start("build", "//pkg", "item")
    pc_logging.ops.action_start("render", "//pkg", "part")
    pc_logging.ops.action_end("render", "//pkg", "part")
    pc_logging.ops.process_end("build", "//pkg", "item")

    kinds = [e["kind"] for e in events if e["kind"] != "log"]
    assert kinds == ["process_start", "action_start", "action_end", "process_end"]

    start = next(e for e in events if e["kind"] == "process_start")
    assert start["op"] == "build"
    assert start["package"] == "//pkg"
    assert start["item"] == "item"


def test_fini_stops_forwarding():
    events, hook = _collector()
    remote_server.init(hook)
    remote_server.fini()

    pc_logging.info("after fini")

    assert events == []


def test_rotating_file_receives_logs_but_not_pc_events(tmp_path):
    events, hook = _collector()
    log_file = tmp_path / "partcad.log"
    remote_server.init(hook, log_file=str(log_file), file_level=logging.DEBUG)

    pc_logging.info("written to file")
    pc_logging.ops.process_start("build", "//pkg")

    remote_server.fini()

    content = log_file.read_text()
    assert "written to file" in content
    # The pc_event control records are not real log lines; they must not pollute
    # the persistent file.
    assert "process_start" not in content


def test_the_rotating_file_is_utf_8_whatever_the_locale(tmp_path, monkeypatch):
    """Opened in the locale's encoding, which is a code page on Windows, a record with a character it lacks was lost.

    What the file would be opened in without an encoding of its own is made a
    code page here, as Windows makes it, so that this fails without the fix on
    every platform.
    """
    monkeypatch.setattr(io, "text_encoding", lambda encoding, stacklevel=2: encoding or "cp1252")
    events, hook = _collector()
    log_file = tmp_path / "partcad.log"
    remote_server.init(hook, log_file=str(log_file), file_level=logging.DEBUG)

    pc_logging.info("Bracket Иван→✓")

    remote_server.fini()
    assert "Bracket Иван→✓" in log_file.read_text(encoding="utf-8")


def test_a_record_is_forwarded_with_the_time_it_was_made():
    """The client stamps that time on a plain line, not the time it printed it."""
    events, hook = _collector()
    remote_server.init(hook)

    before = time.time()
    pc_logging.info("when was this")
    after = time.time()

    (event,) = [e for e in events if e["kind"] == "log" and e["message"] == "when was this"]
    assert before <= event["created"] <= after


def test_an_action_and_a_process_end_in_the_same_done_line():
    """Every action and every process that finishes says so, with its duration,
    in one format -- a log is timed the same way at every level. A process says
    it at INFO; an action, of which a run has thousands, only at DEBUG."""
    events, hook = _collector()
    remote_server.init(hook)

    with pc_logging.Process("Test", "//pub"):
        with pc_logging.Action("Test", "//pub/robots"):
            pass
        with pc_logging.Action("Test", "//pub/robots", "arm", "shell"):
            pass

    done = [e for e in events if e["kind"] == "log" and e["message"].startswith("DONE: ")]
    assert [(e["levelname"], re.sub(r"\d+\.\d\ds$", "<t>s", e["message"])) for e in done] == [
        ("DEBUG", "DONE: Test: //pub/robots: <t>s"),
        ("DEBUG", "DONE: Test: //pub/robots: arm : shell: <t>s"),
        ("INFO", "DONE: Test: //pub: <t>s"),
    ]


def test_an_action_ending_says_nothing_at_info():
    """Without --verbose, a run's log has its processes' DONE lines and not one
    per action."""
    events, hook = _collector()
    remote_server.init(hook)
    logging.getLogger("partcad").setLevel(logging.INFO)

    with pc_logging.Process("Test", "//pub"):
        with pc_logging.Action("Test", "//pub/robots"):
            pass

    done = [e["message"] for e in events if e["kind"] == "log" and e["message"].startswith("DONE: ")]
    assert [re.sub(r"\d+\.\d\ds$", "<t>s", m) for m in done] == ["DONE: Test: //pub: <t>s"]


def test_a_timeout_window_is_forwarded_with_its_seconds():
    """What tells a waiting client to wait longer, and for whom."""
    events, hook = _collector()
    remote_server.init(hook)

    with pc_logging.Timeout(1800.0, "//pub/robots", "arm"):
        pass

    markers = [e for e in events if e["kind"] in ("timeout_start", "timeout_end")]
    assert markers == [
        {"kind": "timeout_start", "seconds": 1800.0, "package": "//pub/robots", "item": "arm"},
        {"kind": "timeout_end", "seconds": 1800.0, "package": "//pub/robots", "item": "arm"},
    ]


def test_a_window_nothing_declared_is_forwarded_with_its_reason():
    """A sandbox install's window, which the client names if it gives up all the same."""
    events, hook = _collector()
    remote_server.init(hook)

    with pc_logging.Timeout(1800.0, "3.11", "build123d", reason="installing build123d"):
        pass

    markers = [e for e in events if e["kind"] in ("timeout_start", "timeout_end")]
    assert [(e["kind"], e["seconds"], e["reason"]) for e in markers] == [
        ("timeout_start", 1800.0, "installing build123d"),
        ("timeout_end", 1800.0, "installing build123d"),
    ]


def test_an_object_that_declares_no_timeout_opens_no_window():
    """So that whatever works on an object can wrap it without asking first."""
    events, hook = _collector()
    remote_server.init(hook)

    with pc_logging.Timeout(None, "//pub/robots", "arm"):
        pass

    assert events == []


def test_a_timeout_window_stays_out_of_the_rotating_file(tmp_path):
    events, hook = _collector()
    log_file = tmp_path / "partcad.log"
    remote_server.init(hook, log_file=str(log_file), file_level=logging.DEBUG)

    with pc_logging.Timeout(1800.0, "//pub/robots", "arm"):
        pass

    remote_server.fini()
    assert "timeout_start" not in log_file.read_text()


def test_in_process_a_timeout_window_is_nothing():
    """Nobody is waiting on a daemon, so there is nobody to tell."""
    events, hook = _collector()
    remote_server.init(hook)
    remote_server.fini()

    with pc_logging.Timeout(1800.0, "//pub/robots", "arm"):
        pass

    assert events == []


# ---- the daemon's own log file, reached through its directory's descriptor ----


# What reaches a file through a directory's descriptor -- the socket daemon's
# `partcad.log` -- has no `dir_fd` to reach it with on Windows.
needs_dir_fd = pytest.mark.skipif(os.open not in os.supports_dir_fd, reason="no dir_fd on this platform")


def _anchored(tmp_path):
    import os

    from partcad_utils.workspace import AnchoredFile

    fd = os.open(str(tmp_path), os.O_RDONLY)
    return fd, AnchoredFile(fd, "partcad.log", str(tmp_path / "partcad.log"))


@needs_dir_fd
def test_an_anchored_log_file_is_written_through_its_directory(tmp_path):
    import os

    events, hook = _collector()
    fd, anchored = _anchored(tmp_path)
    try:
        remote_server.init(hook, log_file=anchored, file_level=logging.DEBUG)
        assert isinstance(remote_server._file_handler, remote_server.AnchoredRotatingFileHandler)
        # Where it is said to be is the path, for whatever reports it.
        assert remote_server._file_handler.baseFilename == str(tmp_path / "partcad.log")
        # The directory renamed away after it was opened: the file goes on
        # being written in the directory that was opened, not at the path.
        os.rename(str(tmp_path), str(tmp_path) + "-moved")
        tmp_path.mkdir()
        pc_logging.info("written through the descriptor")
        remote_server.fini()
    finally:
        os.close(fd)
    assert not (tmp_path / "partcad.log").exists()
    assert (
        "written through the descriptor" in (tmp_path.parent / (tmp_path.name + "-moved") / "partcad.log").read_text()
    )


@needs_dir_fd
def test_an_anchored_log_file_is_utf_8_whatever_the_locale(tmp_path, monkeypatch):
    """The daemon's own log, as `test_the_rotating_file_is_utf_8_whatever_the_locale` holds the path's."""
    import os

    monkeypatch.setattr(io, "text_encoding", lambda encoding, stacklevel=2: encoding or "cp1252")
    events, hook = _collector()
    fd, anchored = _anchored(tmp_path)
    try:
        remote_server.init(hook, log_file=anchored, file_level=logging.DEBUG)
        pc_logging.info("Bracket Иван→✓")
        remote_server.fini()
    finally:
        os.close(fd)
    assert "Bracket Иван→✓" in (tmp_path / "partcad.log").read_text(encoding="utf-8")


@needs_dir_fd
def test_an_anchored_log_file_rotates_in_its_directory(tmp_path):
    import os

    fd, anchored = _anchored(tmp_path)
    handler = remote_server.AnchoredRotatingFileHandler(anchored, maxBytes=64, backupCount=2)
    handler.setFormatter(logging.Formatter("%(message)s"))
    try:
        for index in range(12):
            handler.emit(
                logging.LogRecord("partcad", logging.INFO, __file__, 1, "line %02d %s" % (index, "x" * 20), None, None)
            )
    finally:
        handler.close()
        os.close(fd)
    names = sorted(path.name for path in tmp_path.iterdir())
    assert names == ["partcad.log", "partcad.log.1", "partcad.log.2"]
    assert "line 11" in (tmp_path / "partcad.log").read_text()


@needs_dir_fd
def test_an_anchored_log_file_does_not_follow_a_link(tmp_path):
    import os

    victim = tmp_path / "victim"
    victim.write_text("precious")
    directory = tmp_path / "logs"
    directory.mkdir()
    os.symlink(str(victim), str(directory / "partcad.log"))
    fd, anchored = _anchored(directory)
    handler = remote_server.AnchoredRotatingFileHandler(anchored)
    try:
        with pytest.raises(OSError):
            handler._open()
    finally:
        handler.close()
        os.close(fd)
    assert victim.read_text() == "precious"
