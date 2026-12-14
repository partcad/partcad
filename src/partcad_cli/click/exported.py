#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Writing what an export of a record answered with: `pc cae export` and `pc qual sim export`.

The daemon may be on another machine, so it sends a file's bytes and the name it
is to be written under, and no path of its own (specification 20 of
docs/design/export-and-render.md): this process writes them, under `-O` or the
current directory. It trusts nothing it is told. Every destination is composed
here, out of the run's stem and the type this command asked for, and held to
the export's own place - '<stem>.<type>' for one file, the directory
'<stem>.<type>/' for several or for a directory - by
`partcad_utils.exported_names`, which the daemon holds itself to as well. A name
that is absolute, empty, '.', has a '..' part, a drive, a NUL or any other
control character is refused, and so are a name given twice, a file without its
content and content that is no bytes: all of them before anything is written.
The export's own directory is the export's, and is replaced whole, so that what
is on disk afterwards is what the run kept and nothing a run before it did.

An export judges nothing, so a finding is no failure of it; a run that could not
be made is, since what was asked for is then missing. The daemon names those
under `failed`, and the command writes what the other runs kept and exits 1.
"""

import binascii
import os
import secrets
import shutil
import stat
import unicodedata

import rich_click as click

from partcad_utils import exported_names, framing

# How many runs that could not be made are named in the one line that says so,
# and how much of each.
_SHOWN_FAILED = 5
_FAILED_LENGTH = 200


def kind_option_check(_ctx, _param, value):
    """A click callback refusing a '-t' that is no type's name, before anything is asked of the daemon."""
    if value is None:
        return value
    reason = exported_names.kind_problem(value)
    if reason is not None:
        raise click.BadParameter("%r is no type of a kept file: %s" % (value, reason))
    return value


def _refuse(message, *args):
    raise click.ClickException("The daemon's answer was not written: " + (message % args))


def _key(name):
    # Two names one file system takes for one file are one name here.
    return os.path.normcase(name).replace(os.sep, "/")


def _plan(result, kind) -> tuple:
    """'(places, files)': the export directories to replace, and every '(destination, bytes)', checked as a whole."""
    reason = exported_names.kind_problem(kind)
    if reason is not None:
        _refuse("%r is no type of a kept file: %s", kind, reason)
    exports = (result or {}).get("exports") or []
    if not isinstance(exports, list):
        _refuse("'exports' is not a list")
    places, files, seen = [], [], {}
    for export in exports:
        if not isinstance(export, dict):
            _refuse("a run is %s, not a mapping", type(export).__name__)
        stem = export.get("stem")
        reason = exported_names.problem(stem)
        if reason is not None:
            _refuse("it named a run %r, which is no name a file is written under: %s", stem, reason)
        whole = export.get("whole")
        if not isinstance(whole, bool):
            _refuse("it did not say how the run %r is written", stem)
        entries = export.get("files")
        if not isinstance(entries, list) or (not whole and len(entries) != 1):
            _refuse("the run %r does not hold %s", stem, "a list of files" if whole else "one file")
        model = export.get("model")
        if whole:
            place = exported_names.place(stem, kind)
            if seen.get(_key(place)) == "file":
                _refuse("it named '%s' both as a file and as a directory", place)
            if _key(place) in seen:
                _refuse("it named the run %r twice", stem)
            seen[_key(place)] = "place"
            places.append(place)
        for entry in entries:
            if not isinstance(entry, dict):
                _refuse("a file of %r is %s, not a mapping", stem, type(entry).__name__)
            name = entry.get("name")
            reason = exported_names.problem(name, one_part=not whole)
            if reason is not None:
                _refuse("it named a file of %r %r, which is no name a file is written under: %s", stem, name, reason)
            if entry.get("content") is None:
                _refuse("it sent '%s' of %r without its content", name, stem)
            try:
                data = framing.as_bytes(entry["content"], strict=True)
            except (binascii.Error, ValueError, TypeError) as e:
                _refuse("it sent '%s' of %r as no bytes it could be: %s", name, stem, e)
            if whole:
                destination = exported_names.whole(stem, kind, name)
            else:
                destination = exported_names.single(stem, kind, name, avoid=model if isinstance(model, str) else None)
            if seen.get(_key(destination)) == "place":
                _refuse("it named '%s' both as a file and as a directory", destination)
            if _key(destination) in seen:
                _refuse("it named '%s' twice", destination)
            seen[_key(destination)] = "file"
            files.append((destination, data))
    # A file inside another file, or where another run's directory goes.
    for destination, _data in files:
        parts = destination.split(exported_names.SEPARATOR)
        for end in range(1, len(parts)):
            above = exported_names.SEPARATOR.join(parts[:end])
            if seen.get(_key(above)) == "file":
                _refuse("it named '%s' inside the file '%s'", destination, above)
    return places, files


def _path(root, name):
    return os.path.join(root, *name.split(exported_names.SEPARATOR))


def _clear(path):
    """Remove whatever is at 'path' - a directory, a file, a link (never followed) - so that the export is all it holds."""
    try:
        status = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(status.st_mode):
        shutil.rmtree(path)
    else:
        os.unlink(path)


def _write(path, data, fresh):
    """Write 'data' as 'path': created anew in a directory just made ('fresh'), or put in place of what is there."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    if fresh:
        with os.fdopen(os.open(path, flags, 0o666), "wb") as f:
            f.write(data)
        return
    if os.path.isdir(path) and not os.path.islink(path):
        raise click.ClickException("%s is a directory, and the export writes a file there" % path)
    # Beside it and renamed over it: a link there is replaced, not written through.
    staged = os.path.join(
        os.path.dirname(path), ".%s.%s.partcad-export" % (os.path.basename(path), secrets.token_hex(4))
    )
    try:
        with os.fdopen(os.open(staged, flags, 0o666), "wb") as f:
            f.write(data)
        os.replace(staged, path)
    finally:
        if os.path.lexists(staged):
            os.unlink(staged)


def write_files(result, kind, output_dir=None) -> list:
    """Write every file 'result' carries for the type 'kind' under 'output_dir' (the current directory): the paths written."""
    root = os.path.abspath(output_dir or os.getcwd())
    places, files = _plan(result, kind)
    in_place = tuple(_key(place) + "/" for place in places)
    written = []
    try:
        for place in places:
            _clear(_path(root, place))
        for destination, data in files:
            path = _path(root, destination)
            _write(path, data, fresh=_key(destination).startswith(in_place))
            written.append(path)
            # To stderr, as every other file a command writes is said.
            click.echo("Wrote %s" % path, err=True)
    except OSError as e:
        raise click.ClickException("Writing the export failed: %s" % e) from e
    # A run that could not be made is no finding, which an export does not judge,
    # but an answer that is missing: the others are written, and the command fails.
    failed = [str(label) for label in (result or {}).get("failed") or []]
    if failed:
        shown = failed[:_SHOWN_FAILED]
        raise click.ClickException(
            "%d run(s) could not be exported, the log above says why: %s%s"
            % (
                len(failed),
                "; ".join(_bounded(label) for label in shown),
                " and %d more" % (len(failed) - len(shown)) if len(failed) > len(shown) else "",
            )
        )
    return written


def _bounded(label):
    """One line of at most _FAILED_LENGTH characters: a label is the daemon's, and a newline in it would forge a line."""
    line = " ".join("".join(" " if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") else c for c in label).split())
    return line if len(line) <= _FAILED_LENGTH else line[: _FAILED_LENGTH - 3] + "..."
