#
# PartCAD, 2025
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-02-04
#
# Licensed under Apache License, Version 2.0.

import atexit
import contextlib
import contextvars
import logging
import threading
import time
from logging import (  # noqa: F401  # re-exported so callers use pc_logging.DEBUG etc.
    CRITICAL,
    DEBUG,
    ERROR,
    INFO,
    WARN,
    WARNING,
)
from typing import Any

from opentelemetry import trace

from . import telemetry

# Track if any errors occurred during the execution for test purposes and for
# the main program to know if it should exit with an error code.
had_errors = False

# The first error that set the flag above, kept so that the exit can name it.
# The flag is read at the very end of a command, by which time the error that
# set it may be thousands of lines up the log -- and click's own abort prints
# "Aborted." and nothing else. Only the first: it is the one that has not been
# caused by an earlier failure.
first_error = None

# Other packages (such as 'pip' or 'pytest') may mess with the root logger
# in a way that we don't want. We create a separate logger for our own use.
# For example, 'pip' sets up a filter that drops 'extra's from log records,
# thus turning 'process_start' and 'process_end' into regular error messages.
logging.getLogger("partcad").propagate = False

# Wrap the logger to make it easier to use
setLevel = lambda *a, **kw: logging.getLogger("partcad").setLevel(*a, **kw)
getLevel = lambda: logging.getLogger("partcad").level
log = lambda *a, **kw: logging.getLogger("partcad").log(*a, **kw)
debug = lambda *a, **kw: logging.getLogger("partcad").debug(*a, **kw)
info = lambda *a, **kw: logging.getLogger("partcad").info(*a, **kw)
warn = lambda *a, **kw: logging.getLogger("partcad").warn(*a, **kw)
warning = lambda *a, **kw: logging.getLogger("partcad").warning(*a, **kw)


# The values nothing said through here may hold, and how many runs asked for each
# to be kept back: a credential an implementation is handed, for as long as it
# runs. A solver that fails says what it likes on standard error, and that is
# logged, sent to a client and reported to telemetry, by code that has no idea
# there was a credential. So it is taken out here, where all of it passes, and
# not by each caller.
SCRUBBED = "<scrubbed>"
_withheld_lock = threading.Lock()
_withheld: dict = {}
# And every one of them there has been, which no report of an error may hold for
# as long as the process lives: it carries the variables of each function the
# error went through, and it is made by whoever handles the error, after the run.
_unreportable: set = set()


def never_report(values):
    """Keep 'values' out of everything sent to telemetry from now on (see 'scrub_report')."""
    with _withheld_lock:
        _unreportable.update(str(value) for value in values if value not in (None, ""))


def scrub_report(event):
    """What is about to be sent to telemetry, without a credential anything here was ever handed.

    Over the finished report rather than over the error it is of: an error has
    others it came from, and a report has the variables of every function on the
    way, which is where a credential is even when no message says it.
    """
    with _withheld_lock:
        secrets = list(_unreportable)
    return scrub(event, secrets) if secrets else event


@contextlib.contextmanager
def withholding(values):
    """Take each of 'values' out of everything logged while the block runs, by every thread of the process.

    Of the whole process rather than of this context, because what a command
    wrote is logged by whichever thread or task collects it.
    """
    values = [str(value) for value in values if value not in (None, "")]
    never_report(values)
    with _withheld_lock:
        for value in values:
            _withheld[value] = _withheld.get(value, 0) + 1
    try:
        yield
    finally:
        with _withheld_lock:
            for value in values:
                _withheld[value] -= 1
                if not _withheld[value]:
                    del _withheld[value]


