#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A log renderer whose writes fail stops writing, says so once unless the reader has gone, and never dies.

The renderers here are the real ones, installed the way the CLI installs them
(`logging_remote_client.init`), writing to a stream that fails every write. The
ANSI one used to die on the first failure -- its queue listener's thread, with a
traceback -- and the plain one printed a "Logging error" traceback per record.
`tests/partcad_cli/unit/test_output_lost.py` runs the real `pc` into a closed
pipe and a full disk.
"""

import errno
import io
import logging
import threading
import types

import pytest

import partcad_utils.logging_remote_client as remote_client
from partcad_utils import output_lost
from partcad_utils.logging import ops


class _Failing(io.StringIO):
    """A stream every write to which fails with ``error``, counting the attempts."""

    def __init__(self, error: BaseException):
        super().__init__()
        self.error = error
        self.writes = 0

    def write(self, text):
        self.writes += 1
        raise self.error


@pytest.fixture(autouse=True)
def _clean():
    output_lost.reset()
    yield
    remote_client.fini()
    output_lost.reset()


@pytest.fixture
def thread_failures(monkeypatch):
    """What any thread died of while the test ran: nothing, is the point."""
    failures = []
    monkeypatch.setattr(threading, "excepthook", lambda args: failures.append(args.exc_value))
    return failures


@pytest.mark.parametrize(
    "error, platform, broken",
    [
        (BrokenPipeError(errno.EPIPE, "Broken pipe"), "linux", True),
        (OSError(errno.EPIPE, "Broken pipe"), "linux", True),
        (OSError(errno.EINVAL, "Invalid argument"), "win32", True),
        (OSError(errno.EINVAL, "Invalid argument"), "linux", False),
        (OSError(errno.ENOSPC, "No space left on device"), "linux", False),
        (ValueError("I/O operation on closed file"), "linux", False),
    ],
)
def test_what_a_closed_pipe_is(error, platform, broken, monkeypatch):
    """Windows reports a write into a pipe whose reader has gone as EINVAL as often as EPIPE."""
    monkeypatch.setattr(output_lost, "sys", types.SimpleNamespace(platform=platform))
    assert output_lost.is_broken_pipe(error) is broken


def _log_a_process(lines: int = 5) -> None:
    """A process with actions and log lines in it, as a command's log is: the footer's thread runs throughout."""
    logger = logging.getLogger("partcad")
    ops.process_start("Render", "//pkg")
    ops.action_start("Render", "//pkg", "bracket")
    for i in range(lines):
        logger.info("line %d", i)
    ops.action_end("Render", "//pkg", "bracket")
    ops.process_end("Render", "//pkg")


@pytest.mark.parametrize("want_ansi", [True, False], ids=["ansi", "plain"])
def test_a_reader_that_has_gone_ends_the_output_quietly(want_ansi, capsys, thread_failures):
    stream = _Failing(BrokenPipeError(errno.EPIPE, "Broken pipe"))
    remote_client.init(want_ansi=want_ansi, stream=stream)
    _log_a_process()
    remote_client.fini()

    assert output_lost.lost() is stream.error
    assert stream.writes == 1  # Nothing was tried after the first failure.
    assert thread_failures == []
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("want_ansi", [True, False], ids=["ansi", "plain"])
def test_any_other_failure_is_said_once(want_ansi, capsys, thread_failures):
    stream = _Failing(OSError(errno.ENOSPC, "No space left on device"))
    remote_client.init(want_ansi=want_ansi, stream=stream)
    _log_a_process()
    remote_client.fini()

    assert output_lost.lost() is stream.error
    assert stream.writes == 1
    assert thread_failures == []
    said = capsys.readouterr().err
    assert said.count("could not write its output") == 1, said
    assert "No space left on device" in said
    assert "Traceback" not in said


def test_a_record_that_cannot_be_formatted_is_its_own_failure_and_not_the_streams(capsys):
    """The record is at fault, not the stream, so the next record is written: what StreamHandler always did."""
    stream = io.StringIO()
    remote_client.init(want_ansi=False, stream=stream)
    # Straight to the handler: pytest's own log capture fails a test over a
    # record like this one before the handler under test is asked about it.
    handler = remote_client._plain_handler
    logger = logging.getLogger("partcad")
    handler.emit(logger.makeRecord("partcad", logging.INFO, __file__, 0, "%d parts", ("not a number",), None))
    handler.emit(logger.makeRecord("partcad", logging.INFO, __file__, 0, "the next one", (), None))

    assert output_lost.lost() is None
    assert "the next one" in stream.getvalue()
    assert "Logging error" in capsys.readouterr().err


def test_only_a_standard_stream_is_pointed_at_the_null_device(monkeypatch):
    """Any other descriptor is somebody else's; the renderer has stopped writing to it anyway."""

    class Elsewhere(_Failing):
        def fileno(self):
            return 7

    # The module's own reference, not 'os.dup2' itself: pytest's capture moves descriptors with that.
    fake_os = types.SimpleNamespace(
        open=lambda *args: pytest.fail("opened %r" % (args,)),
        dup2=lambda *args: pytest.fail("pointed %r elsewhere" % (args,)),
    )
    monkeypatch.setattr(output_lost, "os", fake_os)
    output_lost.report(Elsewhere(BrokenPipeError()), BrokenPipeError(errno.EPIPE, "Broken pipe"))
    assert isinstance(output_lost.lost(), BrokenPipeError)


def test_the_first_failure_is_the_one_kept_and_reset_forgets_it(capsys):
    first, second = OSError(errno.ENOSPC, "full"), OSError(errno.EIO, "gone")
    output_lost.report(io.StringIO(), first)
    output_lost.report(io.StringIO(), second)
    assert output_lost.lost() is first
    assert capsys.readouterr().err.count("could not write its output") == 1
    output_lost.reset()
    assert output_lost.lost() is None


def test_a_standard_error_that_fails_too_is_pointed_at_the_null_device(monkeypatch):
    """Left as it is, what its write buffered fails again at the interpreter's exit, which then exits 120, not 1."""
    pointed = []
    fake_os = types.SimpleNamespace(
        O_WRONLY=0,
        devnull="nul",
        open=lambda *args: 99,
        close=lambda descriptor: None,
        dup2=lambda *a: pointed.append(a),
    )
    monkeypatch.setattr(output_lost, "os", fake_os)

    class FailingStderr(_Failing):
        def fileno(self):
            return 2

    monkeypatch.setattr("sys.stderr", FailingStderr(OSError(errno.ENOSPC, "No space left on device")))
    output_lost.report(io.StringIO(), OSError(errno.ENOSPC, "No space left on device"))
    assert pointed == [(99, 2)]
