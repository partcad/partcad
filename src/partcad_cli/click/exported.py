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
or as a file: the new export is staged whole first, and only then is what is
there cleared and the new one put in its place, so that an export that cannot
be written leaves the one before it as it was. What an earlier export of the
type left at '<stem>.<type>' goes, in either form; a '<stem>.<type>.<ext>' it
left as one file - or a file of the user's by that name - is not removed, since
it may be the user's, and is said at INFO as left beside the new one. A run
that hands out nothing removes nothing.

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
from typing import NoReturn, TypeGuard

import rich_click as click

from partcad_utils import exported_names, framing
from partcad_utils import logging as pc_logging
from partcad_utils import no_follow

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


def _refuse(message, *args) -> NoReturn:
    raise click.ClickException("The daemon's answer was not written: " + (message % args))


def _refuse_writing(message, *args) -> NoReturn:
    raise click.ClickException("The export was not written: " + (message % args))


def _key(name):
    """What a file system may take 'name' for: one file whatever its case or its Unicode form, on every platform.

    macOS and Windows take 'Job.inp' and 'job.inp' for one file, and macOS 'é'
    composed and decomposed: two names one of them takes for one file are one
    name here wherever this runs, so that an answer is refused or written alike
    everywhere.
    """
    return exported_names.key(name)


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
        # Text: anything else is a problem.
        assert isinstance(stem, str)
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
            assert isinstance(name, str)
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


# How many bytes of a name its staged name keeps: a file name is at most 255
# bytes, and the staged one adds a leading '.', a '.', eight hex digits and
# '.partcad-export' to it. Bytes, not characters: a name of 80 euro signs is 240
# bytes and legal, and cut by characters its staged name was not.
_STAGED_SUFFIX = ".partcad-export"
_STAGED_KEEPS = exported_names.PART_BYTES - len(".") - len(".") - 8 - len(_STAGED_SUFFIX)


def _staged_name(name):
    """The hidden name 'name' is written under before it is put in place, within a name's 255 bytes."""
    kept = name.encode("utf-8")[:_STAGED_KEEPS].decode("utf-8", "ignore")
    return ".%s.%s%s" % (kept, secrets.token_hex(4), _STAGED_SUFFIX)


def _rename(root, parent, source, target):
    """Rename 'source' to 'target' within the directory 'parent' below '-O', replacing what is there, through no link."""
    at = root.directory(parent)
    if isinstance(at, str):
        os.replace(os.path.join(at, source), os.path.join(at, target))
        return
    try:
        os.replace(source, target, src_dir_fd=at, dst_dir_fd=at)
    finally:
        os.close(at)


def _left_beside(root_path, places, files):
    """What an earlier single-file export of a type left beside this one: '<place>.<ext>' files that are not this export's.

    Not removed - '<stem>.<type>.<ext>' may as well be the user's own file - but
    said, so that nobody takes it for this export's.
    """
    written = {_key(destination) for destination, _data in files}
    left = []
    for place in places:
        parent = os.path.dirname(_path(root_path, place))
        prefix = os.path.basename(_path(root_path, place)) + "."
        try:
            names = sorted(os.listdir(parent))
        except OSError:
            continue
        for name in names:
            if not name.startswith(prefix) or name.endswith(_STAGED_SUFFIX):
                continue
            relative = exported_names.SEPARATOR.join(place.split(exported_names.SEPARATOR)[:-1] + [name])
            if _key(relative) not in written:
                left.append(os.path.join(parent, name))
    return left


def _write(root, destination, data, fresh):
    """Write 'data' as 'destination' below '-O': created anew in a directory just made ('fresh'), or put in place of what is there.

    Beside it and renamed over it: a link there is replaced, not written through.
    """
    parts = destination.split(exported_names.SEPARATOR)
    at = root.directory(parts[:-1])
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | no_follow.NOFOLLOW | no_follow.BINARY
    name = parts[-1]
    staged = name if fresh else _staged_name(name)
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