def scrub(value, secrets=None) -> Any:
    """'value' with every withheld value in its text replaced, however deep: strings, lists, tuples and dicts.

    'secrets' are the values to take out, and those being withheld where it is
    not given. An exception is answered with as its text, and only where that
    text holds one of them.
    """
    if secrets is None:
        with _withheld_lock:
            secrets = list(_withheld)
    # The longest first: one that holds another is then replaced whole.
    secrets = sorted((str(secret) for secret in secrets if secret not in (None, "")), key=len, reverse=True)
    if not secrets:
        return value

    def scrubbed(each):
        if isinstance(each, str):
            # Itself where there is nothing to take out: a record a run holds
            # open is a string too ('partcad.records.Opened'), and a copy of it
            # is a path that nobody holds.
            for secret in secrets:
                if secret in each:
                    each = each.replace(secret, SCRUBBED)
            return each
        if isinstance(each, dict):
            return {scrubbed(key): scrubbed(item) for key, item in each.items()}
        if isinstance(each, (list, tuple)):
            return type(each)(scrubbed(item) for item in each) if type(each) in (list, tuple) else each
        if isinstance(each, BaseException):
            text = str(each)
            return scrubbed(text) if any(secret in text for secret in secrets) else each
        return each

    return scrubbed(value)


class _Withholding(logging.Filter):
    """Takes what is being withheld out of each record, whichever of the functions here logged it."""

    def filter(self, record):
        if _withheld:
            record.msg = scrub(record.msg)
            if record.args:
                record.args = scrub(record.args)
            if record.exc_info:
                # Rendered here, since a handler would render the original.
                record.exc_text = scrub(record.exc_text or logging.Formatter().formatException(record.exc_info))
                record.exc_info = None
        return True


logging.getLogger("partcad").addFilter(_Withholding())


# Warnings about the machine or the configuration rather than about the work: a
# 'threadsMax' below the minimum, a machine with fewer cores than PartCAD wants.
# Each stays true for as long as the process lives, so saying it on every
# request a daemon serves would bury everything else -- and saying it the moment
# it is found reaches nobody when that moment is before anything can render it.
# Both ends find them that early: the CLI while 'partcad_utils.user_config' is
# imported, long before its renderer exists, and the daemon while 'partcad' is
# imported, before its log is connected to the client, where a plain warning
# lands in the daemon's own log file and the user never sees it.
#
# So such a warning is said once per process, and only to a logger that has
# somewhere to send it; until then it is held, and 'release_held_warnings' says
# it. A note about the machine that is not a warning -- that it has fewer cores
# than PartCAD wants, which nothing about a command can change -- goes the same
# way at its own level ('info_once'). The CLI calls that once its renderer and its verbosity are in place (so
# '--quiet' still silences it), and the daemon's log forwarding as it is
# connected, inside the request whose client should hear it. A process that
# never connects anything -- a script importing 'partcad' -- hears it at exit,
# from Python's last-resort handler, rather than not at all.
#
# Both ends say it, then, and a client hears the daemon's too, forwarded: a bad
# setting was said twice on the first command (review R6 of the N re-check). So
# what a process said once is kept by its text as well ('_said_texts'), and a
# forwarded line that is one of them is not said again
# ('forwarded_said_already'); the other way round, a warning forwarded first is
# kept ('_heard_texts'), and this process does not say it again once it comes to
# it. Kept apart, because a line the daemon itself says twice is two lines: one
# part listed under each of two suppliers. Bounded: past 'SAID_TEXTS_MOST'
# nothing more is kept, and a repeat is said.
_once_lock = threading.Lock()
_said_once: set = set()
_held: dict = {}
_said_texts: set = set()
_heard_texts: set = set()
SAID_TEXTS_MOST = 4096


def warning_once(key, message: str) -> None:
    """Warn with ``message`` once in this process, as soon as somebody can hear it.

    ``key`` is what makes two warnings the same one: the same key is said once
    however many times, and from however many places, it is warned about.
    """
    _say_once(key, message, logging.WARNING)


def info_once(key, message: str) -> None:
    """Say ``message`` once in this process, as information, as soon as somebody can hear it.

    'warning_once' for what is worth knowing and not worth a warning: a check
    for "no warnings" -- a script's, a test's -- is about the work, and should
    not depend on the machine it runs on.
    """
    _say_once(key, message, logging.INFO)


def _say_once(key, message: str, level: int) -> None:
    with _once_lock:
        if key in _said_once or key in _held:
            return
        if message in _said_texts or message in _heard_texts:
            # Heard already, forwarded from a daemon that said it first.
            _said_once.add(key)
            return
        if not logging.getLogger("partcad").handlers:
            _held[key] = (level, message)
            return
        _said_once.add(key)
        _keep_text(message)
    log(level, message)


