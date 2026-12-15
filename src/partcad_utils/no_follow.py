#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Reaching a file below a directory without following a link at any step: the daemon in a record, a client in `-O`.

Both ends of an export write and read where somebody else could have put a link.
The daemon reads a record that code it does not trust wrote (`partcad.records`);
`pc cae export` writes, under `-O`, names the daemon sent, among directories that
are the user's (`partcad_cli.click.exported`). Either one following a link would
write onto, read or remove a file of this machine's that nobody named. So a name
is reached one part at a time, each opened relative to the directory before it
with `O_NOFOLLOW` (`open_directory_at`), and a directory is removed the same way
(`remove_tree_at`). It is here because both ends do it, and a copy per end is a
copy that stops refusing.

Where there is no `dir_fd` - Windows - there is nothing to open a part relative
to, and a caller checks each part with `os.lstat` and then uses the path: a
process racing it can get between the two. That is a known limit, there alone.
"""

import os
import stat

NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
DIRECTORY = getattr(os, "O_DIRECTORY", 0)
NONBLOCK = getattr(os, "O_NONBLOCK", 0)
BINARY = getattr(os, "O_BINARY", 0)
# Whether a name can be opened one part at a time, each relative to the
# directory before it, refusing a link at every step: everywhere but Windows.
BY_DIRECTORY = bool(
    NOFOLLOW
    and DIRECTORY
    and os.open in os.supports_dir_fd
    and os.mkdir in os.supports_dir_fd
    and os.unlink in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
)
# FILE_ATTRIBUTE_REPARSE_POINT: a link or a junction, on Windows.
_REPARSE_POINT = 0x400


def is_link(status) -> bool:
    """Whether 'status' - as 'os.lstat' gives it - is a link, or on Windows a junction."""
    return stat.S_ISLNK(status.st_mode) or bool(getattr(status, "st_file_attributes", 0) & _REPARSE_POINT)


def open_directory_at(at, name) -> int:
    """The directory 'name' below the directory descriptor 'at', opened through no link; OSError where it is none."""
    return os.open(name, os.O_RDONLY | DIRECTORY | NOFOLLOW, dir_fd=at)


def remove_tree_at(at, name) -> None:
    """Remove 'name' - a directory and all it holds - below the directory descriptor 'at', following no link.

    A link inside it is removed as the link it is. What cannot be removed is
    an error; what went away meanwhile is not.
    """
    try:
        below = open_directory_at(at, name)
    except FileNotFoundError:
        return
    try:
        for entry in os.listdir(below):
            try:
                status = os.stat(entry, dir_fd=below, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISDIR(status.st_mode):
                remove_tree_at(below, entry)
            else:
                try:
                    os.unlink(entry, dir_fd=below)
                except FileNotFoundError:
                    pass
    finally:
        os.close(below)
    try:
        os.rmdir(name, dir_fd=at)
    except FileNotFoundError:
        pass


def remove_at(at, name) -> None:
    """Remove whatever 'name' is below the directory descriptor 'at' - a directory, a file, a link (never followed)."""
    try:
        status = os.stat(name, dir_fd=at, follow_symlinks=False)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(status.st_mode):
        remove_tree_at(at, name)
    else:
        try:
            os.unlink(name, dir_fd=at)
        except FileNotFoundError:
            pass
