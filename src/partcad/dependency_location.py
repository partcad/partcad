#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a dependency's LOCATION is: a path, a git repository or a tarball.

The one place that question is answered -- for `pc ops deps add` (see
`Project.add_import`), and for a declaration in `partcad.yaml` that gives a
`url:` but no `type:` (`project_factory.ImportConfiguration`). It is pure
string work, so it gives one answer for one spelling on every OS: a Windows
path is a path on Linux too, where it simply will not be found.

The rules, in order:

* A URL -- a scheme followed by `://` (`https://`, `ssh://`, `git://`,
  `file://`, ...) -- is a tarball when its path ends in a suffix the tarball
  import unpacks (`TARBALL_SUFFIXES`), refused when it ends in that of another
  archive, which no import can read, and a git repository otherwise.
* A drive-letter path (`C:\\pkgs\\foo`, `C:/pkgs/foo`, `C:`) is a path, though
  it contains a `:`.
* `user@host:org/repo` and `host:org/repo` -- a `:` before the first slash, the
  spelling git itself reads as scp-like -- is a git repository.
* Anything else is a path: `../std`, `/opt/pkgs/std`, `pkgs/a:b`, `.\\std`.
"""

from __future__ import annotations

import os
import re
from typing import NamedTuple
from urllib.parse import urlsplit

#: What `project_factory_tar` unpacks: it opens the download with
#: `tarfile.open(..., mode="r:gz")`, which reads a gzip-compressed tarball and
#: nothing else. Lower case; a URL is compared without regard to case.
TARBALL_SUFFIXES = (".tar.gz", ".tgz")

#: Archives that are not one of those: a URL ending in one is refused rather
#: than handed to git, which would fail to clone it with nothing said about why.
OTHER_ARCHIVE_SUFFIXES = (
    ".tar",
    ".tar.xz",
    ".txz",
    ".tar.bz2",
    ".tbz",
    ".tbz2",
    ".tar.zst",
    ".tzst",
    ".tar.lz",
    ".tar.lzma",
    ".zip",
    ".7z",
    ".rar",
)

LOCAL = "local"
GIT = "git"
TAR = "tar"

_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_DRIVE = re.compile(r"^[A-Za-z]:([\\/]|$)")


class Location(NamedTuple):
    """A classified LOCATION: its transport (`type:`) and the key it is written under (`path` or `url`)."""

    type: str
    key: str


class UnsupportedLocation(ValueError):
    """A LOCATION no import can read."""


def _url_path(url: str) -> str:
    try:
        return urlsplit(url).path.lower()
    except ValueError:
        return url.lower()


def classify(location: str) -> Location:
    """Classify a dependency's LOCATION; raises `UnsupportedLocation` for an archive no import unpacks."""
    if _SCHEME.match(location):
        path = _url_path(location)
        if path.endswith(TARBALL_SUFFIXES):
            return Location(TAR, "url")
        if path.endswith(OTHER_ARCHIVE_SUFFIXES):
            raise UnsupportedLocation(
                "'%s' is an archive PartCAD cannot unpack: a tarball dependency has to be gzip-compressed (%s)"
                % (location, ", ".join(TARBALL_SUFFIXES))
            )
        return Location(GIT, "url")
    if _DRIVE.match(location):
        return Location(LOCAL, "path")
    head = re.split(r"[\\/]", location, maxsplit=1)[0]
    if ":" in head:
        return Location(GIT, "url")
    return Location(LOCAL, "path")


def is_tarball_url(url: str) -> bool:
    """Whether a `url:` names a tarball the tar import unpacks."""
    return _url_path(url).endswith(TARBALL_SUFFIXES)


#: What a package directory holds: `project_local.DEFAULT_CONFIG_FILENAME`,
#: repeated so that this module stays free of PartCAD's heavier imports.
PACKAGE_CONFIG_FILENAME = "partcad.yaml"

#: The configuration files `ProjectLocal` parses when a `path:` names the file
#: rather than its directory: it tests these suffixes as written, so `.yml` or
#: `.YAML` would load as an empty package.
LOCAL_CONFIG_SUFFIXES = (".yaml", ".json")


def local_package_problem(config_dir: str, path: str) -> str | None:
    """Why the local `path:` a package at `config_dir` would declare is not a package, or None when it is one.

    What importing it needs (`ProjectFactoryLocal`, `ProjectLocal`): the path,
    relative to the declaring package's directory unless it is absolute, has to
    exist, and be either a directory holding a `partcad.yaml` or that
    configuration file itself. Anything else is declared, and then every later
    command in the package fails on it.
    """
    resolved = os.path.normpath(os.path.join(config_dir, path.replace("/", os.path.sep)))
    if os.path.isdir(resolved):
        if os.path.isfile(os.path.join(resolved, PACKAGE_CONFIG_FILENAME)):
            return None
        return "'%s' is not a PartCAD package: '%s' has no '%s'" % (path, resolved, PACKAGE_CONFIG_FILENAME)
    if os.path.isfile(resolved):
        if resolved.endswith(LOCAL_CONFIG_SUFFIXES):
            return None
        return "'%s' is not a PartCAD package: '%s' is neither a directory nor a '.yaml' or '.json' configuration" % (
            path,
            resolved,
        )
    return "'%s' does not exist (looked for '%s', relative to the package's directory)" % (path, resolved)


def rel_path_problem(rel_path: str) -> str | None:
    """Why `rel_path` cannot be a `relPath:` -- a directory within the repository or archive -- or None."""
    parts = [part for part in re.split(r"[\\/]", rel_path) if part not in ("", ".")]
    # Any drive prefix, not only 'C:\\': on Windows 'C:outside' is relative to
    # the current directory of drive C, and 'os.path.join' lets it replace the
    # cache directory it is joined to.
    # The normal form too: it is what is written, and './C:/outside' is 'C:/outside' there.
    drive = re.compile(r"^[A-Za-z]:")
    if rel_path.startswith(("/", "\\")) or drive.match(rel_path) or drive.match(normal_rel_path(rel_path)):
        return "'%s' is not relative: a relPath is a directory within the repository or archive" % rel_path
    if ".." in parts:
        return "'%s' leaves the repository or archive: a relPath may not contain '..'" % rel_path
    if not parts:
        return "'%s' names no directory: leave the relPath out for the top of the repository or archive" % rel_path
    return None


def normal_rel_path(rel_path: str) -> str:
    """`rel_path` as a `relPath:` is written: `/`-separated, without `./` or a trailing `/`.

    The tar import compares it with the names of the archive's members, which
    are spelled that way, so `./examples` would select nothing at all.
    """
    return "/".join(part for part in re.split(r"[\\/]", rel_path) if part not in ("", "."))
