#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Changing the remotes in the user's configuration file, and which of them serves a workspace.

What ``pc remote add``, ``remove`` and ``use`` do. The user's file is round-tripped
(``partcad_utils.config_file``) under the lock its other writers take. A daemon of this
machine restarts when the file changes, as it does for any edit of it; ``use`` changes the
workspace's own instead, and so only the daemon of that workspace.
"""

import contextlib
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

from partcad_client.client import RemoteError
from partcad_utils import config_file, workspace_config
from partcad_utils.user_config import CONFIG_LOCK_TIMEOUT, UserConfig

from .cache import OPTIONS as CACHE_OPTIONS
from .config import SECTION, parse

# What 'pc remote use' writes into the settings of a workspace, and takes out again.
OPTIONS = ("remote", "remoteWorkspace") + CACHE_OPTIONS


@contextlib.contextmanager
def _locked():
    from filelock import FileLock

    path = UserConfig.get_config_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with FileLock(path + ".lock", timeout=CONFIG_LOCK_TIMEOUT, mode=0o600):
        yield


def _change(change: Callable[[Dict[str, Any]], None]) -> str:
    """Apply ``change`` to the 'remotes' section and write the file back; its path."""
    with _locked():
        yaml, config = config_file.load()
        section = config.get(SECTION)
        if section is None:
            section = config[SECTION] = {}
        if not isinstance(section, dict):
            raise RemoteError("'%s' in %s is not a mapping" % (SECTION, UserConfig.get_config_path()))
        change(section)
        if not section:
            del config[SECTION]
        return config_file.save(yaml, config)


def add(name: str, entry: Dict[str, Any], replace: bool = False) -> str:
    """Declare the remote ``name``, checked first."""
    parse(name, entry)

    def change(section: Dict[str, Any]) -> None:
        there = section.get(name)
        if there is not None and not replace:
            raise RemoteError("There is a remote called '%s' already; '--replace' replaces it" % name)
        section[name] = entry

    return _change(change)


def remove(name: str) -> str:
    def change(section: Dict[str, Any]) -> None:
        if name not in section:
            raise RemoteError("There is no remote called '%s'" % name)
        del section[name]

    return _change(change)


def use(
    name: Optional[str],
    root: str,
    state_dir: str,
    workspace: Optional[str] = None,
    cache: Optional[Dict[str, Any]] = None,
) -> Tuple[str, List[str]]:
    """Have the workspace at ``root`` served by ``name``, or by this machine's daemon for None.

    In the workspace's own settings and nowhere else (``partcad_utils.workspace_config``):
    the user's other workspaces are as they were. ``workspace`` is which of the server's
    this one is, and ``cache`` what it says of a server's cache (``.cache.settings``):
    with it and no ``name``, this machine builds, and looks there first. Answers the
    file, and the options written there.
    """
    values: Dict[str, Any] = dict.fromkeys(OPTIONS)
    if name is not None:
        with _locked():
            _, config = config_file.load()
        section = config.get(SECTION)
        if not isinstance(section, dict) or name not in section:
            raise RemoteError("There is no remote called '%s'; 'pc remote add' makes one" % name)
        # One that would not be used is said now, and not by every command afterwards.
        parse(name, {**section[name], "workspace": workspace} if workspace else section[name])
        values["remote"] = name
        values["remoteWorkspace"] = workspace
    values.update(cache or {})
    try:
        path = workspace_config.change(root, state_dir, values)
    except workspace_config.WorkspaceConfigError as e:
        raise RemoteError(str(e)) from e
    return path, [key for key, value in values.items() if value is not None]