def _keep_text(message: str, heard: bool = False) -> None:
    """Keep 'message' as said here, or as heard from a daemon, while there is room (under '_once_lock')."""
    texts = _heard_texts if heard else _said_texts
    if len(texts) < SAID_TEXTS_MOST:
        texts.add(message)


def forwarded_said_already(message: str, level: int) -> bool:
    """Whether a line a daemon forwarded is one this process has said once already - then it is not said again.

    A warning or a note it has not said is kept, so that this process does not
    say it once it comes to it ('_say_once').
    """
    with _once_lock:
        if message in _said_texts:
            return True
        held = [key for key, (_level, text) in _held.items() if text == message]
        for key in held:
            # Held here, unsaid: the daemon's line says it.
            del _held[key]
            _said_once.add(key)
        if level in (logging.WARNING, logging.INFO):
            _keep_text(message, heard=True)
        return False


def release_held_warnings(say: bool = True) -> None:
    """Say what 'warning_once' and 'info_once' had to hold back, now that it can be heard.

    With ``say`` false they are counted as said without being said, for a
    process whose only listener has heard them already (see the '--stdio'
    service in 'partcad_service_json_rpc.__main__').

    At exit, with nothing connected, Python's last-resort handler says only
    warnings: a held note is dropped there, which is what a note is for.
    """
    with _once_lock:
        held = [(key, said) for key, said in _held.items() if said[1] not in _said_texts | _heard_texts]
        _said_once.update(_held)
        _held.clear()
        if say:
            for _key, (_level, message) in held:
                _keep_text(message)
    if say:
        for _key, (level, message) in held:
            log(level, message)


# Registered after 'logging' registered its own shutdown, so it runs first.
atexit.register(release_held_warnings)


def reset_errors():
    """
    Reset the error tracking.

    This should be called before running a new test. This function modifies a global variable and should be called
    with appropriate thread safety considerations.
    """
    global had_errors, first_error
    had_errors = False
    first_error = None


def _rendered(args):
    """The message as the user saw it, for `first_error`.

    Callers use both styles: a pre-formatted string, and the lazy
    ``("%s failed", name)`` the stdlib takes. Rendering must never be what
    fails, so anything unexpected falls back to the format string itself.
    """
    if not args:
        return None
    try:
        return str(args[0]) % args[1:] if len(args) > 1 else str(args[0])
    except Exception:
        return str(args[0])


# TODO(clairbee): replace this with some kind of a hook, so that it can be handled differently in CLI and IDE, and ignored in backend jobs
def _track_error(args):
    global had_errors, first_error
    if args and len(args) > 1:
        if "conda run pythonw" in str(args[0]):
            return
    had_errors = True
    if first_error is None:
        first_error = _rendered(args)


def error(*args, **kwargs):
    args = scrub(args)
    _track_error(args)
    logging.getLogger("partcad").error(*args, **kwargs)
    telemetry.capture_message(str(args) + str(kwargs), level="error")
    current_span = trace.get_current_span()
    if current_span:
        current_span.set_status(trace.Status(trace.StatusCode.ERROR, str(args)))


def critical(*args, **kwargs):
    args = scrub(args)
    logging.getLogger("partcad").critical(*args, **kwargs)
    telemetry.capture_message(str(args) + str(kwargs), level="debug")


# Some pytest versions/configurations/plugins mess with the exception method
# so lambdas don't work
def exception(
    *args,
):
    args = scrub(args)
    _track_error(args)
    logging.getLogger("partcad").exception(*args)
    # Several callers pass a preformatted string rather than an exception
    # object (e.g. logging a wrapper's already-stringified error). Sentry's
    # capture_exception rejects a non-exception with "Expected Exception object
    # to report", which would turn the error being logged into a crash of the
    # logging call itself. Route non-exceptions to capture_message instead.
    if args and isinstance(args[0], BaseException):
        telemetry.capture_exception(args[0])
    elif args:
        telemetry.capture_message(str(args[0]), level="error")


