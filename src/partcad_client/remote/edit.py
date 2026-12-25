#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Changing the remotes in the user's configuration file, keeping what else it says.

What ``pc remote add``, ``remove`` and ``use`` do. The file is round-tripped
(``partcad_utils.config_file``) under the lock its other writers take. A daemon of this
machine restarts when the file changes, as it does for any edit of it.
"""

import contextlib
import os
from typing import Any, Callable, Dict, List, Optional

from partcad_client.client import RemoteError
from partcad_utils import config_file
from partcad_utils.user_config import CONFIG_LOCK_TIMEOUT, UserConfig

from .config import SECTION, parse, same_directory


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
    """Declare the remote ``name``, checked first; one of that name keeps its ``roots`` where it is replaced."""
    parse(name, entry)

    def change(section: Dict[str, Any]) -> None:
        there = section.get(name)
        if there is not None and not replace:
            raise RemoteError("There is a remote called '%s' already; '--replace' replaces it" % name)
        if isinstance(there, dict) and there.get("roots") and "roots" not in entry:
            entry["roots"] = there["roots"]
        section[name] = entry

    return _change(change)


def remove(name: str) -> str:
    def change(section: Dict[str, Any]) -> None:
        if name not in section:
            raise RemoteError("There is no remote called '%s'" % name)
        del section[name]

    return _change(change)


def use(name: Optional[str], root: str) -> List[str]:
    """Have the workspace at ``root`` served by ``name``, or by this machine's daemon for None.

    Out of the ``roots`` of every other remote, since a workspace is served by one.
    Answers the names of those it was taken out of.
    """
    left: List[str] = []

    def change(section: Dict[str, Any]) -> None:
        if name is not None and name not in section:
            raise RemoteError("There is no remote called '%s'; 'pc remote add' makes one" % name)
        for other, entry in section.items():
            roots = entry.get("roots") if isinstance(entry, dict) else None
            if not isinstance(roots, list):
                roots = []
            kept = [there for there in roots if not (isinstance(there, str) and same_directory(there, root))]
            if other == name:
                kept.append(root)
            elif len(kept) == len(roots):
                continue
            else:
                left.append(other)
            if kept:
                entry["roots"] = kept
            else:
                del entry["roots"]

    _change(change)
    return left
