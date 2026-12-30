#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Changing the remotes in the user's configuration file, and which of them serves a workspace.

What ``pc remote add``, ``remove`` and ``use`` do. The user's file is round-tripped
(``partcad_utils.config_file``) under the lock its other writers take. A daemon of this
machine restarts when the file changes, as it does for any edit of it. ``use`` changes a
file of the workspace instead, which no daemon reads: the next command goes by it.
"""

import contextlib
import os
from typing import Any, Callable, Dict, Mapping, NamedTuple, Optional

from partcad_client.client import RemoteError
from partcad_utils import config_file, workspace_config
from partcad_utils.cache_place import Place
from partcad_utils.user_config import CONFIG_LOCK_TIMEOUT, UserConfig

from .config import LOCAL, SECTION, load_remotes, named, parse

# How a workspace uses a remote, which is all there is to say of it.
OPTIONS = ("remote", "remoteCacheOnly", "remoteNoCache")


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


class Used(NamedTuple):
    """What :func:`use` did: the file that says so now, and what it wrote there."""

    path: str
    written: Dict[str, Any]


def following(root: str, state_dir: str) -> UserConfig:
    """The configuration of whoever works in the workspace at ``root``, as its files are now."""
    config = UserConfig()
    config.apply("internal_state_dir", state_dir)
    config.follow_workspace(root)
    return config


def use(
    name: Optional[str],
    root: str,
    state_dir: str,
    asked: bool = False,
    cache: Optional[Place] = None,
    cache_only: bool = False,
    no_cache: bool = False,
    save: bool = False,
) -> Used:
    """Have the workspace at ``root`` use the remote ``name``, or none for None.

    In a file of the workspace and nowhere else (``partcad_utils.workspace_config``): the
    user's other workspaces are as they were. In the checkout's, or with ``save`` in the
    repository's, and then out of the checkout's, so that what was saved is what applies.
    ``cache`` is where the remote's server keeps its own, None where it keeps none, and is
    written only where the server was ``asked``.
    """
    config = following(root, state_dir)
    if name is not None:
        # One that would not be used is said now, and not by every command afterwards.
        named(config, name)
    try:
        if not save:
            values = _of_the_checkout(name, config, asked, cache, cache_only, no_cache)
            return Used(workspace_config.change(root, state_dir, values), _said(values))
        path = workspace_config.repository_path(root)
        if os.path.abspath(path) == os.path.abspath(UserConfig.get_config_path()):
            raise RemoteError(
                "%s is your own configuration: a repository in your home directory has no file of its own" % path
            )
        values = _of_the_repository(name, config, asked, cache, cache_only, no_cache)
        path = workspace_config.change_repository(root, values)
        settings = workspace_config.read(root, state_dir)
        if settings.values:
            taken_out: Dict[workspace_config.Path, Any] = dict.fromkeys(OPTIONS)
            if name is not None:
                taken_out[(SECTION, name, "cache")] = None
            workspace_config.change(root, state_dir, taken_out)
        return Used(path, _said(values))
    except workspace_config.WorkspaceConfigError as e:
        raise RemoteError(str(e)) from e


def _said(values: Mapping[workspace_config.Path, Any]) -> Dict[str, Any]:
    return {key if isinstance(key, str) else ".".join(key): value for key, value in values.items() if value is not None}


def _of_the_checkout(name, config, asked, cache, cache_only, no_cache) -> Dict[workspace_config.Path, Any]:
    """What the checkout's file says, which is the last word: what a file under it says otherwise is said here as well."""
    values: Dict[workspace_config.Path, Any] = {"remote": name or LOCAL}
    files = config.workspace_settings()
    beneath = UserConfig(workspace=files._replace(checkout=files.checkout._replace(values={}))) if files else config
    for option, wanted in (("remoteCacheOnly", cache_only), ("remoteNoCache", no_cache)):
        if wanted:
            values[option] = True
        else:
            values[option] = False if name is not None and beneath.get(option) else None
    if name is not None and asked:
        entry = load_remotes(beneath).get(name)
        there = isinstance(entry, Mapping) and entry.get("cache")
        # A cache its server has no more is said to be none, over the repository's word.
        values[(SECTION, name, "cache")] = cache.said() if cache is not None else (False if there else None)
    return values


def _of_the_repository(name, config, asked, cache, cache_only, no_cache) -> Dict[workspace_config.Path, Any]:
    """What a repository's file says of the remote, whole: whoever checks it out has nothing else to go by."""
    values: Dict[workspace_config.Path, Any] = dict.fromkeys(OPTIONS)
    if name is None:
        return values
    entry = dict(config.get(SECTION)[name])
    if not asked:
        cache = None
    entry.pop("cache", None)
    why = workspace_config.why_not_carried(name, entry)
    if why is not None:
        raise RemoteError(
            "The remote '%s' is not for a repository to say: a clone may bring an 'https://' address, the server's "
            "name for the workspace, and 'oidc' or 'token' as how one logs in, and this one has %s. "
            "'pc remote use %s' without '--save' is for this checkout" % (name, why, name)
        )
    values["remote"] = name
    values["remoteCacheOnly"] = cache_only or None
    values["remoteNoCache"] = no_cache or None
    for key in ("url", "workspace", "auth"):
        values[(SECTION, name, key)] = entry.get(key)
    if asked:
        values[(SECTION, name, "cache")] = cache.said() if cache is not None else None
    return values