# Create 'ops' that are used for dependency injection of the logic to control
# the logging context (e.g. the current state of processes and actions).
def default_process_start(self_ops, op: str, package: str, item: str | None = None):
    if item is None:
        debug("Starting process: %s: %s" % (op, package))
    else:
        debug("Starting process: %s: %s: %s" % (op, package, item))


def default_process_end(self_ops, op: str, package: str, item: str | None = None):
    pass


def default_action_start(self_ops, op: str, package: str, item: str | None = None):
    # Counted afresh: a report that came in just after an action of the same
    # name ended would otherwise leave the tenth it reached, and every report of
    # this one below it would be taken for one already said.
    forget_progress(op, package, item)
    if item is None:
        debug("Starting action: %s: %s" % (op, package))
    else:
        debug("Starting action: %s: %s: %s" % (op, package, item))


def default_action_end(self_ops, op: str, package: str, item: str | None = None):
    forget_progress(op, package, item)
    if item is None:
        debug("Finished action: %s: %s" % (op, package))
    else:
        debug("Finished action: %s: %s: %s" % (op, package, item))


# The tenth of the way each running action last said it had reached, in a plain
# log (see 'default_action_progress'), by (op, package, item).
_progress_lock = threading.Lock()
_progress_said: dict = {}


def default_action_progress(
    self_ops, op: str, package: str, item: str | None, fraction: float, done: int | None = None, of: int | None = None
):
    """How far an action has got, in a plain log: a line each time it passes another tenth of the way.

    ``PROGRESS: <op>: <package>[: <item>]: <percent>%`` -- the shape of the
    ``DONE`` line the same action ends with. Every tenth rather than every
    report: a report can come several times a second, and a plain log is read
    after the fact, by a person or an agent, for where the time went. The ANSI
    footer, which redraws in place, shows every one (see
    'partcad_utils.logging_ansi_terminal'). The count a report may carry -- so
    many of so many frames drawn -- is for a client that says it in words (the
    editor's "Save to ..."), not for this line.
    """
    tenth = int(_clamped(fraction) * 10)
    key = (op, package, item)
    with _progress_lock:
        said = _progress_said.get(key)
        if said is not None and tenth <= said:
            return
        _progress_said[key] = tenth
    percent = round(_clamped(fraction) * 100)
    if item is None:
        info("PROGRESS: %s: %s: %d%%" % (op, package, percent))
    else:
        info("PROGRESS: %s: %s: %s: %d%%" % (op, package, item, percent))


def forget_progress(op: str, package: str, item: str | None = None) -> None:
    """Drop what 'default_action_progress' kept about an action, which has ended."""
    with _progress_lock:
        _progress_said.pop((op, package, item), None)


def _counted(done, of) -> bool:
    """Whether 'done' of 'of' is a count to carry: two whole numbers, none below nought and 'of' above it."""
    whole = all(isinstance(n, int) and not isinstance(n, bool) for n in (done, of))
    return whole and 0 <= done <= of and of > 0


def _clamped(fraction) -> float:
    try:
        return min(1.0, max(0.0, float(fraction)))
    except (TypeError, ValueError):
        return 0.0


# The window a long, silent stretch of work is open for -- an object's declared
# timeout, or a sandbox install (see 'Timeout' below). It means something only
# to a client waiting on a daemon, so the default -- the in-process backends --
# is to do nothing with it.
def default_timeout_start(self_ops, seconds: float, package: str, item: str | None = None, reason: str | None = None):
    pass


def default_timeout_end(self_ops, seconds: float, package: str, item: str | None = None, reason: str | None = None):
    pass


# What a client that asked for a run's live feed is told of it, frame by frame
# ('partcad_utils.feed': its start, each frame, a video's growth, its end). It
# means something only to a client waiting on a daemon, like the timeout window,
# so the default - the in-process backends - is to do nothing with it.
def default_feed_event(self_ops, event: dict):
    pass


# Dependency injection point for logging plugins
class Ops:
    process_start = default_process_start
    process_end = default_process_end
    action_start = default_action_start
    action_end = default_action_end
    action_progress = default_action_progress
    timeout_start = default_timeout_start
    timeout_end = default_timeout_end
    feed_event = default_feed_event


ops = Ops()


def feed_event(event: dict) -> None:
    """Tell the client being served of a run's feed ('partcad_utils.feed.event'): nothing, where none is."""
    ops.feed_event(event)


