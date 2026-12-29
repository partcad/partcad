#
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-02-04
#
# Licensed under Apache License, Version 2.0.

import atexit
import logging
import queue
import sys
import threading
import time
from logging.handlers import QueueHandler, QueueListener
from typing import Any

from . import output_lost
from .logging import error, ops


class TimeSortedActions:
    def __init__(self) -> None:
        self.actions: dict = {}  # Use a regular dictionary to store data
        self.sorted_action_names: list[str] = []

    def __setitem__(self, key: str, value) -> None:
        if key in self.actions:
            self.sorted_action_names.remove(key)  # Remove old key if it exists
        self.actions[key] = value
        self.sorted_action_names.append(key)

    def __delitem__(self, key: str) -> None:
        del self.actions[key]
        self.sorted_action_names.remove(key)

    def __getitem__(self, key: str) -> dict:
        return self.actions[key]

    def keys(self) -> list[str]:
        return self.sorted_action_names

    def __contains__(self, key: str) -> bool:
        return key in self.actions


COLOR_DEBUG = "\033[94m"
COLOR_INFO = "\033[92m\033[1m"
COLOR_WARN = "\033[93m"
COLOR_ERROR = "\033[91m"
COLOR_CRIT = "\033[91m\033[1m"
COLOR_NONE = "\033[0m"

COLOR_ACTION = "\033[1m"

WRAP = "\033[?7h"
NO_WRAP = "\033[?7l"


def ansi_process_start(op: str, package: str, item: str | None = None):
    logging.getLogger("partcad").critical(
        "process_start: %s: %s: %s" % (op, package, item),
        extra={
            "pc_event": "process_start",
            "op": op,
            "package": package,
            "item": item,
        },
    )


def ansi_process_end(op: str, package: str, item: str | None = None):
    logging.getLogger("partcad").critical(
        "process_end: %s: %s: %s" % (op, package, item),
        extra={
            "pc_event": "process_end",
            "op": op,
            "package": package,
            "item": item,
        },
    )
    # The footer is erased when this record is drawn, on the renderer's own
    # thread. Whatever the command writes once its process is over -- its
    # result, click's error panel -- is written straight to the terminal, and
    # written before that, it landed under the footer, and the erase took its
    # last line instead of the footer's.
    drain()


# How long 'drain' waits for the renderer, at most: a renderer that has stopped
# drawing must not be able to hang the command that is waiting for it.
DRAIN_SECONDS = 5.0


def drain(seconds: float = DRAIN_SECONDS) -> None:
    """Wait until every record logged so far has been drawn; nothing when the renderer is not running."""
    pending, running = log_queue, listener
    if pending is None or running is None:
        return
    if threading.current_thread() is getattr(running, "_thread", None):
        # The renderer itself: it would be waiting for itself.
        return
    deadline = time.monotonic() + seconds
    with pending.all_tasks_done:
        while pending.unfinished_tasks:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            pending.all_tasks_done.wait(remaining)


def ansi_action_start(op: str, package: str, item: str | None = None):
    logging.getLogger("partcad").critical(
        "action_start: %s: %s: %s" % (op, package, item),
        extra={
            "pc_event": "action_start",
            "op": op,
            "package": package,
            "item": item,
        },
    )


def ansi_action_end(op: str, package: str, item: str | None = None):
    logging.getLogger("partcad").critical(
        "action_end: %s: %s: %s" % (op, package, item),
        extra={
            "pc_event": "action_end",
            "op": op,
            "package": package,
            "item": item,
        },
    )


def ansi_action_progress(op: str, package: str, item: str | None = None, fraction: float = 0.0, done=None, of=None):
    # The footer says the fraction; a count ('done' of 'of') is for a client
    # that says it in words.
    logging.getLogger("partcad").critical(
        "action_progress: %s: %s: %s: %s" % (op, package, item, fraction),
        extra={
            "pc_event": "action_progress",
            "op": op,
            "package": package,
            "item": item,
            "progress": fraction,
        },
    )


def progress_label(fraction) -> str:
    """What an action's line of the footer says about how far it has got: ``[42%] ``, or nothing."""
    if fraction is None:
        return ""
    try:
        return "[%d%%] " % int(min(1.0, max(0.0, float(fraction))) * 100)
    except (TypeError, ValueError):
        return ""


def action_key(op: str, package: str, item: str | None = None) -> str:
    """What an action is told apart from every other action by, while it runs.

    The progress display tracks running actions by this alone, so two actions
    open at once must never share one: the second would replace the first in
    the footer, the first to end would take the entry both were sharing, and the
    other would end with nothing to end and nobody timing it. An action that can
    run beside another of its kind on the same object says what it is for in its
    name ('extra') until the two differ; 'tests/conftest.py' fails any test in
    which two open actions share a key.
    """
    # Formatted rather than concatenated: the renderer computes this while
    # holding its lock, and a caller that hands over something other than a
    # string must not be able to make it raise there and keep the lock forever.
    if item is None:
        return "%s-%s" % (op, package)
    return "%s-%s:%s" % (op, package, item)


