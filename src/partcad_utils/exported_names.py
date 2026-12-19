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
on Windows) and none of the other characters Windows refuses in a name
('< > " | ? *'), no control character and no line or format separator (a
newline in a name would forge a "Wrote" line), not ending in '.' or ' '
(Windows drops both, so two names would be one file), none of the device names
Windows reserves ('nul.inp' is the null device there, and so are 'nul .inp',
'CONIN$' and 'COM\u00b9' - the list 'ntpath.isreserved' holds), and no longer
than 255 bytes of UTF-8 (what Linux and macOS allow, and no more than the 255
UTF-16 units of Windows).

The type of a kept file is a part like that, and more: letters, digits, '_', '-'
and '.' alone, as the schema of 'keeps:' says it ('KIND_PATTERN', which a test
holds to 'kind_problem'), so that what the schema refuses and what PartCAD
refuses are one answer.
"""

import re
import unicodedata
from typing import Optional

SEPARATOR = "/"

# What Windows takes as a device whatever the extension - 'con.txt' is the
# console - and whatever spaces end it before the extension: 'ntpath.isreserved'
# (Python 3.13), whose list this is, upper-cased.
_RESERVED = frozenset(
    ["CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"]
    + ["COM%s" % c for c in "123456789\u00b9\u00b2\u00b3"]
    + ["LPT%s" % c for c in "123456789\u00b9\u00b2\u00b3"]
)
# What Windows refuses in a name besides a control character.
_REFUSED_CHARACTERS = '\\:<>"|?*'
# The longest a part may be, in bytes of UTF-8.
PART_BYTES = 255
# What a type of a kept file is, as the schema of 'keeps:' writes it: one part,
# of letters, digits, '_', '-' and '.', not '.' or '..', not ending in '.', at
# most 255 of them, and no device of Windows. Copied into 'schema/partcad.json' ('keeps' and
# 'simulation-keeps'); a test holds the copies to this one.
KIND_PATTERN = (
    r"^(?!\.\.?$)(?!.*\.$)(?!.{256})"
    r"(?!(?:[cC][oO][nN]|[pP][rR][nN]|[aA][uU][xX]|[nN][uU][lL]|[cC][oO][mM][1-9]|[lL][pP][tT][1-9])(?:\.|$))"
    r"[a-zA-Z0-9_.-]+$"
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
        if character in _REFUSED_CHARACTERS:
            return "it holds a '%s'" % character
        if unicodedata.category(character) in _REFUSED_CATEGORIES:
            return "it holds the control character U+%04X" % ord(character)
    if part[-1] in ". ":
        return "a part of it ends in %r" % part[-1]
    if part.split(".", 1)[0].rstrip(" ").upper() in _RESERVED:
        return "'%s' is a device on Windows" % part
    if len(part.encode("utf-8", "surrogatepass")) > PART_BYTES:
        return "a part of it is longer than the %d bytes a file's name may be" % PART_BYTES
    return None


def _absolute(name: str) -> bool:
    """Whether 'name' is absolute on any machine a daemon or a client may be on, whichever this one is.

    Rooted ('/x', '\\x'), a drive and its root ('C:/x', 'C:\\x') or a share
    ('\\\\server\\share'). 'C:x' is not - its part holds a ':', which is said as
    that. One answer on every platform, which 'os.path.isabs' is not: the
    editor's twin of this said "it is absolute" where Linux said "it holds a
    ':'" (review T14 of stage 8 part B1).
    """
    return name.startswith((SEPARATOR, "\\")) or re.match(r"^[A-Za-z]:[\\/]", name) is not None


def key(name: str) -> str:
    """What a file system may take 'name' for: one file whatever its case or its Unicode form, on every platform.

    macOS and Windows take 'Job.inp' and 'job.inp' for one file, and macOS 'e'
    with its accent composed and decomposed: two names one of them takes for one
    file are one name here wherever this runs. Upper case and then lower, by
    Unicode's full mappings - 'STRASSE' and 'straße' are one name, as a case
    fold has them - because that is what JavaScript's 'toUpperCase' and
    'toLowerCase' do alike: the editor's twin keys names the same way, and a
    case fold of its own would be a table to keep in step.
    """
    upper = unicodedata.normalize("NFC", name).upper()
    # Twice: the capital sharp s, 'ẞ', is 'ß' in lower case and 'SS' only in
    # upper, so 'ẞ.x' came to 'ß.x' and 'ß.x' to 'ss.x' (the review of T, U7).
    return unicodedata.normalize("NFC", upper.lower().upper().lower())


def collision(names) -> Optional[str]:
    """What makes the names of one answer collide, or None: one named twice, or two one file system takes for one.

    Exactly ('job.inp' twice), but for case or Unicode form ('job.inp' and
    'Job.inp', one file on Windows and macOS), or a name that is a file and a
    directory both ('case' and 'case/system'). Refused by name before anything
    is written: written in turn, the second replaced the first, and "4 files"
    were said for three (review T10 of stage 8 part B1).
    """
    seen = {}
    for name in names:
        found = seen.get(key(name))
        if found is not None:
            if found == name:
                return "it names '%s' twice" % name
            return "it names '%s' and '%s', which are one file where case is not told apart" % (found, name)
        seen[key(name)] = name
    files = set(seen)
    for name in names:
        parts = key(name).split(SEPARATOR)
        for end in range(1, len(parts)):
            directory = SEPARATOR.join(parts[:end])
            if directory in files:
                return "it names '%s' both as a file and as a directory" % seen[directory]
    return None


def problem(name, one_part: bool = False) -> Optional[str]:
    """What is wrong with 'name' as a relative name ('one_part': a single part, no '/'), or None for nothing."""
    if not isinstance(name, str):
        return "it is not text"
    if not name:
        return "it is empty"
    if _absolute(name):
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
    """What is wrong with 'kind' as the type of a kept file ('inp', 'case'), or None for nothing: 'KIND_PATTERN'."""
    reason = problem(kind, one_part=True)
    if reason is None and not re.match(KIND_PATTERN, kind):
        return "a type is letters, digits, '_', '-' and '.' alone"
    return reason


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
