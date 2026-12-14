#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How a file an export hands out is named: by the daemon that names it, and by the client that writes it.

`pc cae export` and `pc qual sim export` are answered with bytes and names, never
with a path (specification 20 of docs/design/export-and-render.md): the daemon
may be on another machine, and what it names is what the client writes. So the
client trusts nothing it is told. It composes every destination itself, out of
the run's stem and the type it asked for, and holds it to the export's own
place - '<stem>.<type>' for one file, the directory '<stem>.<type>/' for
several - and a name that could lead anywhere else, or forge a line of what the
command prints, is refused before anything is written. The daemon holds itself
to the same rule before it answers, so that a record whose implementation
named something it should not have is said there, where the log is.

Both ends read this module, because a rule with a copy per side is a rule whose
copies disagree about which file is safe to write.

A name is '/'-separated, on every platform, and relative. Each of its parts is a
name a file may have on every file system PartCAD runs on: not empty, not '.'
or '..', with no '\\' or ':' (a separator and a drive, or an alternate stream,
on Windows), no control character and no line or format separator (a newline
in a name would forge a "Wrote" line), not ending in '.' or ' ' (Windows drops
both, so two names would be one file), and none of the device names Windows
reserves ('nul.inp' is the null device there).
"""

import os
import unicodedata
from typing import Optional

SEPARATOR = "/"

# What Windows takes as a device whatever the extension: 'con.txt' is the console.
_RESERVED = frozenset(
    ["con", "prn", "aux", "nul"] + ["com%d" % n for n in range(1, 10)] + ["lpt%d" % n for n in range(1, 10)]
)
# Control characters, invisible format characters (a right-to-left override
# reorders what a terminal shows), and the line and paragraph separators.
_REFUSED_CATEGORIES = frozenset(["Cc", "Cf", "Zl", "Zp"])


def part_problem(part) -> Optional[str]:
    """What is wrong with 'part' as one part of a name, or None for nothing."""
    if not isinstance(part, str):
        return "it is not text"
    if not part:
        return "it has an empty part"
    if part in (".", ".."):
        return "it has a '%s' part" % part
    for character in part:
        if character in "\\:":
            return "it holds a '%s'" % character
        if unicodedata.category(character) in _REFUSED_CATEGORIES:
            return "it holds the control character U+%04X" % ord(character)
    if part[-1] in ". ":
        return "a part of it ends in %r" % part[-1]
    if part.split(".", 1)[0].lower() in _RESERVED:
        return "'%s' is a device on Windows" % part
    return None


def problem(name, one_part: bool = False) -> Optional[str]:
    """What is wrong with 'name' as a relative name ('one_part': a single part, no '/'), or None for nothing."""
    if not isinstance(name, str):
        return "it is not text"
    if not name:
        return "it is empty"
    if name.startswith(SEPARATOR) or os.path.isabs(name):
        return "it is absolute"
    parts = name.split(SEPARATOR)
    if one_part and len(parts) > 1:
        return "it holds a '/'"
    for part in parts:
        reason = part_problem(part)
        if reason is not None:
            return reason
    return None


def kind_problem(kind) -> Optional[str]:
    """What is wrong with 'kind' as the type of a kept file ('inp', 'case'), or None for nothing."""
    return problem(kind, one_part=True)


def single(stem: str, kind: str, name: str, avoid: Optional[str] = None) -> str:
    """What one file kept as 'kind' and called 'name' is written as, beside the run's other files.

    '<stem>.<kind>' where the file's extension is the type - 'job.inp' kept as
    'inp' is 'bracket.fea.loaded.inp' - and '<stem>.<kind>.<extension>' where it
    is another ('-t x' of 'job.inp' is 'bracket.fea.loaded.x.inp'), so that two
    types sharing an extension are two files. Never 'avoid', the name of the
    model the run writes beside the package: a kept '.glb' is not the model.
    """
    extension = name.rsplit(".", 1)[1] if "." in name.lstrip(".") else ""
    composed = "%s.%s" % (stem, kind)
    if extension and extension != kind:
        composed = "%s.%s" % (composed, extension)
    if avoid is not None and composed == avoid:
        composed = "%s.%s.%s" % (stem, kind, extension or kind)
    return composed


def whole(stem: str, kind: str, name: str) -> str:
    """What a file 'name' of several kept as 'kind', or of a directory kept whole, is written as: under '<stem>.<kind>/'."""
    return "%s.%s%s%s" % (stem, kind, SEPARATOR, name)


def place(stem: str, kind: str) -> str:
    """The directory an export of several files, or of a directory, is: the export's own, replaced whole."""
    return "%s.%s" % (stem, kind)