def _target(record) -> str:
    """What a process or an action is working on, as the footer shows it."""
    if record.item is None:
        return "%s" % record.package
    return "%s:%s" % (record.package, record.item)


class AnsiTerminalProgressHandler(logging.Handler):
    MAX_LINES = 8
    HEAD_LINES = 3

    def __init__(self, stream=sys.stdout) -> None:
        super().__init__()
        self.thread_lock = threading.Lock()
        if stream is not None:
            self.stream = stream
        else:
            self.stream = sys.stdout

        self.thread = None

        self.process = None
        self.process_target = None
        self.process_start = None
        self.footer_size = 0
        # Processes started while another was open, shown as its actions (see 'emit').
        self.nested = []

        self.actions = TimeSortedActions()
        self.actions_running = 0
        self.actions_total = 0

        self.last_output = 0.0

        # The write that failed, after which this renderer writes nothing more
        # (see 'partcad_utils.output_lost').
        self.lost = None

    def _write(self, output: str) -> None:
        """Write and flush ``output``, unless a write has failed already.

        A failure must not leave this method: it would end the thread writing --
        the queue listener's, or the footer's own -- and every line after it would
        be lost while the command went on as if nothing had happened.
        """
        if not output or self.lost is not None:
            return
        try:
            self.stream.write(output)
            self.stream.flush()
        except Exception as e:  # noqa: BLE001 -- whatever stopped the output, the renderer goes on
            self.lost = e
            output_lost.report(self.stream, e)

    def clear_footer(self):
        return "\u001b[1A\u001b[2K" * self.footer_size

    def run_thread(self):
        while self.process is not None:
            time.sleep(0.25)
            if time.time() - self.last_output > 0.5:
                self.emit(None)

    def emit(self, record: Any):  # a record with the 'extra' of an event, or None to redraw
        now = time.time()

        # output accumulates the string that will be emitted before 'return'
        output = ""
        # What went wrong while the lock was held, reported once it is not. A
        # report is a log record, and a log record comes back here: straight
        # back, on this same thread, where the renderer is driven synchronously
        # (a daemon rendering for the IDE, see 'logging_ansi_render'). Reported
        # under the lock, it waits for the lock forever, and so does every task
        # of the event loop that thread is running.
        complaint = None

        # protect the status data store in 'self' from other threads
        self.thread_lock.acquire()

        if record is not None:
            ignore_message = False
            if hasattr(record, "pc_event"):
                if record.pc_event == "process_start" and self.process is not None:
                    # A process inside a process: a command on the client that
                    # holds one open -- `pc ide open`, waiting for the application
                    # it started -- asks the daemon for work, and the daemon's
                    # own process for it is forwarded here. There is one
                    # footer, so the inner one is a line of it, like an action,
                    # and it ends as one.
                    key = "process:" + action_key(record.op, record.package, record.item)
                    self.nested.append(key)
                    self.actions[key] = {"op": record.op, "target": _target(record), "start": time.time()}
                    self.actions_running += 1
                    self.actions_total += 1
                elif (
                    record.pc_event == "process_end"
                    and ("process:" + action_key(record.op, record.package, record.item)) in self.nested
                ):
                    key = "process:" + action_key(record.op, record.package, record.item)
                    self.nested.remove(key)
                    if key in self.actions and key not in self.nested:
                        del self.actions[key]
                    self.actions_running -= 1
                elif record.pc_event == "process_start":
                    self.process = record.op
                    self.process_target = _target(record)
                    self.process_start = time.time()
                    self.actions_total = 0

                    if self.thread is not None:
                        self.thread_lock.release()
                        raise Exception("nested processes")
                    self.thread = threading.Thread(
                        target=self.run_thread,
                        name="ansi-terminal-update-" + str(now),
                    )
                    self.thread_lock.release()
                    self.thread.start()
                    return
                elif record.pc_event == "process_end":
                    self.process = None  # This also signals the thread to stop
                    # Any process still open inside it has lost its footer.
                    for key in self.nested:
                        if key in self.actions:
                            del self.actions[key]
                    self.actions_running -= len(self.nested)
                    self.nested = []
                    output += self.clear_footer()
                    self.footer_size = 0

                    self.last_output = 0.0
                    th = self.thread
                    self.thread = None
                    self.thread_lock.release()

                    assert th is not None  # started with the process
                    th.join()

                    self._write(output)
                    return

                elif record.pc_event == "action_start":
                    action = {"op": record.op, "target": _target(record), "start": time.time()}
                    self.actions[action_key(record.op, record.package, record.item)] = action

                    self.actions_running += 1
                    self.actions_total += 1
                elif record.pc_event == "action_end":
                    key = action_key(record.op, record.package, record.item)
                    if key in self.actions:
                        del self.actions[key]
                    else:
                        # Two actions were open under one key at once (see
                        # 'action_key'), and the other one has ended already.
                        complaint = "action_key not found: %s: among %s" % (key, str(self.actions.keys()))

                    self.actions_running -= 1
                elif record.pc_event == "action_progress":
                    key = action_key(record.op, record.package, record.item)
                    # An action that has ended already has nothing to show it
                    # on, and a report can arrive just after its end.
                    if key in self.actions:
                        self.actions[key]["progress"] = getattr(record, "progress", None)
                ignore_message = True

        output += self.clear_footer()

        if record is not None:
            if not ignore_message:
                if record.levelno == logging.DEBUG:
                    output += COLOR_DEBUG + "DEBUG:" + COLOR_NONE + " "
                elif record.levelno == logging.INFO:
                    output += COLOR_INFO + "INFO: " + COLOR_NONE + " "
                elif record.levelno == logging.WARN:
                    output += COLOR_WARN + "WARN:" + COLOR_NONE + " "
                elif record.levelno == logging.ERROR:
                    output += COLOR_ERROR + "ERROR:" + COLOR_NONE + " "
                elif record.levelno == logging.CRITICAL:
                    output += COLOR_CRIT + "CRIT:" + COLOR_NONE + " "

                msg = self.format(record)
                output += "%s\n" % msg

        if self.process is not None:
            assert self.process_start is not None  # set with 'process'
            seconds = int(now - self.process_start)

            output += NO_WRAP
            output += "%s[ %d / %d ]%s %s%s%s %s; %ds\n" % (
                COLOR_INFO,
                self.actions_running,
                self.actions_total,
                COLOR_NONE,
                COLOR_ACTION,
                self.process,
                COLOR_NONE,
                self.process_target,
                seconds,
            )
            self.footer_size = 1

            sorted_actions = self.actions.keys()
            if len(sorted_actions) > self.MAX_LINES:
                sorted_actions = (
                    sorted_actions[: self.HEAD_LINES] + sorted_actions[-(self.MAX_LINES - self.HEAD_LINES - 1) :]
                )
                # output += str(len(sorted_actions)) + " actions\n"
                skip_line = True
            else:
                sorted_actions = sorted_actions[: self.MAX_LINES]
                skip_line = False
            for i, action_string in enumerate(sorted_actions, 0):
                action = self.actions[action_string]
                output += "%s\t[%s]%s %s%s [%ds]\n" % (
                    COLOR_ACTION,
                    action["op"],
                    COLOR_NONE,
                    progress_label(action.get("progress")),
                    action["target"],
                    now - action["start"],
                )
                if skip_line and i == self.HEAD_LINES - 1:
                    output += "\t...\n"
                    self.footer_size += 1
                self.footer_size += 1
            output += WRAP
        else:
            self.footer_size = 0

        self.last_output = now
        self.thread_lock.release()
        self._write(output)
        if complaint is not None:
            error(complaint)

        return


