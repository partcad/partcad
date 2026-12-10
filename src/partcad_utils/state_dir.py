#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The internal state directory: which one applies, why, and setting the default.

Where PartCAD keeps what grows -- sandboxes, git and tar clones, the file cache,
the Build vs Buy choices, and its daemons (`partcad_utils.workspace`). Which one
applies is, in order:

1. ``--internal-state-dir`` on the command line -- which is also how the editor
   extension and the FreeCAD addon pass a setting of their own;
2. ``PC_INTERNAL_STATE_DIR``;
3. ``internalStateDir`` in the configuration file, which the installers and
   ``pc system set internal-state-dir`` write;
4. ``~/.partcad``.

`UserConfig` resolves that; what is here is what `pc system get|set
internal-state-dir` add to it -- saying where the answer came from, and changing
the default for every client of this user.
"""

import os
import shutil
from typing import Optional

from . import config_file
from .user_config import absolute_state_dir

KEY = "internalStateDir"
ENV = "PC_INTERNAL_STATE_DIR"

# How much free space a state directory should have, in GB (10^9 bytes): one CAD
# sandbox is a few GB on its own. The `AvailableDiskSpace` healthcheck holds the
# resolved directory to the same floor, and the installers warn below it.
MIN_FREE_GB = 5

ORIGIN_FLAG = "flag"
ORIGIN_ENV = "env"
ORIGIN_CONFIG = "config"
ORIGIN_DEFAULT = "default"


def configured() -> Optional[str]:
    """What the configuration file says, made absolute the way PartCAD reads it; None when it says nothing."""
    _, config = config_file.load()
    value = config.get(KEY) if hasattr(config, "get") else None
    if not value:
        return None
    from .user_config import UserConfig

    return absolute_state_dir(value, os.path.dirname(UserConfig.get_config_path()))


def default() -> str:
    """The state directory when nothing says otherwise."""
    from .user_config import UserConfig

    return UserConfig.get_config_dir()


def origin(flag_given: bool) -> str:
    """Where the state directory this process resolved came from: one of the ``ORIGIN_*``."""
    if flag_given:
        return ORIGIN_FLAG
    if os.environ.get(ENV):
        return ORIGIN_ENV
    if configured():
        return ORIGIN_CONFIG
    return ORIGIN_DEFAULT


def free_bytes(path: str) -> Optional[int]:
    """The free space on the filesystem ``path`` is (or would be) on; None when it cannot be told."""
    probe = os.path.abspath(path)
    while not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return None
        probe = parent
    try:
        return shutil.disk_usage(probe).free
    except OSError:
        return None


def low_on_space(free: Optional[int]) -> bool:
    return free is not None and free < MIN_FREE_GB * 1_000_000_000


def set_default(path: Optional[str]) -> str:
    """Make ``path`` the default state directory of this user, or remove the setting when None.

    Writes the configuration file, keeping the rest of it. Returns the file's
    path. Moves nothing and creates nothing: that is the caller's to decide.
    """
    yaml, config = config_file.load()
    if path is None:
        if KEY in config:
            del config[KEY]
    else:
        config[KEY] = path
    return config_file.save(yaml, config)


def shared_with_others(path: str) -> Optional[str]:
    """Why ``path`` looks like a state directory other users share, or None if it does not.

    Another user owns it, or others can write to it. Either way, emptying it
    empties theirs too, and what is written into it has to stay writable for
    them (see the `SharedStateDir` healthcheck). Not answered on Windows, where
    sharing is an ACL this does not read.
    """
    if os.name == "nt":  # pragma: no cover - exercised only on Windows
        return None
    try:
        info = os.stat(path)
    except OSError:
        return None
    if info.st_uid != os.getuid():
        return "it belongs to another user (uid %d)" % info.st_uid
    if info.st_mode & 0o022:
        return "other users can write to it (mode %o)" % (info.st_mode & 0o7777)
    return None


def remove_or_empty(directory: str) -> None:
    """Remove ``directory`` -- or, where it is not this user's to remove, everything in it.

    For what a reset removes from the top of a state directory (`git/`, `tar/`,
    the bundled conda's package cache). One other users share is sticky (see
    'Sharing a state directory' in the installation guide, and
    `partcad_utils.workspace`), so only whoever created `git/` can remove `git/`
    itself, while what is in it anyone sharing the directory can. Emptied, it is
    as reset as it would be gone.
    """
    import contextlib

    for entry in os.listdir(directory):
        path = os.path.join(directory, entry)
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.unlink(path)
    with contextlib.suppress(OSError):
        os.rmdir(directory)


def confirm_reset(path: str, yes: bool) -> None:
    """Ask before a reset empties a state directory other users share; refuse unasked where nobody can answer.

    Raises `click.Abort` or `click.UsageError`. A daemon resets without asking
    (`daemon.reset`): asking is the client's, which is where somebody is.
    """
    import sys

    import click

    reason = shared_with_others(path)
    if reason is None or yes:
        return
    message = (
        "The internal state directory %s looks shared: %s. Resetting it removes every user's cached dependencies, "
        "sandboxes and caches there." % (path, reason)
    )
    if not sys.stdin.isatty():
        raise click.UsageError(message + " Pass --yes to reset it anyway.")
    click.confirm(message + " Continue?", abort=True)
