#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Where a workspace's daemon listens, and whether anything is listening there.

This is the rendezvous between a PartCAD client and the daemon serving its
workspace: the daemon binds the address these functions compute, and the client
looks for it at the same address. Neither side owns it, which is why it lives
here rather than in `partcad-client` or `partcad-service-json-rpc` -- a
copy on each side is a copy that can disagree, and a disagreement is a client
that silently starts a second daemon.

A daemon belongs to one user, one internal state directory and one workspace,
and lives in

    <internalStateDir>/workspaces/<user>/<hash of the workspace root>/

with its ``socket`` (a named pipe on Windows, see `partcad_utils.win_pipe`),
``pid``, ``lock`` and logs. The state directory is an argument of every
function here rather than something they look up, so that a launcher and the
daemon it starts cannot come to different answers: whoever starts a daemon
passes it the state directory it resolved (`--internal-state-dir`), and every
path below is computed from that. Two state directories are two daemons for the
same workspace, which is how separate workloads keep separate storage.

``<user>`` keeps a state directory that several people share from being a
directory where one of them can reach, replace or impersonate another's daemon:
it is created private (`0700`) and owned by its user, and both ends refuse one
that is not, or that others can write to (:func:`endpoint_problem`) -- there is
no falling back to another directory, since that would be a daemon somewhere
nobody asked for.

Root discovery replicates PartCAD's ``Context`` walk-up deliberately, so the hot
path -- a CLI command that only needs to find and connect to a live daemon --
never imports the heavy ``partcad`` module.
"""

import contextlib
import hashlib
import os
import socket
import stat
import sys
from typing import Optional

from . import pcignore
from .framing import read_message, write_message

# How long to wait for a daemon to answer a liveness probe.
LIVENESS_TIMEOUT = 1.0

# What a liveness probe asks. The daemon answers it as it arrives, beside the
# request it is serving rather than queued behind it (see the transports in
# `partcad_service_json_rpc`): it serves one request at a time, so a probe that
# waited its turn behind a long render -- or a wedged one -- was a probe that
# timed out, and the daemon it asked about was taken for gone. `pc daemon stop`
# asks it first, so the one command that could clear a stuck daemon reported
# that there was none to stop.
LIVENESS_METHOD = "rpc.discover"


def determine_root_path(start: Optional[str] = None) -> str:
    """Find the workspace root the way ``partcad.Context`` does, without importing
    partcad. Walks up while a parent ``partcad.yaml`` exists, and not out of a
    folder holding a '.pcignore' (see 'partcad_utils.pcignore')."""
    root = os.path.abspath(start or os.getcwd())
    if os.path.isfile(root):
        root = os.path.dirname(root)
    while pcignore.climbs_to_parent(root):
        root = os.path.abspath(os.path.join(root, ".."))
    return root


def workspace_hash(root_path: str) -> str:
    # Truncated so the AF_UNIX socket path stays under the ~108-char limit.
    return hashlib.sha256(root_path.encode("utf-8")).hexdigest()[:16]


# The size of `sockaddr_un.sun_path`, the terminating NUL included: a socket
# path has to be shorter than this. Linux's is 108, the BSDs' (macOS's) 104.
SUN_PATH_MAX = 108 if sys.platform.startswith("linux") else 104


class EndpointError(RuntimeError):
    """A daemon cannot serve from this state directory; the message says why and what to do."""


# What `partcad-json-rpc` exits with when it is asked for a daemon and no daemon
# can serve from the state directory (`EndpointError`): not 1, which is any
# failure, and not 2, which is argparse's for a command line it did not take.
ENDPOINT_EXIT_STATUS = 3


def resolved_state_dir() -> str:
    """The internal state directory this process resolved.

    The command line, `PC_INTERNAL_STATE_DIR`, `internalStateDir` in the
    configuration file and `~/.partcad`, in that order -- `UserConfig` works
    that out once, and a client's command line has been applied to it before
    anything here is asked (`UserConfig.apply`). Imported here rather than at
    the top, so that what only needs a path computed from a state directory it
    was given does not read the configuration.
    """
    from .user_config import user_config

    return user_config.internal_state_dir


def user_component() -> str:
    """The part of a daemon's path that is this user's.

    The numeric user id on POSIX: it is what owns the directory and what the
    permission checks compare. On Windows, where nothing here is checked
    against an owner and a pipe has a name rather than a path, a hash of the
    account's name, which is stable and needs no API to read.
    """
    if os.name == "nt":  # pragma: no cover - exercised only on Windows
        import getpass

        account = "%s\\%s" % (os.environ.get("USERDOMAIN", ""), getpass.getuser())
        return hashlib.sha256(account.lower().encode("utf-8")).hexdigest()[:16]
    return str(os.getuid())


def workspaces_dir(state_dir: str) -> str:
    """The directory holding every user's daemons in ``state_dir``."""
    return os.path.join(state_dir, "workspaces")