listener = None
queue_handler: QueueHandler | None = None
old_handlers = []
log_queue = None

# The four 'ops' this renderer takes over, and what each was before it did: an
# attribute of 'ops' itself, or nothing - the class's default - which 'fini'
# puts back. None while the renderer is not installed.
OPS = ("process_start", "process_end", "action_start", "action_end", "action_progress")
old_ops = None
_UNSET = object()


def fini():
    global listener
    global queue_handler

    if queue_handler is not None:
        logger = logging.getLogger("partcad")
        for handler in logger.handlers:
            if handler == queue_handler:
                logger.removeHandler(handler)
        for handler in old_handlers:
            logger.addHandler(handler)
        queue_handler = None

    if listener is not None:
        atexit.unregister(fini)
        listener.stop()
        listener = None

    # And the 'ops' it routed through itself, which outlived it: every
    # process and action of whatever ran next in the same interpreter - the
    # next session of a daemon, the next test of a worker - went on being
    # written out as a terminal's footer, as records of level CRITICAL.
    _restore_ops()
    old_handlers.clear()


def _restore_ops():
    global old_ops

    if old_ops is None:
        return
    for name, previous in old_ops.items():
        if previous is _UNSET:
            ops.__dict__.pop(name, None)
        else:
            setattr(ops, name, previous)
    old_ops = None


def init(stream=None):
    global listener
    global queue_handler
    global log_queue
    global old_ops

    if log_queue is None:
        log_queue = queue.Queue(-1)

    if queue_handler is None:
        queue_handler = QueueHandler(log_queue)

        logger = logging.getLogger("partcad")
        handlers = logger.handlers
        for handler in handlers:
            old_handlers.append(handler)
            logger.removeHandler(handler)
        logger.addHandler(queue_handler)

    if listener is None:
        output_handler = AnsiTerminalProgressHandler(stream=stream)
        listener = QueueListener(log_queue, output_handler)
        listener.start()
        atexit.register(fini)

    if old_ops is None:
        old_ops = {name: ops.__dict__.get(name, _UNSET) for name in OPS}
    ops.process_start = ansi_process_start
    ops.process_end = ansi_process_end
    ops.action_start = ansi_action_start
    ops.action_end = ansi_action_end
    ops.action_progress = ansi_action_progress