class Growing:
    """A video the daemon draws beside its run, written here as it grows ('partcad_utils.feed.VIDEO_EVENT').

    Each piece it grew by comes on the request's notification stream, with where
    it goes in the file; it is written there as it comes, through no link, under
    the name the answer will carry it under - so the file grows while the run
    goes on. A piece may go back over what came before it: the muxer rewrote
    that part (a cluster's size, the header and the index once the file is
    closed), and the daemon sends it again where it was. The end of the feed
    comes last, with how large the file came to ('video_size'), and the file is
    cut to that: what is here is then the video the daemon closed, byte for
    byte - whether the run finished, failed, or was stopped halfway. A piece
    past the end of what came is a piece lost, and nothing more is written of
    that file. The answer, where there is one, writes it whole over what grew
    besides ('write_renders').
    """

    # What 'pc qual sim render' says after a first Ctrl-C while a video grows here, and then waits for.
    CLOSING = (
        "Stopped: the video of what ran is being closed, so that it says how long it is. "
        "Ctrl-C again to leave it as it is."
    )

    def __init__(self, output_dir=None):
        self.root = os.path.abspath(output_dir or os.getcwd())
        self.files = {}
        self.ended = set()

    def closing(self):
        """What to wait for after a first Ctrl-C: 'CLOSING' while a video grows here and its end has not come, else None.

        Review G2 of the D re-check: 'pc' left the moment it was stopped, and the
        video it had grown said no length and had no index.
        """
        growing = any(found and name not in self.ended for name, found in self.files.items())
        return self.CLOSING if growing else None

    @staticmethod
    def _name(name) -> TypeGuard[str]:
        return (
            isinstance(name, str)
            and bool(name)
            and name == os.path.basename(name)
            and not name.startswith(".")
            and "\\" not in name
            and len(name.encode("utf-8")) <= 255
        )

    def event(self, method, params) -> None:
        from partcad_utils import feed

        if method != "log" or not isinstance(params, dict):
            return
        if params.get("kind") == feed.END_EVENT:
            self._ended(params)
            return
        if params.get("kind") != feed.VIDEO_EVENT:
            return
        name = params.get("name")
        offset = params.get("offset")
        if not self._name(name) or isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return
        try:
            data = framing.as_bytes(params.get("data"), strict=True)
        except (TypeError, ValueError):
            return
        if data is None:
            return
        found = self.files.get(name)
        if found is None:
            if offset != 0:
                return
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
            try:
                handle = os.open(os.path.join(self.root, name), flags, 0o666)
            except OSError:
                self.files[name] = False
                return
            found = self.files[name] = [handle, 0]
        if found is False or offset > found[1]:
            if found:
                os.close(found[0])
            self.files[name] = False
            return
        try:
            os.lseek(found[0], offset, os.SEEK_SET)
            os.write(found[0], data)
            found[1] = max(found[1], offset + len(data))
        except OSError:
            os.close(found[0])
            self.files[name] = False

    def _ended(self, params) -> None:
        name, size = params.get("name"), params.get("video_size")
        if not self._name(name) or isinstance(size, bool) or not isinstance(size, int) or size < 0:
            return
        self.ended.add(name)
        found = self.files.get(name)
        if not found:
            return
        try:
            if size < found[1]:
                os.ftruncate(found[0], size)
                found[1] = size
        except OSError:
            os.close(found[0])
            self.files[name] = False

    def close(self) -> None:
        for found in self.files.values():
            if found:
                os.close(found[0])
        self.files = {}