def user_workspaces_dir(state_dir: str) -> str:
    """The directory holding this user's daemons in ``state_dir``."""
    return os.path.join(workspaces_dir(state_dir), user_component())


def workspace_dir(root_path: str, state_dir: str) -> str:
    return os.path.join(user_workspaces_dir(state_dir), workspace_hash(root_path))


def socket_path(root_path: str, state_dir: str) -> str:
    return os.path.join(workspace_dir(root_path, state_dir), "socket")


def legacy_workspaces_dir() -> str:
    """Where releases before the state directory was honoured kept their daemons.

    Only `pc daemon stop --all` looks here, so that a daemon an older release
    started is not left running the files an update is about to replace. To be
    removed once no release that wrote here is in use.
    """
    return os.path.join(os.path.expanduser("~"), ".partcad", "workspaces")


def endpoint_problem(state_dir: str) -> Optional[str]:
    """Why no daemon of this user can serve from ``state_dir``, or None if one can.

    Asked by the client before it connects to or starts a daemon, and by the
    launcher (through :func:`prepare_user_dir`) before it binds. Only reads:
    a directory that does not exist yet is no problem, since the launcher
    creates it the way it has to be.
    """
    if not os.path.isabs(state_dir):
        return "the internal state directory %r is not an absolute path" % state_dir
    if os.name == "nt":  # pragma: no cover - exercised only on Windows
        return None
    # Every workspace's socket is as long as every other's: the hash has a fixed length.
    length = len(os.fsencode(socket_path("/", state_dir)))
    if length >= SUN_PATH_MAX:
        return (
            "the internal state directory %s is too long for a daemon's socket under it: a socket path can have at "
            "most %d bytes here, and this one would have %d; choose a shorter one "
            "('pc system set internal-state-dir <dir>')" % (state_dir, SUN_PATH_MAX - 1, length)
        )
    return _user_dir_problem(user_workspaces_dir(state_dir))


def _user_dir_problem(path: str) -> Optional[str]:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as e:
        return "the daemon directory %s cannot be read: %s" % (path, e)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        return "the daemon directory %s is not a directory (a symbolic link is refused); remove it" % path
    if info.st_uid != os.getuid():
        return (
            "the daemon directory %s belongs to user %d, not to this user (%d); a daemon there would be someone "
            "else's -- remove it, or use another internal state directory" % (path, info.st_uid, os.getuid())
        )
    # Writable by others is what lets someone else put a socket of their own
    # where this user's daemon is looked for. Readable is not, since the socket
    # itself is `0600`, and is closed by the launcher (`prepare_user_dir`).
    if info.st_mode & 0o022:
        return "the daemon directory %s can be written to by other users (mode %o); run 'chmod 700 %s'" % (
            path,
            stat.S_IMODE(info.st_mode),
            path,
        )
    return None


