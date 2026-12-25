#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the exit status of a sandbox process means, said in words.

Every piece of geometry PartCAD touches is computed in a subprocess, so a fault
in the CAD kernel reaches the core as a number and nothing else. On POSIX that
number is negative -- Python reports a death by signal as the negated signal --
and "exit code -11" is what a segmentation fault inside OCCT looks like by the
time anyone reads it. It names neither the signal nor the fact that there was
one.

So the number is turned into a sentence here, once, for every runtime and every
caller: which signal it was and what that signal is called. A caller that has
nothing else to say about a failure says this.

What is deliberately not said is where the operating system left its crash
report. That file is a full register and thread dump of whatever crashed, which
on a remote daemon is somebody else's machine and more than the failure needs to
disclose; and naming it is macOS-specific in a way that the signal is not.
Whoever is debugging a crash on their own machine knows where their own reports
are kept.
"""

import contextlib
import contextvars
import os
import re
import signal

from partcad_utils import framing

# Windows has no signals: a native fault surfaces as a large unsigned status
# code, and these two are the ones PartCAD's own sandboxes have produced. See
# https://github.com/CadQuery/cadquery/issues/1564 for the second one, which
# the Python runtimes deliberately tolerate from a process that has answered
# ('faulted_after_answering').
WINDOWS_FAULTS = {
    3221225477: "EXCEPTION_ACCESS_VIOLATION",
    3221226356: "STATUS_HEAP_CORRUPTION",
}

# The signals that mean the process faulted rather than that something asked it
# to stop. Only these say anything about the sandbox: a SIGKILL is the operating
# system (or PartCAD's own timeout) ending a process that was working perfectly
# well.
FAULT_SIGNALS = frozenset(
    getattr(signal, name)
    for name in ("SIGSEGV", "SIGBUS", "SIGILL", "SIGFPE", "SIGABRT", "SIGTRAP")
    if hasattr(signal, name)
)


def faulted_after_answering(returncode, answer) -> bool:
    """Whether a sandbox's Windows fault is to be read as success: it died having answered.

    Importing cadquery leaves the interpreter to die on its way out on Windows
    (CadQuery/cadquery#1564), after the wrapper wrote its answer, and that run
    worked. One that died before it answered did not, and the status is what
    says how. Read as success too, it was an empty answer with no reason given,
    and nothing could tell that the CAD kernel had crashed -- an exact
    projection that falls back on the polygonal one included (see
    'output.projection_fallback'). A wrapper's standard output is its answer and
    nothing else: everything that prints goes to standard error.

    Nor is a frame cut off part way an answer, however much of it there is:
    the process died writing it. 'process_output.answer' hands a frame back as
    its bytes only once it is whole, and one cut off as the text it decodes to.
    """
    return returncode in WINDOWS_FAULTS and bool(answer) and not framing.cut_off(answer)


def killed_by_signal(returncode) -> bool:
    """Whether this exit status means the process was killed rather than ended."""
    return returncode is not None and (returncode < 0 or returncode in WINDOWS_FAULTS)


def describe_exit_code(returncode) -> str:
    """Describe a process exit code, naming the signal if it was killed by one."""
    if returncode is None:
        return "no exit code"
    # POSIX reports a signal death as a negative returncode
    if returncode < 0:
        try:
            name = signal.Signals(-returncode).name
        except ValueError:
            name = "unknown signal"
        return "killed by signal %d (%s)" % (-returncode, name)
    if returncode in WINDOWS_FAULTS:
        return "exit code %d (%s)" % (returncode, WINDOWS_FAULTS[returncode])
    return "exit code %d" % returncode


def command_failure(command, returncode) -> str:
    """The message a caller reports when a sandbox command failed: a sentence, naming what it ran and how it ended.

    The one phrasing shared by every factory and every operation, so that a
    native crash reads the same wherever it is met. Not its command line
    (review N3): that is paths of PartCAD's own and of a sandbox, which say
    nothing to whoever reads it, and the script it ran is what does.
    """
    return "The process running %s ended without an answer: %s" % (_ran(command), describe_exit_code(returncode))


def _ran(command):
    """What a command ran, as a sentence names it: its script's name, else its program's."""
    parts = [str(part) for part in command or ()]
    script = next((part for part in parts if part.endswith(".py")), None)
    named = script or (parts[0] if parts else "")
    return "'%s'" % os.path.basename(named) if named else "a command"


def _ran_as_typed(command):
    """What a command ran, for a sentence about what it said: its script's name, else the command as one would type it.

    A sandbox's script is named, not the interpreter and the paths of PartCAD's
    own it runs under (review N3, P10); any other command - 'pip install ...' -
    is the words it was, which say what it was installing.
    """
    parts = [str(part) for part in command or ()] if not isinstance(command, str) else [command]
    if any(part.endswith(".py") for part in parts):
        return _ran(parts)
    return "'%s'" % " ".join(parts) if parts else "a command"


# ECMA-48's control functions, each whole (review T9 of stage 8 part B1), as
# far as a text can hold them (the review of T, U4). In any text, by their
# 7-bit forms: a control string - DCS, SOS, OSC, PM or APC, introduced by ESC
# and a letter - through its terminator (ST, or the BEL xterm ends an OSC with),
# or, with none, to the end of its line and no further; a control sequence -
# CSI, 'ESC [' - with its parameters, intermediates and final, or as far as it
# got; any other escape sequence - ESC, its intermediates and its final
# ('ESC ( B', 'ESC 7', 'ESC c') - or a lone ESC. A C1 code point in text
# (U+0080 to U+009F) is taken out as the one character it is and starts
# nothing: a text that has one is far likelier to be a letter of a code page
# read as Latin-1 - cp1252's 'Ÿ' is U+009F, APC - than a terminal's 8-bit
# control, and taken for an introducer it took the rest of the message with it.
_STRING_7 = "\x1b[PX\\]^_][^\x07\x1b\x9c\udc9c\n]*(?:\x07|\x1b\\\\|[\x9c\udc9c])?"
_SEQUENCE_7 = "\x1b\\[[0-?]*[ -/]*[@-~]?"
_ESCAPE = "\x1b[ -/]*[0-~]?"
_TEXT_ESCAPES = re.compile("|".join((_STRING_7, _SEQUENCE_7, _ESCAPE, "[\x80-\x9f]")))
# And in what arrived as bytes that are not UTF-8 - each byte that is not, a
# surrogate ('surrogateescape') - the 8-bit forms too, where they are whole: a
# control string through its terminator on the same line, a control sequence
# through its final. A C1 byte that begins neither is taken out alone, and
# starts nothing: such bytes are as likely a code page's letters ('ž' is 0x9E,
# PM, in cp1250 and cp1252) as a terminal's controls.
_STRING_8 = "[\udc90\udc98\udc9d\udc9e\udc9f][^\x07\x1b\x9c\udc9c\n]*(?:\x07|\x1b\\\\|[\x9c\udc9c])"
_SEQUENCE_8 = "\udc9b[0-?]*[ -/]*[@-~]"
_BYTE_ESCAPES = re.compile(
    "|".join((_STRING_7, _STRING_8, _SEQUENCE_7, _SEQUENCE_8, _ESCAPE, "[\x80-\x9f\udc80-\udc9f]"))
)
# A byte that was not UTF-8, as 'surrogateescape' holds it; and any surrogate at all, which text cannot hold.
_UNDECODED = re.compile("[\udc80-\udcff]")
_SURROGATE = re.compile("[\ud800-\udfff]")


def without_escapes(text) -> str:
    """What a process wrote, without the terminal control sequences in it. Never raises.

    A tool in a sandbox colours what it writes as if to a terminal - OCCT's
    STEP writer did, its banners in green - and PartCAD quotes that text in a
    log line, which '--no-ansi' promises carries no escape code, and in the
    Digital Thread, which drew each ESC as a box (found taking the stage-8
    screenshots). Bytes are read as UTF-8, and what is not UTF-8 is said with
    the replacement character - never as the bytes' repr - as is a surrogate
    in a text, which no text can hold: this words a failure, and a failure to
    word one is the worst of the two.
    """
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode("utf-8", "surrogateescape")
    text = str(text or "")
    # Bytes that were not UTF-8 - here, or before this was handed them - are
    # where an 8-bit control can be.
    escapes = _BYTE_ESCAPES if _UNDECODED.search(text) else _TEXT_ESCAPES
    return _SURROGATE.sub("\ufffd", escapes.sub("", text))


def stderr_said(command, stderr) -> str:
    """The warning that a command which succeeded wrote to its standard error: a sentence, not its command line."""
    return "%s wrote to its standard error: %s" % (_ran_as_typed(command), without_escapes(stderr).strip())


def failure_said(command, stderr) -> str:
    """What a command that failed wrote to its standard error, as it is logged: a sentence, not its command line."""
    return "%s failed: %s" % (_ran_as_typed(command), without_escapes(stderr).strip())


def failure_detail(stderr, returncode) -> str:
    """What to say about a failed command: what it said, and how it ended.

    Both, rather than one or the other. A process that writes to stderr and is
    then killed has said something worth keeping *and* ended in a way worth
    naming, and reporting the first instead of the second is how "killed by
    SIGSEGV" turns back into a pip warning with no failure attached to it.
    """
    said = without_escapes(stderr).strip()
    ended = describe_exit_code(returncode)
    return "%s (%s)" % (said, ended) if said else ended


def _faulted(returncode) -> bool:
    """Whether this process died of its own fault rather than being stopped."""
    if returncode in WINDOWS_FAULTS:
        return True
    return returncode is not None and returncode < 0 and -returncode in FAULT_SIGNALS


def native_fault(returncode) -> bool:
    """Whether a process died of a fault in native code, however its death is reported.

    A death by signal as Python reports it (negative) or as Windows does, and
    also as a shell or 'docker exec' reports it: 128 plus the signal, which is
    what a sandbox in a container hands back for a process that segfaulted.
    """
    if _faulted(returncode):
        return True
    return returncode is not None and returncode > 128 and (returncode - 128) in FAULT_SIGNALS


def describe_native_fault(returncode) -> str:
    """'describe_exit_code', naming the signal of a death reported as 128 plus it, too."""
    if returncode is not None and not _faulted(returncode) and native_fault(returncode):
        try:
            name = signal.Signals(returncode - 128).name
        except ValueError:
            name = "unknown signal"
        return "exit code %d: killed by signal %d (%s)" % (returncode, returncode - 128, name)
    return describe_exit_code(returncode)


# Whether the failure of a sandbox process now running is said by whoever asked
# for it, rather than logged as an error where it ends: a drawing process's
# ('cae.prepare_result_async'), whose callers each say a draw that failed in a
# sentence of their own - 'pc cae <analysis>' as a WARNING that the run has no
# model to hand back, since its findings stand (review R8 of the N re-check),
# and 'pc cae render' as its ERROR. Logged here as well, the failure was said
# three times, and an analysis whose draw was killed exited 1 where one whose
# draw a bound refused exited 0.
_FAILURE_SAID_BY_CALLER = contextvars.ContextVar("partcad_failure_said_by_caller", default=False)


@contextlib.contextmanager
def failure_said_by_caller():
    """For the sandbox processes run inside: a failure is handed back to say, and logged as an error nowhere."""
    token = _FAILURE_SAID_BY_CALLER.set(True)
    try:
        yield
    finally:
        _FAILURE_SAID_BY_CALLER.reset(token)


def failure_is_callers() -> bool:
    """Whether the failure of a sandbox process run now is its caller's to say ('failure_said_by_caller')."""
    return _FAILURE_SAID_BY_CALLER.get()


# Set while whoever runs a sandbox process runs it again if it failed for the
# moment only ('partcad_utils.net_retry').
_PASSING_FAILURE_RETRIED = contextvars.ContextVar("partcad_passing_failure_retried", default=False)


@contextlib.contextmanager
def passing_failure_retried():
    """For the sandbox processes run inside: a failure that may pass is a warning, since the caller tries again.

    An error logged fails the command, although the next attempt succeeded.
    """
    token = _PASSING_FAILURE_RETRIED.set(True)
    try:
        yield
    finally:
        _PASSING_FAILURE_RETRIED.reset(token)


def passing_failure_is_retried() -> bool:
    """Whether a process run now is run again where it failed for the moment only ('passing_failure_retried')."""
    return _PASSING_FAILURE_RETRIED.get()


def describe_termination(cmd, returncode, where=None, silent=True):
    """Why a sandbox process ended the way it did, or None if it was not killed.

    Returned as the failure a caller reports, rather than logged here: the exit
    code alone reaches the user as a number with no cause attached to it, and
    this is the cause.

    'silent' says the process wrote neither a traceback nor a line of stderr,
    which is the case that needs a guess at what happened. One that crashed
    after saying something has already said more than a guess would.
    """
    if not killed_by_signal(returncode):
        return None
    # The script, by its name: not the interpreter, its flags and the paths of
    # every file the request names, which made the line a screenful and was
    # repeated wherever the failure was quoted (review R1 of the N re-check).
    message = "The process running %s was %s." % (
        _ran(cmd.split() if isinstance(cmd, str) else cmd),
        describe_exit_code(returncode),
    )

    if not _faulted(returncode):
        # Stopped rather than crashed, so there is nothing about the sandbox
        # to suspect -- the one thing worth saying is what ends a CAD sandbox
        # from the outside, which on a model this size is almost always the
        # machine running out of memory.
        if returncode == -getattr(signal, "SIGKILL", -1):
            message += (
                " Nothing in the sandbox chose this: something outside it ended the process,"
                " which on a large model is usually the out-of-memory killer."
            )
        return message

    if silent:
        message += (
            " A sandbox that dies like this without saying anything crashed inside a native"
            " library: either a fault in the CAD kernel on the geometry it was given, or two"
            " incompatible native builds%s - mismatched cadquery-ocp versions above all."
            % (" in the sandbox at %s" % where if where else "")
        )
    return message