def write_renders(result, output_dir=None) -> list:
    """Write every picture or video a render of a record answered with, as '<stem>.<extension>': the paths written.

    A render's answer is an export's (one entry per run, its stem and its
    file's bytes - see 'cae.render' and 'qual.sim.render'), written by the same
    hands: staged, then put where it goes, through no link.
    """
    extension = result.get("extension") if isinstance(result, dict) else None
    if not extension:
        failed = [str(label) for label in (result or {}).get("failed") or []] if isinstance(result, dict) else []
        if failed:
            raise click.ClickException(
                "%d run(s) could not be rendered, the log above says why: %s"
                % (len(failed), "; ".join(_bounded(label) for label in failed[:_SHOWN_FAILED]))
            )
        return []
    return write_files(result, extension, output_dir, what="rendered")


def write_files(result, kind, output_dir=None, what="exported") -> list:
    """Write every file 'result' carries for the type 'kind' under 'output_dir' (the current directory): the paths written.

    All of it is staged first - a run's directory as a hidden directory beside
    where it goes, a single file as a hidden file beside its own - and only
    then is what an earlier export of the type left cleared and the staged
    put in its place: an export that cannot be written whole leaves the one
    before it as it was, rather than cleared and half replaced.
    """
    root_path = os.path.abspath(output_dir or os.getcwd())
    places, files = _plan(result, kind)
    sep = exported_names.SEPARATOR
    whole = {}
    staged_files = []
    written = []
    try:
        _survey(root_path, places, files)
        root = _Root(root_path)
        try:
            try:
                for destination, data in files:
                    parts = destination.split(sep)
                    place = next(
                        (p for p in places if _key(destination).startswith(_key(p) + sep)),
                        None,
                    )
                    if place is not None:
                        place_parts = place.split(sep)
                        if place not in whole:
                            whole[place] = _staged_name(place_parts[-1])
                        inside = parts[len(place_parts) :]
                        _write(root, sep.join(place_parts[:-1] + [whole[place]] + inside), data, fresh=True)
                    else:
                        staged = _staged_name(parts[-1])
                        _write(root, sep.join(parts[:-1] + [staged]), data, fresh=True)
                        staged_files.append((parts[:-1], staged, parts[-1]))
            except BaseException:
                for place, staged in whole.items():
                    _clear(root, sep.join(place.split(sep)[:-1] + [staged]))
                for parent, staged, _name in staged_files:
                    _clear(root, sep.join(parent + [staged]))
                raise
            # Everything is staged: now what the earlier export left goes, and
            # the new one is put where it goes - a link there replaced, never
            # written through.
            for place in places:
                _clear(root, place)
            for place, staged in whole.items():
                place_parts = place.split(sep)
                _rename(root, place_parts[:-1], staged, place_parts[-1])
            for parent, staged, name in staged_files:
                _rename(root, parent, staged, name)
            for destination, _data in files:
                path = _path(root_path, destination)
                written.append(path)
                # To stderr, as every other file a command writes is said.
                click.echo("Wrote %s" % path, err=True)
        finally:
            root.close()
    except OSError as e:
        raise click.ClickException("Writing the export failed: %s" % e) from e
    for path in _left_beside(root_path, places, files):
        pc_logging.info(
            "%s was left beside it: an earlier export of '%s' as one file, or a file of yours - not this export's"
            % (path, kind)
        )
    # A run that could not be made is no finding, which an export does not judge,
    # but an answer that is missing: the others are written, and the command fails.
    failed = [str(label) for label in result.get("failed") or []] if isinstance(result, dict) else []
    if failed:
        shown = failed[:_SHOWN_FAILED]
        raise click.ClickException(
            "%d run(s) could not be %s, the log above says why: %s%s"
            % (
                len(failed),
                what,
                "; ".join(_bounded(label) for label in shown),
                " and %d more" % (len(failed) - len(shown)) if len(failed) > len(shown) else "",
            )
        )
    return written


def _bounded(label):
    """One line of at most _FAILED_LENGTH characters: a label is the daemon's, and a newline in it would forge a line."""
    line = " ".join("".join(" " if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") else c for c in label).split())
    return line if len(line) <= _FAILED_LENGTH else line[: _FAILED_LENGTH - 3] + "..."
