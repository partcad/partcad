#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Whether output may carry ANSI escape codes, and taking them out where it may not.

``pc --no-ansi`` promises plain text: scripts, CI jobs and AI agents parse what
it prints. ``NO_COLOR`` (https://no-color.org) asks the same of every program
that honours it, and PartCAD treats it as ``--no-ansi``: the renderer that draws
progress bars is a renderer of colour and cursor movement, and has no plain
mode of its own short of the one ``--no-ansi`` selects.
"""

import os
import re
from typing import Mapping, Optional

# CSI sequences (colours, cursor movement, '\x1b[?7l'); the control strings --
# OSC (titles, hyperlinks), DCS, SOS, PM and APC -- whole, up to the BEL or ST
# that ends them, so that their payload goes too; and every other escape: any
# intermediate bytes and one final byte -- 'ESC ( B' (what 'tput sgr0' writes),
# 'ESC 7'/'ESC 8' (save and restore the cursor), 'ESC M'.
ESCAPE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|[\]PX^_][^\x07\x1b]*(?:\x07|\x1b\\)|[ -/]*[0-~])")

_TRUE = {"1", "true", "t", "yes", "y", "on"}


def strip(text: str) -> str:
    """``text`` without its ANSI escape sequences, and without any ESC at all.

    What 'ESCAPE' does not recognise as a sequence -- an ESC at the end of a
    message cut short, an ESC before a newline -- loses its ESC all the same:
    the promise is plain text, not well-formed sequences taken out.
    """
    return ESCAPE.sub("", text).replace("\x1b", "") if "\x1b" in text else text


def no_color_requested(environ: Optional[Mapping[str, str]] = None) -> bool:
    """Whether ``NO_COLOR`` is set to a non-empty value, which is all the convention asks."""
    environ = os.environ if environ is None else environ
    return bool(environ.get("NO_COLOR", ""))


def plain_requested(environ: Optional[Mapping[str, str]] = None) -> bool:
    """Whether the environment alone asks for plain output: ``NO_COLOR``, or ``PC_NO_ANSI`` set true.

    ``PC_NO_ANSI`` is the variable click reads for ``--no-ansi`` (the CLI's
    ``auto_envvar_prefix`` is ``PC``), read here with click's own spelling of true.
    """
    environ = os.environ if environ is None else environ
    return no_color_requested(environ) or environ.get("PC_NO_ANSI", "").strip().lower() in _TRUE
