#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The settings of one workspace: a configuration file of its own, read over the user's.

``<state dir>/workspaces/<uid>/<hash>/config.yaml``, beside the socket of the daemon that
serves the workspace. It has the keys of the user's ``~/.partcad/config.yaml``, and what
it says outranks that and is outranked by the environment and the command line
(``docs/design/server.md``, section 10.7)::

    defaults  <  the user's file  <  the workspace's file  <  PC_*  <  the command line

So one user can have a workspace served by a PartCAD server and another by this machine's
daemon, side by side, each with the cache that goes with it: ``pc remote use`` writes here.

**Not in the workspace.** A file of the tree is one a repository brings with it: a clone
that said ``remote:`` would send whoever cloned it, and their token, to somebody's
server. This is kept where only this user's PartCAD writes, by the path of the
workspace, and a checkout that was moved or copied has none yet.

**Here, and in no other place**, because every client reads it and so does the daemon of
that workspace, and two readers of it would come to disagree. It is opened as whatever
else is in that directory is (``workspace.open_daemon_dir``): without following a link,
and only where it is this user's and nobody else can write it. ``UserConfig`` is what
takes it: ``user_config.follow_workspace(root)``. A PartCAD *server* never asks: which
workspaces it has is in its own configuration.
"""

import contextlib
import io
import os
import stat
from typing import Any, Dict, Mapping, NamedTuple, Optional

from . import workspace

FILE = "config.yaml"

# What cannot be said of a workspace. The first is what finds the file. The second is
# the user's: a server is named and logged in to once, and used by as many workspaces
# as say its name.
REFUSED = {
    "internalStateDir": "it says where this very file is",
    "remotes": "a remote is named once for all workspaces, in the user's configuration ('pc remote add')",
}

# How long a write of the file waits for another one to finish.
_LOCK_TIMEOUT = 60


class WorkspaceConfigError(ValueError):
    """The file cannot be read, or cannot be written; the message names it and says why."""


class Settings(NamedTuple):
    """What a workspace's file says, and which file that is. ``values`` is empty where there is none."""

    path: str
    values: Dict[str, Any]
    # What tells one state of the file from another; None where there is none.
    seen: Optional[tuple] = None


def path_of(root: str, state_dir: str) -> str:
    """Where the settings of the workspace at ``root`` are, whether or not there are any."""
    return os.path.join(workspace.workspace_dir(root, state_dir), FILE)


def _refused(key: Any) -> Optional[str]:
    """Why ``key`` cannot be said of a workspace, or None. Case is nobody's to be let through by."""
    for name, why in REFUSED.items():
        if str(key).lower() == name.lower():
            return why
    return None


@contextlib.contextmanager
def _directory(root: str, state_dir: str):
    """The workspace's directory, checked and held open: a descriptor, or None on Windows, which has none."""
    if os.name == "nt":
        yield None
        return
    try:
        held = workspace.open_daemon_dir(state_dir, workspace.workspace_dir(root, state_dir))
    except (workspace.EndpointError, OSError) as e:
        raise WorkspaceConfigError("%s is not used: %s" % (path_of(root, state_dir), e)) from e
    try:
        yield held
    finally:
        held.close()


