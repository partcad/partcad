#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Server-side logging backend that forwards events to a remote client.

This is the daemon's counterpart to :mod:`partcad_utils.logging_ansi_terminal`.
Instead of rendering to a terminal, it forwards **structured** events — plain
log records and process/action start/end — to a hook registered by the service
layer. The hook ships them over the JSON-RPC notification channel to whichever
client is currently being served, and :mod:`partcad_utils.logging_remote_client`
renders them on the far side.

It also optionally tees every real log record into a rotating log file (the
daemon's persistent per-workspace log), independent of what any client asked
for. The pc_event control records (process/action markers) are filtered out of
that file — they are transport events, not log lines.
"""

import logging
import os
from logging.handlers import RotatingFileHandler
from typing import TYPE_CHECKING, Optional, Union

from . import feed, timeouts
from .logging import ops, release_held_warnings

if TYPE_CHECKING:
    from .workspace import AnchoredFile

# The process/action markers PartCAD emits as log records carrying a `pc_event`
# extra (identical to what the ANSI terminal backend consumes). 'action_progress'
# also carries how far the action has got, as 'progress' (0 to 1); a client from
# before it ignores a kind it does not know.
PC_EVENTS = ("process_start", "process_end", "action_start", "action_end", "action_progress")

# What an 'action_progress' marker carries besides the action it is about: the
# fraction, and - where it is a fraction of a count, frames of a video - the
# count, so many ('done') of so many ('of'), which a client may say in words.
PROGRESS = "progress"
DONE = "done"
OF = "of"

# The ops this backend takes over, and gives back in 'fini'. The timeout window
# markers travel the same way as the others but are not in 'PC_EVENTS': they
# are not progress, nothing renders them, and what reads them is the client
# connection itself (see 'partcad_utils.timeouts').
_OPS = PC_EVENTS + timeouts.KINDS + ("feed_event",)

# Rotating file defaults: enough to keep a useful history without unbounded growth.
FILE_MAX_BYTES = 10 * 1024 * 1024
FILE_BACKUP_COUNT = 5


def _emit_event(kind: str, op: str, package: str, item: Optional[str] = None) -> None:
    """Emit a pc_event record so it flows through the forwarding handler.

    Mirrors :mod:`partcad_utils.logging_ansi_terminal`'s ops functions: the event
    is carried as ``extra`` on a CRITICAL record (CRITICAL so it is never dropped
    by the logger level), which the handler recognizes and forwards structurally.
    """
    logging.getLogger("partcad").critical(
        "%s: %s: %s: %s" % (kind, op, package, item),
        extra={"pc_event": kind, "op": op, "package": package, "item": item},
    )


def _process_start(op: str, package: str, item: Optional[str] = None) -> None:
    _emit_event("process_start", op, package, item)


def _process_end(op: str, package: str, item: Optional[str] = None) -> None:
    _emit_event("process_end", op, package, item)


def _action_start(op: str, package: str, item: Optional[str] = None) -> None:
    _emit_event("action_start", op, package, item)


def _action_end(op: str, package: str, item: Optional[str] = None) -> None:
    _emit_event("action_end", op, package, item)


def _action_progress(
    op: str, package: str, item: Optional[str] = None, fraction: float = 0.0, done=None, of=None
) -> None:
    extra = {"pc_event": "action_progress", "op": op, "package": package, "item": item, PROGRESS: fraction}
    if done is not None and of is not None:
        extra[DONE], extra[OF] = done, of
    logging.getLogger("partcad").critical(
        "action_progress: %s: %s: %s: %s" % (op, package, item, fraction), extra=extra
    )


def _timeout_start(seconds: float, package: str, item: Optional[str] = None, reason: Optional[str] = None) -> None:
    _emit_timeout(timeouts.START, seconds, package, item, reason)


def _timeout_end(seconds: float, package: str, item: Optional[str] = None, reason: Optional[str] = None) -> None:
    _emit_timeout(timeouts.END, seconds, package, item, reason)


def _emit_timeout(
    kind: str, seconds: float, package: str, item: Optional[str] = None, reason: Optional[str] = None
) -> None:
    """A timeout window marker, as a pc_event record like the others."""
    logging.getLogger("partcad").critical(
        "%s: %gs: %s: %s" % (kind, seconds, package, item),
        extra={
            "pc_event": kind,
            "op": None,
            "package": package,
            "item": item,
            timeouts.SECONDS: seconds,
            timeouts.REASON: reason,
        },
    )


def _feed_event(event: dict) -> None:
    """A run's feed event ('partcad_utils.feed'), handed to the client's hook as it is - never logged.

    Not a log record, as the other markers are: a run hands over thousands of
    frames, and every handler of the logger - Sentry's among them, which made
    each CRITICAL record an event of its own, ten milliseconds apiece - would
    see each. Through the same hook, in the same thread, so it reaches the
    client in order with the log lines around it.
    """
    if not isinstance(event, dict) or event.get("kind") not in feed.EVENT_KINDS:
        return
    handler = _forward_handler
    hook = getattr(handler, "_hook", None) if handler is not None else None
    if hook is None:
        return
    try:
        hook(dict(event))
    except Exception:  # pylint: disable=broad-except
        # As a log record whose hook failed is: the client is told nothing more.
        pass


def record_to_event(record: logging.LogRecord) -> dict:
    """Turn a log record into the structured event dict sent to the client."""
    pc_event = getattr(record, "pc_event", None)
    if pc_event in timeouts.KINDS:
        return timeouts.event(
            pc_event,
            getattr(record, timeouts.SECONDS, None),
            getattr(record, "package", None),
            getattr(record, "item", None),
            getattr(record, timeouts.REASON, None),
        )
    if pc_event is not None:
        event = {
            "kind": pc_event,
            "op": getattr(record, "op", None),
            "package": getattr(record, "package", None),
            "item": getattr(record, "item", None),
        }
        if pc_event == "action_progress":
            event[PROGRESS] = getattr(record, PROGRESS, None)
            if getattr(record, OF, None) is not None:
                event[DONE], event[OF] = getattr(record, DONE, None), getattr(record, OF)
        return event
    return {
        "kind": "log",
        "levelno": record.levelno,
        "levelname": record.levelname,
        "message": record.getMessage(),
        # When it happened, which the client stamps on a plain line: a client
        # printing it a moment later must not move the moment.
        "created": record.created,
    }


class _ForwardHandler(logging.Handler):
    """Serializes each PartCAD log record and hands it to the registered hook."""

    def __init__(self, hook):
        super().__init__()
        self._hook = hook

    def set_hook(self, hook) -> None:
        self._hook = hook

    def emit(self, record: logging.LogRecord) -> None:
        try:
            hook = self._hook
            if hook is not None:
                hook(record_to_event(record))
        except Exception:  # pylint: disable=broad-except
            self.handleError(record)


class AnchoredRotatingFileHandler(RotatingFileHandler):
    """A ``RotatingFileHandler`` whose files are reached through a directory descriptor.

    For the daemon's ``partcad.log`` (`partcad_utils.workspace.AnchoredFile`):
    opened, renamed and removed relative to the descriptor of a directory that
    was checked, and never through a symbolic link, so that a directory renamed
    afterwards cannot point this process's writes at another file. The path is
    kept as ``baseFilename``, for what says where the log is.
    """

    def __init__(self, anchored, maxBytes: int = 0, backupCount: int = 0, encoding: Optional[str] = None):
        # `delay`: the base class would open the path itself. And not `_name`,
        # which is `logging.Handler`'s own.
        super().__init__(anchored.path, maxBytes=maxBytes, backupCount=backupCount, encoding=encoding, delay=True)
        self._anchor_fd = anchored.dir_fd
        self._anchor_name = anchored.name

    def _open(self):
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        fd = os.open(self._anchor_name, flags, 0o600, dir_fd=self._anchor_fd)
        return open(fd, "a", encoding=self.encoding, errors=self.errors)

    def _exists(self, name: str) -> bool:
        try:
            os.stat(name, dir_fd=self._anchor_fd, follow_symlinks=False)
        except OSError:
            return False
        return True

    def shouldRollover(self, record) -> bool:
        if self.stream is None:
            self.stream = self._open()
        if self.maxBytes > 0:
            position = self.stream.tell()
            if position and position + len("%s\n" % self.format(record)) >= self.maxBytes:
                return True
        return False

    def doRollover(self) -> None:
        if self.stream:
            self.stream.close()
            self.stream = None
        fd = self._anchor_fd
        names = [self._anchor_name] + ["%s.%d" % (self._anchor_name, index) for index in range(1, self.backupCount + 1)]
        for index in range(self.backupCount - 1, -1, -1):
            source, destination = names[index], names[index + 1]
            if self._exists(source):
                if self._exists(destination):
                    os.remove(destination, dir_fd=fd)
                os.rename(source, destination, src_dir_fd=fd, dst_dir_fd=fd)
        if not self.delay:  # pragma: no cover - constructed delayed; `emit` reopens
            self.stream = self._open()


def _file_handler_for(log_file) -> RotatingFileHandler:
    # UTF-8 rather than the locale's encoding, which on Windows is a code page:
    # a record with a character it lacks -- a path under a home directory, a
    # part's description -- was dropped from the file, and a "Logging error"
    # traceback written to the daemon's standard error in its place.
    if isinstance(log_file, str):
        return RotatingFileHandler(log_file, maxBytes=FILE_MAX_BYTES, backupCount=FILE_BACKUP_COUNT, encoding="utf-8")
    return AnchoredRotatingFileHandler(
        log_file, maxBytes=FILE_MAX_BYTES, backupCount=FILE_BACKUP_COUNT, encoding="utf-8"
    )


class _PcEventFilter(logging.Filter):
    """Keeps the pc_event control records out of the rotating file."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not hasattr(record, "pc_event")


_forward_handler: Optional[_ForwardHandler] = None
_file_handler: Optional[RotatingFileHandler] = None
_saved_handlers: list = []


def init(hook, log_file: "Union[str, AnchoredFile, None]" = None, file_level: int = logging.DEBUG) -> None:
    """Route PartCAD's logging to ``hook`` (and, optionally, a rotating file).

    ``hook`` is any callable taking one structured event dict. ``log_file``, if
    given, receives every real log record (not pc_event markers) at
    ``file_level`` regardless of what the client requested: a path, or a
    `partcad_utils.workspace.AnchoredFile` reached through a directory
    descriptor (:class:`AnchoredRotatingFileHandler`).
    """
    global _forward_handler, _file_handler, _saved_handlers

    logger = logging.getLogger("partcad")

    if _forward_handler is None:
        # Take over the logger the way logging_ansi_terminal.init does: set aside
        # any pre-existing handlers so records go only where we route them.
        _saved_handlers = list(logger.handlers)
        for handler in _saved_handlers:
            logger.removeHandler(handler)
        _forward_handler = _ForwardHandler(hook)
        logger.addHandler(_forward_handler)
    else:
        _forward_handler.set_hook(hook)

    if log_file is not None and _file_handler is None:
        _file_handler = _file_handler_for(log_file)
        _file_handler.setLevel(file_level)
        _file_handler.addFilter(_PcEventFilter())
        _file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger.addHandler(_file_handler)

    ops.process_start = _process_start
    ops.process_end = _process_end
    ops.action_start = _action_start
    ops.action_end = _action_end
    ops.action_progress = _action_progress
    ops.timeout_start = _timeout_start
    ops.timeout_end = _timeout_end
    ops.feed_event = _feed_event

    # Now that a warning reaches the client, say the ones that were held back
    # because nothing could: the daemon finds those while importing 'partcad',
    # which is before this runs (see 'partcad_utils.logging.warning_once').
    release_held_warnings()


def fini() -> None:
    """Detach the handlers and restore the default process/action ops."""
    global _forward_handler, _file_handler, _saved_handlers

    logger = logging.getLogger("partcad")

    if _forward_handler is not None:
        logger.removeHandler(_forward_handler)
        _forward_handler = None
    if _file_handler is not None:
        logger.removeHandler(_file_handler)
        try:
            _file_handler.close()
        except Exception:  # pylint: disable=broad-except
            pass
        _file_handler = None

    for handler in _saved_handlers:
        logger.addHandler(handler)
    _saved_handlers = []

    # Drop the instance overrides so ops falls back to the class-level defaults.
    for attr in _OPS:
        try:
            delattr(ops, attr)
        except AttributeError:
            pass