# Only one 'process' at a time, no recursion: of this program, where nothing says
# otherwise - a command, a script. A daemon serves requests side by side, and one
# lock for all of them is every request waiting for every other's, for as long as
# it runs and with nothing said about it. So there it is one at a time *for a
# request*: each is served with a lock of its own ('processes_of_its_own'), which
# every thread working for it finds in its context.
process_lock = threading.Lock()
_process_lock_here: contextvars.ContextVar = contextvars.ContextVar("partcad_process_lock", default=None)


@contextlib.contextmanager
def processes_of_its_own():
    """Within it, a process waits for the processes started within it, and for nobody else's."""
    reset = _process_lock_here.set(threading.Lock())
    try:
        yield
    finally:
        _process_lock_here.reset(reset)


process_transaction = None
process_span = None


def _done(log, op: str, package: str, item, start: float) -> None:
    """Report that a process or an action finished, and how long it took.

    One line for both, in one format, so that a log can be timed the same way
    at every level: a recursive run's packages, the objects in each, and the
    steps of each object all end in a ``DONE`` line with the seconds they took.
    A process logs it with ``info`` and an action with ``debug``: a run has a
    handful of processes and thousands of actions, so the actions' lines are
    for a verbose log (and the daemon's ``partcad.log`` when it runs verbose).
    """
    delta = time.time() - start
    if item is None:
        log("DONE: %s: %s: %.2fs" % (op, package, delta))
    else:
        log("DONE: %s: %s: %s: %.2fs" % (op, package, item, delta))


# Classes to be used with "with()" to alter the logging context.
class Process(object):
    def __init__(
        self,
        op: str,
        package: str,
        item: str | None = None,
    ):
        self.op = op
        self.package = package
        self.item = item
        self.succeeded = False
        self.start = 0.0
        self.span_ctx_mgr = None
        # The one taken, for '__exit__' to give back: the same whichever thread
        # ends the process.
        self._lock = process_lock

    async def __aenter__(self):
        return self.__enter__()

    def __enter__(self):

        self._lock = _process_lock_here.get() or process_lock
        if self._lock.acquire():
            self.start = time.time()
            attributes = {
                "package": self.package,
            }
            if self.item:
                attributes["item"] = self.item

            self.span_ctx_mgr = telemetry.start_as_current_span(
                f"Process: {self.op}",
                attributes=attributes,
            )
            self.span_ctx_mgr.__enter__()
            ops.process_start(self.op, self.package, self.item)
            self.succeeded = True
        else:
            error("Nested process is detected. Status reporting is invalid.")
            self.succeeded = False
        return self

    async def __aexit__(self, *args):
        self.__exit__(*args)

    def __exit__(self, *_args):

        if self.succeeded:
            self._lock.release()
            # Said before the end marker rather than after it: a renderer that
            # draws a footer waits for that marker to be drawn before the
            # command goes on (see 'logging_ansi_terminal.ansi_process_end'), and
            # a line logged after it could come out after the command's result.
            _done(info, self.op, self.package, self.item, self.start)
            ops.process_end(self.op, self.package, self.item)
            assert self.span_ctx_mgr is not None  # entered
            self.span_ctx_mgr.__exit__(*_args)


# The innermost action open in this context, which 'progress' reports for.
_current_action: contextvars.ContextVar = contextvars.ContextVar("partcad_current_action", default=None)

# What the implementations a request ran said beside their answers, for that
# request's answer ('collecting_said'): kept here rather than on PartCAD's side
# because the daemon reloads 'partcad' in place, and a context variable of a
# module reloaded is a new one nobody set.
_said: contextvars.ContextVar = contextvars.ContextVar("partcad_said", default=None)


@contextlib.contextmanager
def collecting_said():
    """Collect, for as long as this is open, the warnings implementations give beside their answers: the list of them.

    What a render or an export method hands back beside its files (review V3
    of stage 9: only 'render.inline' did, and the IDE's Save dialog showed what
    the other methods' types said to nobody). Each is as it is logged, led by
    whom it is of ('partcad.output.report_messages'), and each once. The tasks
    'asyncio.run' starts see the list, and so do the threads they hand work to.
    """
    found: list = []
    reset = _said.set(found)
    try:
        yield found
    finally:
        _said.reset(reset)