def _bytes(held, path: str) -> Optional[tuple]:
    """The file's content and what tells this state of it from another; None where there is none."""
    try:
        if held is None:
            if os.path.islink(path):
                raise WorkspaceConfigError("%s is not used: it is a link" % path)
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        else:
            # Not blocking: a pipe somebody put there would be waited for.
            fd = held.open_fd(FILE, os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise WorkspaceConfigError("%s is not used: %s" % (path, e.strerror or e)) from e
    # Asked of what was opened, and not of the name again.
    info = os.fstat(fd)
    why = None
    if not stat.S_ISREG(info.st_mode):
        why = "it is no ordinary file"
    elif held is not None and info.st_uid != os.getuid():
        why = "it belongs to user %d" % info.st_uid
    elif held is not None and info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        why = "other users can write it ('chmod 600' it)"
    if why is not None:
        os.close(fd)
        raise WorkspaceConfigError("%s is not used: %s" % (path, why))
    with os.fdopen(fd, "rb") as f:
        return f.read(), (info.st_ino, info.st_size, info.st_mtime_ns)


def read(root: str, state_dir: str) -> Settings:
    """The settings of the workspace at ``root``; :class:`WorkspaceConfigError` where there is a file not to be used.

    What is refused in one (``REFUSED``) is still in ``values``: :func:`usable` is
    what takes it out, and says so.
    """
    path = path_of(root, state_dir)
    if not os.path.lexists(path):
        # Nearly every workspace, and nothing is made or opened for it.
        return Settings(path, {})
    with _directory(root, state_dir) as held:
        found = _bytes(held, path)
    if found is None:
        return Settings(path, {})
    import yaml

    content, seen = found
    try:
        values = yaml.safe_load(content.decode("utf-8"))
    except (ValueError, yaml.YAMLError) as e:
        raise WorkspaceConfigError("%s is not used: it is no YAML (%s)" % (path, str(e).splitlines()[0])) from e
    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise WorkspaceConfigError("%s is not used: it has to be a mapping of options" % path)
    return Settings(path, values, seen)


def usable(settings: Settings, warn) -> Dict[str, Any]:
    """``settings.values`` without what cannot be said of a workspace, each of which ``warn`` is told of."""
    kept = {}
    for key, value in settings.values.items():
        why = _refused(key)
        if why is None:
            kept[str(key)] = value
        else:
            warn("'%s' in %s is passed over: %s" % (key, settings.path, why))
    return kept


def change(root: str, state_dir: str, values: Mapping[str, Any]) -> str:
    """Set ``values`` in the workspace's file, taking out each that is None; the file's path.

    Everything else in it stays as it is, comments included, and a file with nothing
    left in it is removed. In one step, and readable by this user alone.
    """
    from filelock import FileLock
    from ruamel.yaml import YAML
    from ruamel.yaml.comments import CommentedMap
    from ruamel.yaml.error import YAMLError

    for key in values:
        why = _refused(key)
        if why is not None:
            raise WorkspaceConfigError("'%s' is no setting of a workspace: %s" % (key, why))
    path = path_of(root, state_dir)
    try:
        workspace.prepare_user_dir(state_dir, for_socket=False)
        if os.name == "nt":
            os.makedirs(os.path.dirname(path), exist_ok=True)
    except (workspace.EndpointError, OSError) as e:
        raise WorkspaceConfigError("%s cannot be written: %s" % (path, e)) from e
    with _directory(root, state_dir) as held, FileLock(path + ".lock", timeout=_LOCK_TIMEOUT, mode=0o600):
        yaml = YAML()
        yaml.preserve_quotes = True
        found = _bytes(held, path)
        try:
            document = yaml.load(found[0].decode("utf-8")) if found is not None else None
        except (ValueError, YAMLError) as e:
            raise WorkspaceConfigError("%s is no YAML, and is left as it is" % path) from e
        if document is None:
            document = CommentedMap()
            # Its directory is named after a hash of this, which nobody can read back.
            document.yaml_set_start_comment("The settings of the workspace %s, over the user's own" % root)
        if not isinstance(document, dict):
            raise WorkspaceConfigError("%s is not a mapping, and is left as it is" % path)
        for key, value in values.items():
            if value is not None:
                document[key] = value
            elif key in document:
                del document[key]
        try:
            if not document:
                if found is not None:
                    os.unlink(path) if held is None else held.unlink(FILE)
                return path
            text = io.StringIO()
            yaml.dump(document, text)
            _replace(held, path, text.getvalue().encode("utf-8"))
        except OSError as e:
            raise WorkspaceConfigError("%s cannot be written: %s" % (path, e)) from e
    return path


def _replace(held, path: str, content: bytes) -> None:
    temporary = "%s.%d.tmp" % (FILE, os.getpid())
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    if held is None:
        beside = os.path.join(os.path.dirname(path), temporary)
        with open(beside, "wb") as f:
            f.write(content)
        os.replace(beside, path)
        return
    with os.fdopen(held.open_fd(temporary, flags, 0o600), "wb") as f:
        # A leftover of somebody's umask is made what a new one is.
        os.fchmod(f.fileno(), 0o600)
        f.write(content)
    os.rename(temporary, FILE, src_dir_fd=held.fd, dst_dir_fd=held.fd)


# What the user's file says of its own bucket, and of no other: a region, an address, or
# who to be there. 'cacheS3' is a bucket itself, in its older spelling.
_OF_A_BUCKET = (
    "cacheBucketRegion",
    "cacheBucketEndpointUrl",
    "cacheBucketProfile",
    "cacheBucketCredentialCommand",
)


def laid_over(user: Mapping[str, Any], workspace: Mapping[str, Any]) -> Dict[str, Any]:
    """The user's file with the workspace's over it.

    Key by key, but for a bucket: where the workspace names one, what the user's file
    says of another is not of this one. It would be asked in the wrong region, or as
    somebody whose credential is for elsewhere.
    """
    named = {str(key).lower() for key, value in workspace.items() if value}
    if "cachebucket" in named:
        others = {"caches3"}
        if any(str(key).lower() == "cachebucket" and value for key, value in user.items()):
            others |= {key.lower() for key in _OF_A_BUCKET}
        user = {key: value for key, value in user.items() if str(key).lower() not in others}
    return merged(user, workspace)


def merged(under: Mapping[str, Any], over: Mapping[str, Any]) -> Dict[str, Any]:
    """``over`` laid over ``under``: a section a key at a time, anything else whole. Neither is changed.

    A key is found whatever its case, as every reader of the configuration finds one:
    two spellings of it side by side would leave which one counts to chance.
    """
    result = dict(under)
    for key, value in over.items():
        there = next((name for name in result if str(name).lower() == str(key).lower()), None)
        if there is None:
            result[key] = value
        elif isinstance(value, Mapping) and isinstance(result[there], Mapping):
            result[there] = merged(result[there], value)
        else:
            result[there] = value
    return result
