#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which PartCAD a package's 'partcad:' requirement is checked against.

A package says which PartCAD it needs with 'partcad:', a version specifier like a
line of 'requirements.txt': 'partcad: ">=0.10.23"' is 0.10.23 *or later*, which is
the form to write. An installed PartCAD checks it against its own version, and so
does a PartCAD running from a source checkout that is exactly a release.

A source checkout with changes in it is not that release, though: it is the next
one, being made. A package written for a feature on such a branch says the
release that feature will ship in -- 'partcad: ">=N"', N being the version the
bump after the merge writes -- and the checkout still says N's predecessor until
that bump runs, so it refused the very package it was built for. So when PartCAD
runs from a git checkout that has files modified locally, or commits after the one
that wrote its version, a package's requirement is checked against the *next*
patch release instead. That is the release those changes are on their way to
unless they are a '[FEATURE]' or '[MAJOR]' one, which move the minor or major
number; a package written for one of those is still tried with its requirement
relaxed by hand.

What changes is only what a package is checked against -- here and in what a
'partcad.yaml' template is rendered with ('partcad_version_at_least()'). The
version PartCAD reports ('pc version', '__version__') is the one in its sources,
and a daemon and its client still compare that one.
"""

import functools
import os
import subprocess
import typing

from . import __version__
from . import logging as pc_logging
from .config_template import version_components
from .utils import is_editable_install

# Long enough for a cold checkout on a slow disk; short enough that a git that
# hangs (a credential prompt, a lock) costs a moment once rather than a stall.
GIT_TIMEOUT_SECONDS = 10


def next_release(version: str) -> str:
    """The patch release after 'version': '0.10.72' -> '0.10.73'."""
    major, minor, build = version_components(version)
    return "%d.%d.%d" % (major, minor, build + 1)


def _git(cwd: str, *args: str) -> typing.Optional[str]:
    """What 'git <args>' prints in 'cwd', or None when it cannot say."""
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            # Git prints UTF-8 (a hash, a path); a byte it is not is no reason to fail.
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        # No git on this machine, or one that did not answer in time: nothing
        # to tell the checkout from a release by, so it is taken for one.
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout


def source_changes(version_file: str, version: str) -> typing.Optional[str]:
    """Why the git checkout holding 'version_file' is past release 'version', or None.

    'version_file' is the file whose '__version__ = "<version>"' line the version
    bump writes. Past the release means files modified locally (what 'git
    status' lists, untracked ones included), or commits after the one that
    wrote that line. None when the file is in no git checkout, when git cannot
    tell, or when the checkout is exactly that release.
    """
    directory = os.path.dirname(os.path.abspath(version_file))
    top = _git(directory, "rev-parse", "--show-toplevel")
    if not top or not top.strip():
        return None
    top = top.strip()
    # Untracked files spelled out: 'status.showUntrackedFiles=no' would hide a
    # new source file, and a checkout holding one is not the release either.
    status = _git(top, "status", "--porcelain", "--untracked-files=normal")
    if status is None:
        return None
    if status.strip():
        return "files modified locally"
    marker = '__version__ = "%s"' % version
    relative = os.path.relpath(os.path.abspath(version_file), top)
    written = _git(top, "log", "-1", "--format=%H", "-S", marker, "--", relative)
    if not written or not written.strip():
        # A shallow clone that does not reach the bump, or a file that never
        # said this version: nothing to count commits from.
        return None
    ahead = _git(top, "rev-list", "--count", "%s..HEAD" % written.strip())
    try:
        count = int((ahead or "0").strip())
    except ValueError:
        return None
    if count > 0:
        return "%d commit%s after the one that set %s" % (count, "" if count == 1 else "s", version)
    return None


def compatibility_version_of(version: str, version_file: str, editable: bool) -> str:
    """'version' as a package's requirement is checked against it, for a PartCAD whose sources are at 'version_file'."""
    if not editable:
        return version
    reason = source_changes(version_file, version)
    if reason is None:
        return version
    return next_release(version)


@functools.cache
def checkout_changes() -> typing.Optional[str]:
    """Why this PartCAD's own source checkout is past its release, or None; asked of git once per process.

    None for an installed PartCAD (a wheel or a bundle) and for a checkout that
    is exactly its release. The answer is about the files, not about a version,
    so a caller may hand 'compatibility_version' whichever version it reads.
    """
    import partcad_utils

    if not is_editable_install(partcad_utils):
        return None
    version_file = os.path.join(os.path.dirname(os.path.abspath(partcad_utils.__file__)), "__init__.py")
    reason = source_changes(version_file, __version__)
    if reason is not None:
        pc_logging.debug(
            "PartCAD %s runs from a source checkout with %s: packages are checked against %s"
            % (__version__, reason, next_release(__version__))
        )
    else:
        pc_logging.debug(
            "PartCAD %s runs from a source checkout that git reports no changes in, or that git could not read: "
            "packages are checked against %s" % (__version__, __version__)
        )
    return reason


def compatibility_version(version: str) -> str:
    """The version a package's 'partcad:' is checked against, for this PartCAD at 'version'.

    'version' itself, unless this PartCAD runs from a source checkout with
    changes in it ('checkout_changes'): then the next patch release.
    """
    if checkout_changes() is None:
        return version
    return next_release(version)