def said(message: str) -> None:
    """Add 'message' - a warning an implementation gave, as it is logged - to what is being collected, once; nothing when nothing is."""
    found = _said.get()
    if found is not None and message not in found:
        found.append(message)


def progress(fraction: float, done: int | None = None, of: int | None = None) -> None:
    """Say how far the action open in this context has got, from 0 to 1; nothing when none is.

    For code that does the work but did not open the action -- a download
    inside a step that is someone else's -- and so has no `Action` to call
    `Action.progress` on. The ANSI footer shows it as ``[42%]`` on that
    action's line, and a plain log as a ``PROGRESS`` line every tenth of the
    way. 'done' of 'of' is the count it is a fraction of, where it is one --
    frames of a video -- which a client may say in words.
    """
    action = _current_action.get()
    if action is not None:
        action.progress(fraction, done=done, of=of)


class Action(object):
    def __init__(
        self,
        op: str,
        package: str,
        item: str | None = None,
        extra: str | None = None,
    ):
        self.op = op
        self.package = package
        self.span_ctx_mgr = None
        self.start = 0.0
        # The action that was current before this one, put back when it ends.
        self._outer = None

        if extra:
            assert item is not None  # an extra is said of an item
            self.item = item + " : " + extra
        else:
            self.item = item

    async def __aenter__(self):
        return self.__enter__()

    def __enter__(self):
        attributes = {
            "package": self.package,
        }
        if self.item:
            attributes["item"] = self.item

        self.span_ctx_mgr = telemetry.start_as_current_span(
            f"Action: {self.op}",
            attributes=attributes,
        )
        self.span_ctx_mgr.__enter__()
        self.start = time.time()
        ops.action_start(self.op, self.package, self.item)
        self._outer = _current_action.get()
        _current_action.set(self)
        return self

    def progress(self, fraction: float, done: int | None = None, of: int | None = None) -> None:
        """Say how far this action has got, from 0 to 1: ``[42%]`` on its line of the ANSI footer.

        And of what count, where it is one ('done' of 'of'), carried to a client
        beside the fraction. Passed on only when given: a logging plugin from
        before it takes four arguments.
        """
        if _counted(done, of):
            ops.action_progress(self.op, self.package, self.item, _clamped(fraction), done=done, of=of)
        else:
            ops.action_progress(self.op, self.package, self.item, _clamped(fraction))

    async def __aexit__(self, *args):
        self.__exit__(*args)

    def __exit__(self, *args):
        # Set rather than reset with a token: an action is ended where it was
        # started, but a token from another context would raise, here, in the
        # middle of ending it.
        _current_action.set(self._outer)
        ops.action_end(self.op, self.package, self.item)
        assert self.span_ctx_mgr is not None  # entered
        self.span_ctx_mgr.__exit__(*args)
        _done(debug, self.op, self.package, self.item, self.start)


class Timeout(object):
    """The stretch of work an object's declared ``timeout:`` covers.

    Opened by whatever works on the object, and announced through ``ops`` the
    way a process or an action is: in-process it is nothing, and in a daemon it
    is a pair of markers that tell the waiting client to wait ``seconds``
    rather than its default for as long as this is open (see
    ``partcad_utils.timeouts``). ``seconds`` of None is an object that declares
    none, and is nothing everywhere -- so a caller can wrap every object
    without asking first.

    ``reason`` is for a window nothing declared: work PartCAD itself knows to
    be long and silent, such as a sandbox install, saying what it is so that a
    client that gives up all the same names that rather than a declaration.
    """

    def __init__(self, seconds: float | None, package: str, item: str | None = None, reason: str | None = None):
        self.seconds = seconds
        self.package = package
        self.item = item
        self.reason = reason

    def __enter__(self):
        if self.seconds is not None:
            ops.timeout_start(self.seconds, self.package, self.item, self.reason)
        return self

    def __exit__(self, *_args):
        if self.seconds is not None:
            ops.timeout_end(self.seconds, self.package, self.item, self.reason)
