#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Client-side rendering of structured log events forwarded by a daemon.

The counterpart to :mod:`partcad_utils.logging_remote_server`. A thin client
(the CLI, or any other consumer) receives the structured ``log`` events the
server forwards and replays them locally:

* under ANSI, into :mod:`partcad_utils.logging_ansi_terminal`, so the colours and
  the process/action progress footer are rendered on the client;
* otherwise, as plain ``<UTC time> LEVEL:name:message`` lines on the given
  stream.

Log records are replayed the same way in both modes — through the ``partcad``
logger, so whichever handler ``init`` installed does the rendering. Process and
action markers are replayed through ``ops`` under ANSI, where they drive the
progress footer.

Plain mode has no footer and drops the markers: the daemon logs a ``DONE`` line,
with its duration, for every process that finishes, and for every action too
when it runs verbose. It is what a CI log and an agent read, so every line
carries the UTC time the daemon logged it. Progress is the exception: the
daemon writes no line for it, so the client says it as a ``PROGRESS`` line
every tenth of the way, as an action in this process would
(`partcad_utils.logging.default_action_progress`).
"""

import logging
import sys
import time

from . import ansi
from . import logging as _pc_logging
from . import logging_ansi_terminal, output_lost
from .logging import ops
from .logging_remote_server import PC_EVENTS, PROGRESS

_want_ansi: bool = False
_plain_handler: logging.Handler = None
# The level the ``partcad`` logger had before ``init`` opened it up, which
# ``fini`` puts back; None while ``init`` has changed nothing. Without it the
# logger stayed at DEBUG -- or at whatever verbosity the command then chose --
# for everything the same process did afterwards: every test after the first
# CLI command in a pytest worker logged at DEBUG, and one whose assertion was
# "nothing went wrong while this loaded" read those lines as something.
_level_before = None


def plain_formatter() -> logging.Formatter:
    """``2026-10-02T14:31:01.816Z INFO:partcad:message`` -- UTC, to the millisecond.

    UTC because the reader is as likely to be a CI log as a terminal, and a log
    compared against another machine's (the daemon's ``partcad.log``, a runner's
    own timestamps) has to agree on what time it is.
    """
    formatter = _PlainFormatter(
        "%(asctime)s.%(msecs)03dZ %(levelname)s:%(name)s:%(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    formatter.converter = time.gmtime
    return formatter


class _PlainFormatter(logging.Formatter):
    """A plain line, without the escape codes a message may carry in from elsewhere.

    A line is plain because the reader asked for plain text (``pc --no-ansi``),
    and a message is whatever its writer put in it: a daemon's forwarded record,
    a subprocess's output quoted in an error, a traceback rendered by a library
    that colours its own. Taking them out here is what makes the promise hold
    for messages nobody here wrote.
    """

    def format(self, record: logging.LogRecord) -> str:
        return ansi.strip(super().format(record))


class _PlainHandler(logging.StreamHandler):
    """A ``StreamHandler`` whose failed write ends its output instead of failing every record after it.

    ``StreamHandler`` hands any failure to ``handleError``, which prints a
    "Logging error" traceback for that record -- and then does it all again for
    the next one, into the same stream. A record that cannot be *formatted* is
    still that: the record's fault, and the next one may be fine. A write that
    fails is the stream's, and is dealt with once (see ``output_lost``).
    """

    def __init__(self, stream=None):
        super().__init__(stream)
        self.lost = None

    def emit(self, record: logging.LogRecord) -> None:
        if self.lost is not None:
            return
        try:
            message = self.format(record)
        except Exception:  # noqa: BLE001 -- as StreamHandler does
            self.handleError(record)
            return
        try:
            self.stream.write(message + self.terminator)
            self.flush()
        except RecursionError:
            raise
        except Exception as e:  # noqa: BLE001 -- whatever stopped the output, the command goes on
            self.lost = e
            output_lost.report(self.stream, e)


def init(want_ansi: bool = True, stream=None) -> None:
    """Prepare local rendering of forwarded events.

    ``want_ansi`` selects the ANSI terminal renderer (default, to stdout) versus
    plain lines (to stderr, matching ``pc --no-ansi``). ``stream`` overrides the
    destination (used by tests).
    """
    global _want_ansi, _plain_handler, _level_before

    _want_ansi = want_ansi
    logger = logging.getLogger("partcad")
    if _level_before is None:
        _level_before = logger.level
    # The server already applied its own verbosity filter before forwarding, so
    # render everything that arrives.
    logger.setLevel(logging.DEBUG)

    if want_ansi:
        # logging_ansi_terminal.init() guards against a second setup itself.
        logging_ansi_terminal.init(stream=stream or sys.stdout)
    elif _plain_handler is None:
        _plain_handler = _PlainHandler(stream or sys.stderr)
        _plain_handler.setFormatter(plain_formatter())
        logger.addHandler(_plain_handler)


def handle(event: dict) -> None:
    """Render one structured event forwarded by the server."""
    kind = event.get("kind")
    if kind == "log":
        levelno = event.get("levelno", logging.INFO)
        # Mirror the in-process error tracking: an error forwarded from the daemon
        # must make the CLI exit non-zero (command.py checks logging.had_errors).
        if levelno >= logging.ERROR:
            _pc_logging.had_errors = True
            if _pc_logging.first_error is None:
                _pc_logging.first_error = event.get("message", "")
        _replay(levelno, event.get("message", ""), event.get("created"))
    elif kind in PC_EVENTS:
        if not _want_ansi:
            if kind == "action_progress":
                _pc_logging.default_action_progress(
                    ops, event.get("op"), event.get("package"), event.get("item"), event.get(PROGRESS)
                )
            elif kind in ("action_start", "action_end"):
                # At the start too: a report that arrived just after the last
                # action of this name ended would otherwise mute this one.
                _pc_logging.forget_progress(event.get("op"), event.get("package"), event.get("item"))
            return
        if kind == "action_progress":
            ops.action_progress(event.get("op"), event.get("package"), event.get("item"), event.get(PROGRESS))
        else:
            getattr(ops, kind)(event.get("op"), event.get("package"), event.get("item"))


def _replay(levelno: int, message: str, created) -> None:
    """Log a forwarded record locally, dated when the daemon made it.

    The time on a plain line is the time of the event, not of its rendering: a
    line can reach the client a moment late, and a log that is read for where
    the time went has to say when things happened in the daemon.
    """
    logger = logging.getLogger("partcad")
    if not logger.isEnabledFor(levelno):
        return
    # The message is passed as an argument so any '%' in it is never treated as
    # a format specifier.
    record = logger.makeRecord(logger.name, levelno, "(daemon)", 0, "%s", (message,), None)
    if created is not None:
        # Rounded to the millisecond the line shows, rather than truncated: a
        # float a hair under .816 would otherwise print as .815.
        millis = round(created * 1000)
        record.created = millis / 1000
        record.msecs = float(millis % 1000)
    logger.handle(record)


def plain_from_here(stream=None) -> None:
    """Replace an ANSI renderer with plain lines on standard error, for the rest of the command.

    For a command whose standard output is a document -- ``pc ide open --json``
    -- run without ``--no-ansi``: the ANSI renderer draws on standard output, and
    what a daemon forwards for the command's own requests would be drawn into
    the middle of the document. ``pc mcp`` is decided before the renderer is
    chosen (see ``partcad_cli.click.command``); a subcommand's own option is
    known only once the subcommand runs, which is after. The level the command
    chose (``--verbose``, ``--quiet``) is kept. Nothing when it is plain already.
    """
    if not _want_ansi:
        return
    logger = logging.getLogger("partcad")
    level = logger.level
    fini()
    init(want_ansi=False, stream=stream)
    logger.setLevel(level)


def fini() -> None:
    """Flush and detach whatever renderer ``init`` installed, and give the logger its level back."""
    global _plain_handler, _level_before

    if _want_ansi:
        logging_ansi_terminal.fini()
    if _plain_handler is not None:
        logging.getLogger("partcad").removeHandler(_plain_handler)
        _plain_handler = None
    if _level_before is not None:
        logging.getLogger("partcad").setLevel(_level_before)
        _level_before = None
