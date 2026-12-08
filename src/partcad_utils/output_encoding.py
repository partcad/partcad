#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a PartCAD process writes its standard output and error in: UTF-8 wherever nobody reads them as a terminal.

Python picks the encoding of ``sys.stdout`` and ``sys.stderr`` as it starts. A
Windows console gets UTF-8 (Python writes to one through the console's own
Unicode API), and anything else gets the locale's encoding -- UTF-8 on Linux and
macOS, but the ANSI code page on Windows: cp1252 in Western Europe and the
Americas, cp1251, cp932 and so on. So the moment ``pc``'s output went to a pipe
or a file there -- a script, a CI job, an AI agent, the editor extension -- any
character the code page lacks was a failure, and which failure depended on
where it was written:

* standard output is encoded strictly, so ``pc --help`` (whose banner is block
  and box-drawing characters) died with ``UnicodeEncodeError`` before printing
  anything, and so did every command that prints a user's data itself -- ``pc
  comment list`` with an arrow or a name in a script the code page lacks;
* the ANSI log renderer writes standard output from a thread of its own, so
  the first such log line -- a part's description, a path under a home
  directory -- killed that thread, and every line after it was lost while the
  command went on and exited 0;
* standard error escapes what it cannot encode, so ``--no-ansi`` logs and error
  messages came out with ``\\u2192`` where an arrow was.

What this does instead, for each of the two streams, is what Python's UTF-8
mode does (PEP 540), which Python 3.15 makes the default (PEP 686): a stream
that is not a terminal is written as UTF-8. That was chosen over keeping the
code page and replacing what it cannot hold, because

* UTF-8 loses nothing, where a code page turns the banner, a box, a check mark
  or a Cyrillic or Japanese name into question marks, and no setting brings
  them back;
* it is what the readers PartCAD controls ask for already -- the editor
  extension pins ``PYTHONIOENCODING=utf-8`` for every ``pc`` it runs, ``pc
  upgrade`` does for pip, CI does for behave -- and what agents and CI logs
  decode with. A code page is not even what the commonest Windows readers
  decode with: ``cmd`` and PowerShell decode a pipe with the *OEM* code page
  (cp437, cp850), not the ANSI one Python writes, so they were mismatched
  already for every character outside ASCII;
* it is the same bytes on every platform, and the same bytes on every Python:
  without it the output of one PartCAD would change on the day its interpreter
  became 3.15;
* and ASCII -- nearly everything PartCAD says -- is the same bytes in UTF-8
  and in every code page, so it changes nothing that worked.

UTF-8 mode itself is not the tool for this: it can only be turned on as the
interpreter starts (``-X utf8``, ``PYTHONUTF8``), which a console script cannot
arrange, and it changes more than the streams -- ``open()`` without an encoding
and ``locale.getpreferredencoding()`` too, which ``user_config`` reads a legacy
configuration file with.

Two cases keep the encoding they have, and write ``?`` for what it cannot hold
rather than raise:

* a terminal, because it really does decode with that encoding: a Windows
  console is UTF-8 already and is not touched at all, and nor is a UTF-8
  terminal anywhere, so what a console shows is what it always showed;
* an encoding ``PYTHONIOENCODING`` names, because that is the user saying what
  their reader decodes with (``PYTHONIOENCODING=cp437`` for a ``cmd`` pipe) --
  Python's UTF-8 mode yields to it as well. An error handler it names
  (``cp1252:strict``) is honoured too.

Only the encoding is changed, on the stream objects themselves, so every
reference taken before -- a logging handler, rich-click's console -- writes
through the new one. Standard input is left alone: what ``pc`` reads from a
pipe is decoded where it is read (``pc lint --stdin``).

Both ends call this, as they start: ``pc`` (``partcad_cli.click.loader``), and
``partcad-json-rpc``, whose standard streams are the daemon's ``daemon.log`` or,
for ``--stdio``, the very standard error of the ``pc`` that started it -- two
processes writing one stream had better agree on its encoding.
"""

import codecs
import os
import sys
from typing import Mapping, Optional, Tuple

UTF8 = "utf-8"

# The error handlers Python's UTF-8 mode gives the two streams: standard output
# carries a file name the OS handed over undecodable back out as the bytes it
# was, and standard error escapes rather than fails, as it always has.
UTF8_ERRORS = {"stdout": "surrogateescape", "stderr": "backslashreplace"}

# What a stream that keeps its encoding writes for a character it cannot hold.
REPLACE = "replace"


def _named(environ: Mapping[str, str]) -> Tuple[Optional[str], Optional[str]]:
    """The encoding and the error handler ``PYTHONIOENCODING`` names, either None where it names none.

    ``encoding[:errors]``, either part optional, as Python reads it -- and not
    read at all under ``-E``/``-I``, where Python did not read it either.
    """
    if sys.flags.ignore_environment:
        return None, None
    encoding, _, errors = (environ.get("PYTHONIOENCODING") or "").partition(":")
    return encoding.strip() or None, errors.strip() or None


def _is_utf8(encoding: str) -> bool:
    try:
        return codecs.lookup(encoding).name in ("utf-8", "utf-8-sig")
    except LookupError:
        return False


def _isatty(stream) -> bool:
    try:
        return stream.isatty()
    except (AttributeError, ValueError, OSError):
        return False


def configure_stream(stream, utf8_errors: str, environ: Optional[Mapping[str, str]] = None) -> None:
    """Make ``stream`` write UTF-8 unless a terminal or ``PYTHONIOENCODING`` decides its encoding.

    ``utf8_errors`` is the error handler it gets when it is switched to UTF-8
    (see ``UTF8_ERRORS``). A stream that is not a ``TextIOWrapper`` -- a test's
    capture, ``None`` under ``pythonw``, an embedding's own object -- is
    somebody else's to set up, and is left as it is.
    """
    environ = os.environ if environ is None else environ
    encoding = getattr(stream, "encoding", None)
    reconfigure = getattr(stream, "reconfigure", None)
    if not encoding or reconfigure is None or _is_utf8(encoding):
        return
    named_encoding, named_errors = _named(environ)
    try:
        if named_encoding or _isatty(stream):
            if not named_errors and stream.errors == "strict":
                reconfigure(errors=REPLACE)
            return
        reconfigure(encoding=UTF8, errors=named_errors or utf8_errors)
    except ValueError:
        # Not possible on this stream ('io.UnsupportedOperation' is one): it is
        # written in the encoding it has, as it would have been without this.
        pass


def configure(environ: Optional[Mapping[str, str]] = None) -> None:
    """Set up ``sys.stdout`` and ``sys.stderr`` as the module docstring says. Idempotent."""
    for name, errors in UTF8_ERRORS.items():
        configure_stream(getattr(sys, name, None), errors, environ)
