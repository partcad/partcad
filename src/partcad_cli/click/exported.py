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
control character is refused, and so are a name given twice (two names a file
system could take for one file - 'Job.inp' and 'job.inp', 'é' composed and
decomposed - are one name, on every platform), a name longer than a file's may
be, a file without its content and content that is no bytes: all of them before
anything is written. So is what writing would find in its way below '-O' - a
link or a file where a directory goes, a directory where a file goes - and
nothing below '-O' is reached through a link while it is written either
('partcad_utils.no_follow'). '<stem>.<type>' is the export's own, as a directory
or as a file, and is cleared before anything is written, so that what is on
disk afterwards is what the run kept and nothing an earlier export of that type
left, in either form. A run that hands out nothing removes nothing.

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

from partcad_utils import exported_names, framing, no_follow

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


def _refuse_writing(message, *args):
    raise click.ClickException("The export was not written: " + (message % args))


def _key(name):
    """What a file system may take 'name' for: one file whatever its case or its Unicode form, on every platform.

    macOS and Windows take 'Job.inp' and 'job.inp' for one file, and macOS 'é'
    composed and decomposed: two names one of them takes for one file are one
    name here wherever this runs, so that an answer is refused or written alike
    everywhere.
    """
    return unicodedata.normalize("NFC", name).casefold()


def _plan(result, kind) -> tuple:
    """'(places, files)': what the export clears and every '(destination, bytes)', checked as a whole.

    'places' is each run's '<stem>.<type>': the directory an export of several
    files is, and what an export of one file clears before it is written, so
    that an export of a type replaces what an earlier one of that type left in
    either form. A run that hands out no file clears nothing.
    """
    reason = exported_names.kind_problem(kind)
    if reason is not None:
        _refuse("%r is no type of a kept file: %s", kind, reason)
    if result is not None and not isinstance(result, dict):
        _refuse("it is %s, not a mapping", type(result).__name__)
    exports = (result or {}).get("exports") or []
    if not isinstance(exports, list):
        _refuse("'exports' is not a list")
    places, files, seen, runs = [], [], {}, set()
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
        if not entries:
            # Hands out nothing, so it removes nothing either.
            continue
        model = export.get("model")
        place = exported_names.place(stem, kind)
        reason = exported_names.problem(place)
        if reason is not None:
            _refuse("the run %r cannot be written as '%s': %s", stem, place, reason)
        # The model the run writes beside the package is not the export's: a
        # type named as its extension is, and nothing of the export goes there.
        is_model = isinstance(model, str) and _key(model) == _key(place)
        if whole and is_model:
            _refuse("the run %r would be written as '%s', which is its model", stem, place)
        if whole:
            if seen.get(_key(place)) == "file":
                _refuse("it named '%s' both as a file and as a directory", place)
            if _key(place) in seen:
                _refuse("it named the run %r twice", stem)
            seen[_key(place)] = "place"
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
            reason = exported_names.problem(destination)
            if reason is not None:
                _refuse("the file '%s' of %r cannot be written as '%s': %s", name, stem, destination, reason)
            if seen.get(_key(destination)) == "place":
                _refuse("it named '%s' both as a file and as a directory", destination)
            if _key(destination) in seen:
                _refuse("it named '%s' twice", destination)
            seen[_key(destination)] = "file"
            files.append((destination, data))
        if _key(place) in runs:
            _refuse("it named the run %r twice", stem)
        runs.add(_key(place))
        if not is_model:
            places.append(place)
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


def _lstat(path):
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def _survey(root, places, files) -> None:
    """Refuse, before anything is written or removed, what writing would find in its way below 'root'.

    No link is followed from 'root' (which is '-O', the user's own) to where a
    file goes: a directory on the way that is a link - or a file - is said and
    nothing is written. A file goes where there is a directory only where that
    directory is the export's own '<stem>.<type>', which it clears.
    """
    cleared = {_key(place) for place in places}
    for name in places + [destination for destination, _data in files]:
        parts = name.split(exported_names.SEPARATOR)
        for end in range(1, len(parts)):
            above = exported_names.SEPARATOR.join(parts[:end])
            if _key(above) in cleared:
                break
            status = _lstat(_path(root, above))
            if status is None:
                break
            if no_follow.is_link(status):
                _refuse_writing("%s is a link, and an export writes through no link", _path(root, above))
            if not stat.S_ISDIR(status.st_mode):
                _refuse_writing("%s is a file, and the export writes a directory there", _path(root, above))
    for destination, _data in files:
        parts = destination.split(exported_names.SEPARATOR)
        if any(_key(exported_names.SEPARATOR.join(parts[:end])) in cleared for end in range(1, len(parts) + 1)):
            continue
        status = _lstat(_path(root, destination))
        if status is not None and stat.S_ISDIR(status.st_mode) and not no_follow.is_link(status):
            _refuse_writing("%s is a directory, and the export writes a file there", _path(root, destination))