def prepare_user_dir(state_dir: str) -> str:
    """Create this user's daemon directory in ``state_dir`` the way it has to be; return it.

    Raises :class:`EndpointError` when that cannot be done, and never chooses
    another directory instead.

    `workspaces/` is shared by every user of a shared state directory, so it is
    created with the state directory's own group and other permissions, plus
    the sticky bit when those let others write -- so nobody can rename another
    user's directory out of the way -- and private (`0700`) otherwise. The
    user's own directory is always `0700`: `chmod` after `mkdir`, since a umask
    or an inherited ACL can leave a new directory more open than asked for.
    """
    problem = endpoint_problem(state_dir)
    if problem is not None:
        raise EndpointError(problem)
    os.makedirs(state_dir, exist_ok=True)
    shared = workspaces_dir(state_dir)
    if os.name == "nt":  # pragma: no cover - exercised only on Windows
        path = user_workspaces_dir(state_dir)
        os.makedirs(path, exist_ok=True)
        return path
    try:
        os.mkdir(shared, 0o700)
    except FileExistsError:
        pass
    else:
        parent = stat.S_IMODE(os.stat(state_dir).st_mode)
        mode = parent & 0o2777 if parent & 0o022 else 0o700
        if mode & 0o022:
            mode |= stat.S_ISVTX
        os.chmod(shared, mode)
    with contextlib.suppress(OSError):
        info = os.stat(shared)
        if info.st_uid == os.getuid() and info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX:
            os.chmod(shared, stat.S_IMODE(info.st_mode) | stat.S_ISVTX)
    path = user_workspaces_dir(state_dir)
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    except OSError as e:
        raise EndpointError(
            "cannot create the daemon directory %s: %s; the internal state directory has to be writable" % (path, e)
        ) from e
    else:
        os.chmod(path, 0o700)
    # A directory of this user's that is only too open is closed, not refused:
    # an `os.makedirs` somewhere with the default umask is all it takes.
    with contextlib.suppress(OSError):
        info = os.lstat(path)
        if stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and info.st_mode & 0o077:
            os.chmod(path, 0o700)
    problem = _user_dir_problem(path)
    if problem is not None:
        raise EndpointError(problem)
    return path


def pid_path(wdir: str) -> str:
    """The daemon's pid file, written by the daemon and read by whoever waits."""
    return os.path.join(wdir, "pid")


def is_alive(path: str, timeout: float = LIVENESS_TIMEOUT) -> bool:
    """True if a daemon answers ``rpc.discover`` on the socket within ``timeout``.

    A probe, not a file check: a socket file outlives a daemon that was killed,
    and connecting to a stale one is how a client hangs instead of starting a
    replacement.
    """
    if not os.path.exists(path):
        return False
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(timeout)
    try:
        client.connect(path)
        stream = client.makefile("rwb")
        write_message(stream, {"jsonrpc": "2.0", "id": 0, "method": LIVENESS_METHOD, "params": {}})
        response = read_message(stream)
        return isinstance(response, dict) and response.get("id") == 0 and "result" in response
    except OSError:
        return False
    finally:
        with contextlib.suppress(OSError):
            client.close()


def is_listening(path: str, timeout: float = LIVENESS_TIMEOUT) -> bool:
    """True if something is listening on the socket, whether or not it answers.

    The question a launcher has to ask before it replaces a daemon, which is not
    the one 'is_alive' asks. A daemon still building its session does not answer
    'rpc.discover' within a second, since the socket is bound before the session
    is -- and until the probe was answered beside the request being served
    (`LIVENESS_METHOD`), neither did one busy with a long request, which a
    daemon of an older release still does not. Reading either as dead is how a
    burst of clients each unlinked the socket of a daemon that was working and
    started one of their own: three daemons for one workspace, each holding
    some of the clients.

    A daemon that is gone cannot be mistaken for one that is busy. Its socket
    file outlives it, but nothing listens on it, and connecting is refused.
    """
    if not os.path.exists(path):
        return False
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(timeout)
    try:
        client.connect(path)
        return True
    except OSError:
        return False
    finally:
        with contextlib.suppress(OSError):
            client.close()