class _Root:
    """'-O', opened once, below which every part is reached through no link ('no_follow')."""

    def __init__(self, root):
        self.root = root
        self.fd = os.open(root, os.O_RDONLY | no_follow.DIRECTORY) if no_follow.BY_DIRECTORY else None

    def close(self):
        if self.fd is not None:
            os.close(self.fd)

    def directory(self, parts):
        """The directory 'parts' below '-O', made where it is missing: a descriptor (the caller closes it), or a path.

        Where there is no 'dir_fd' (Windows) each part is checked with 'lstat'
        and the path is used: a known limit, there alone ('no_follow').
        """
        if self.fd is None:
            path = self.root
            for part in parts:
                path = os.path.join(path, part)
                status = _lstat(path)
                if status is None:
                    os.mkdir(path)
                elif no_follow.is_link(status) or not stat.S_ISDIR(status.st_mode):
                    raise NotADirectoryError(20, "not a directory reached through no link", path)
            return path
        at = os.dup(self.fd)
        try:
            for part in parts:
                try:
                    os.mkdir(part, 0o777, dir_fd=at)
                except FileExistsError:
                    pass
                below = no_follow.open_directory_at(at, part)
                os.close(at)
                at = below
        except BaseException:
            os.close(at)
            raise
        return at


def _clear(root, place):
    """Remove whatever is at 'place' below '-O' - a directory, a file, a link (never followed)."""
    parts = place.split(exported_names.SEPARATOR)
    at = root.directory(parts[:-1])
    if isinstance(at, str):
        path = os.path.join(at, parts[-1])
        status = _lstat(path)
        if status is None:
            return
        if stat.S_ISDIR(status.st_mode) and not no_follow.is_link(status):
            shutil.rmtree(path)
        else:
            os.unlink(path)
        return
    try:
        no_follow.remove_at(at, parts[-1])
    finally:
        os.close(at)


def _write(root, destination, data, fresh):
    """Write 'data' as 'destination' below '-O': created anew in a directory just made ('fresh'), or put in place of what is there.

    Beside it and renamed over it: a link there is replaced, not written through.
    """
    parts = destination.split(exported_names.SEPARATOR)
    at = root.directory(parts[:-1])
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | no_follow.NOFOLLOW | no_follow.BINARY
    name = parts[-1]
    staged = name if fresh else ".%s.%s.partcad-export" % (name[:200], secrets.token_hex(4))
    if isinstance(at, str):
        target, source = os.path.join(at, name), os.path.join(at, staged)
        try:
            with os.fdopen(os.open(source, flags, 0o666), "wb") as f:
                f.write(data)
            if not fresh:
                os.replace(source, target)
        finally:
            if not fresh and os.path.lexists(source):
                os.unlink(source)
        return
    try:
        with os.fdopen(os.open(staged, flags, 0o666, dir_fd=at), "wb") as f:
            f.write(data)
        if not fresh:
            os.replace(staged, name, src_dir_fd=at, dst_dir_fd=at)
    finally:
        if not fresh:
            try:
                os.unlink(staged, dir_fd=at)
            except FileNotFoundError:
                pass
        os.close(at)


def write_files(result, kind, output_dir=None) -> list:
    """Write every file 'result' carries for the type 'kind' under 'output_dir' (the current directory): the paths written."""
    root_path = os.path.abspath(output_dir or os.getcwd())
    places, files = _plan(result, kind)
    in_place = tuple(_key(place) + exported_names.SEPARATOR for place in places)
    written = []
    try:
        _survey(root_path, places, files)
        root = _Root(root_path)
        try:
            for place in places:
                _clear(root, place)
            for destination, data in files:
                _write(root, destination, data, fresh=_key(destination).startswith(in_place))
                path = _path(root_path, destination)
                written.append(path)
                # To stderr, as every other file a command writes is said.
                click.echo("Wrote %s" % path, err=True)
        finally:
            root.close()
    except OSError as e:
        raise click.ClickException("Writing the export failed: %s" % e) from e
    # A run that could not be made is no finding, which an export does not judge,
    # but an answer that is missing: the others are written, and the command fails.
    failed = [str(label) for label in result.get("failed") or []] if isinstance(result, dict) else []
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
