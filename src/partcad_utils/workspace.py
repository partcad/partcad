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
nobody asked for. Checking a path is not checking what answers on it, though --
a directory can be renamed between the check and the connection -- so a client
also asks the kernel who is at the other end of the connection it made
(:func:`peer_problem`).

Root discovery replicates PartCAD's ``Context`` walk-up deliberately, so the hot
path -- a CLI command that only needs to find and connect to a live daemon --
never imports the heavy ``partcad`` module.
"""

import contextlib
import hashlib
import os
import socket
import stat
import struct
import sys
from typing import NamedTuple, Optional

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


# Where a serving process keeps the copies of models it holds for a client to
# cut sections of ('operations._hold_cae_model'), in its workspace's daemon
# directory: a directory of each process's own below this, held in use as a
# record is ('partcad.records.hold') for as long as the process lives. One a
# killed process left - SIGKILL, the OOM killer, a test worker torn down - is
# then known to be nobody's, and is removed by whoever finds it: a daemon as it
# starts, a process as it makes its own, and 'pc system prune' (review R5 of
# the N re-check: in the system's temporary directory, released only at exit,
# they outlived every unclean one).
HELD_MODELS_DIR = "models"


def held_models_dir(wdir: str) -> str:
    """The directory of the model copies the processes serving the workspace of ``wdir`` hold."""
    return os.path.join(wdir, HELD_MODELS_DIR)


def socket_path(root_path: str, state_dir: str) -> str:
    return os.path.join(workspace_dir(root_path, state_dir), "socket")


def legacy_workspaces_dir() -> str:
    """Where releases before the state directory was honoured kept their daemons.

    Only `pc daemon stop --all` looks here, so that a daemon an older release
    started is not left running the files an update is about to replace. To be
    removed once no release that wrote here is in use.
    """
    return os.path.join(os.path.expanduser("~"), ".partcad", "workspaces")


def endpoint_problem(state_dir: str, for_socket: bool = True) -> Optional[str]:
    """Why no daemon of this user can serve from ``state_dir``, or None if one can.

    Asked by the client before it connects to or starts a daemon, and by the
    launcher (through :func:`prepare_user_dir`) before it binds. Only reads:
    a directory that does not exist yet is no problem, since the launcher
    creates it the way it has to be. ``for_socket`` false asks only what a
    directory of the workspace's needs, not what its socket does (its length):
    what a process keeps there without serving on it (``HELD_MODELS_DIR``).
    """
    if not os.path.isabs(state_dir):
        return "the internal state directory %r is not an absolute path" % state_dir
    if os.name == "nt":  # pragma: no cover - exercised only on Windows
        return None
    # Every workspace's socket is as long as every other's: the hash has a fixed length.
    length = len(os.fsencode(socket_path("/", state_dir)))
    if for_socket and length >= SUN_PATH_MAX:
        return (
            "the internal state directory %s is too long for a daemon's socket under it: a socket path can have at "
            "most %d bytes here, and this one would have %d; choose a shorter one "
            "('pc system set internal-state-dir <dir>')" % (state_dir, SUN_PATH_MAX - 1, length)
        )
    # Ones of this user's are made sticky by the launcher (`prepare_user_dir`).
    for directory in (state_dir, workspaces_dir(state_dir)):
        problem = _unsticky_problem(directory, own_is_fixable=True)
        if problem is not None:
            return problem
    return _user_dir_problem(user_workspaces_dir(state_dir))


def _unsticky_problem(path: str, own_is_fixable: bool) -> Optional[str]:
    """Why others can rename what is in ``path``, or None if they cannot.

    A directory others can write to and that is not sticky is one in which any
    of them can rename an entry -- `workspaces/`, or this user's directory in it
    -- and put one of their own in its place. The sticky bit leaves that to the
    entry's owner (and the directory's). With ``own_is_fixable``, a directory of
    this user's is no problem: the launcher sets the bit on it.
    """
    try:
        info = os.stat(path)
    except OSError:
        # Not there yet, or not readable: the launcher creates the one, and
        # the user directory's own check reports the other.
        return None
    return _unsticky_problem_of(info, path, own_is_fixable)


def _unsticky_problem_of(info: os.stat_result, path: str, own_is_fixable: bool) -> Optional[str]:
    """:func:`_unsticky_problem` of a directory already looked at (``info``, of ``path``)."""
    if not stat.S_ISDIR(info.st_mode) or not info.st_mode & 0o022 or info.st_mode & stat.S_ISVTX:
        return None
    if own_is_fixable and info.st_uid == os.getuid():
        return None
    return (
        "%s can be written to by other users and is not sticky (mode %o), so any of them can rename what is in it, "
        "this user's daemon directory included; run 'chmod +t %s' -- a shared state directory is set up with "
        "'chmod 3770' (see 'Sharing a state directory' in the installation guide)"
        % (path, stat.S_IMODE(info.st_mode), path)
    )


def _make_sticky(fd: int) -> None:
    """Set the sticky bit on the directory open at ``fd`` if it is this user's and others can write to it."""
    with contextlib.suppress(OSError):
        info = os.fstat(fd)
        if info.st_uid == os.getuid() and info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX:
            os.fchmod(fd, stat.S_IMODE(info.st_mode) | stat.S_ISVTX)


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


def prepare_user_dir(state_dir: str, for_socket: bool = True) -> str:
    """Create this user's daemon directory in ``state_dir`` the way it has to be; return it.

    Raises :class:`EndpointError` when that cannot be done, and never chooses
    another directory instead. ``for_socket`` false is for a directory no
    socket is bound in (see :func:`endpoint_problem`).

    `workspaces/` is shared by every user of a shared state directory, so it is
    created with the state directory's own group and other permissions, plus
    the sticky bit when those let others write -- so nobody can rename another
    user's directory out of the way -- and private (`0700`) otherwise. The
    state directory gets the sticky bit too when it is this user's and others
    can write to it, so that `workspaces/` cannot be renamed either; one that
    still is not sticky afterwards is refused. The user's own directory is
    always `0700`: `chmod` after `mkdir`, since a umask or an inherited ACL can
    leave a new directory more open than asked for.

    Whoever created `workspaces/` can still rename what is in it, so nothing
    here is done to a path once it has been looked at: each directory is
    opened without following a link and changed through that descriptor. The
    daemon opens its files the same way (`open_daemon_dir`), and a client asks
    who answered on the socket (:func:`peer_problem`).
    """
    problem = endpoint_problem(state_dir, for_socket)
    if problem is not None:
        raise EndpointError(problem)
    os.makedirs(state_dir, exist_ok=True)
    shared = workspaces_dir(state_dir)
    path = user_workspaces_dir(state_dir)
    if os.name == "nt":  # pragma: no cover - exercised only on Windows
        os.makedirs(path, exist_ok=True)
        return path
    # Every change below is made through a descriptor of a directory opened
    # without following a link (`fchmod`, `mkdir` relative to it), never
    # through a path: between two steps, whoever owns `workspaces/` can
    # rename it and put a tree of their own in its place, and a `chmod` of a
    # path follows whatever link that tree has where the directory was.
    state_fd = _open_directory(state_dir)
    try:
        _make_sticky(state_fd)
        shared_fd = _make_child_dir(state_fd, os.path.basename(shared), shared, 0o700)
        try:
            if shared_fd.created:
                parent = stat.S_IMODE(os.fstat(state_fd).st_mode)
                mode = parent & 0o2777 if parent & 0o022 else 0o700
                if mode & 0o022:
                    mode |= stat.S_ISVTX
                # Not fatal: one that is not this user's after all is
                # judged by the sticky check below.
                with contextlib.suppress(OSError):
                    os.fchmod(shared_fd.fd, mode)
            _make_sticky(shared_fd.fd)
            for fd, directory in ((state_fd, state_dir), (shared_fd.fd, shared)):
                problem = _unsticky_problem_of(os.fstat(fd), directory, own_is_fixable=False)
                if problem is not None:
                    raise EndpointError(problem)
            user = _make_child_dir(shared_fd.fd, os.path.basename(path), path, 0o700)
            try:
                # This user's and private, checked -- and, when only too
                # open, closed -- on the descriptor: an `os.makedirs`
                # somewhere with the default umask is all it takes.
                _check_own_directory(user.fd, path)
            finally:
                os.close(user.fd)
        finally:
            os.close(shared_fd.fd)
    finally:
        os.close(state_fd)
    return path


class _ChildDir(NamedTuple):
    fd: int
    created: bool


def _open_directory(path: str) -> int:
    """A descriptor of the directory ``path`` -- a state directory, which may be a link somebody set up."""
    try:
        return os.open(path, _DIRECTORY_FLAGS)
    except OSError as e:
        raise EndpointError("the internal state directory %s cannot be opened: %s" % (path, e)) from e


def _open_child_dir(parent_fd: int, name: str, path: str) -> int:
    """A descriptor of the directory ``name`` in the one open at ``parent_fd``; never through a link."""
    try:
        return os.open(name, _DIRECTORY_FLAGS | os.O_NOFOLLOW, dir_fd=parent_fd)
    except OSError as e:
        raise EndpointError(
            "the daemon directory %s cannot be opened (a symbolic link is refused): %s" % (path, e)
        ) from e


def _make_child_dir(parent_fd: int, name: str, path: str, mode: int) -> _ChildDir:
    """:func:`_open_child_dir`, created first (with ``mode``) when it is not there."""
    try:
        os.mkdir(name, mode, dir_fd=parent_fd)
    except FileExistsError:
        created = False
    except OSError as e:
        raise EndpointError(
            "cannot create the daemon directory %s: %s; the internal state directory has to be writable" % (path, e)
        ) from e
    else:
        created = True
    return _ChildDir(_open_child_dir(parent_fd, name, path), created)


class AnchoredFile(NamedTuple):
    """A file named relative to a directory descriptor, and the path it is shown as."""

    dir_fd: int
    name: str
    path: str


class DaemonDir:
    """A daemon's directory, as a descriptor it was opened and checked through.

    What the launcher and the daemon write there -- the lock, the pid file, the
    logs -- is opened relative to the descriptor and never through a symbolic
    link, so a directory renamed after the check cannot send those writes
    somewhere else: a `pid` link to a file of this user's, truncated by the
    daemon, is what a path checked once and opened later allowed. ``path`` is
    what it is called in messages, and what an AF_UNIX socket is bound to.
    """

    def __init__(self, fd: int, path: str):
        self.fd = fd
        self.path = path

    def file(self, name: str) -> AnchoredFile:
        return AnchoredFile(self.fd, name, os.path.join(self.path, name))

    def open_fd(self, name: str, flags: int, mode: int = 0o600) -> int:
        """``os.open`` of ``name`` in this directory; a symbolic link there is refused (ELOOP)."""
        return os.open(name, flags | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0), mode, dir_fd=self.fd)

    def unlink(self, name: str) -> None:
        os.unlink(name, dir_fd=self.fd)

    def close(self) -> None:
        with contextlib.suppress(OSError):
            os.close(self.fd)


_DIRECTORY_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)


def open_daemon_dir(state_dir: str, wdir: str) -> DaemonDir:
    """Open the daemon directory ``wdir`` in ``state_dir``, creating it, one checked step at a time.

    The state directory is opened as named (it may be a link somebody set up),
    and everything below it -- `workspaces/`, this user's directory, the
    workspace's -- relative to the one above, without following a link. This
    user's directory and the workspace's have to be this user's and not
    writable by others, checked on the descriptor (``fstat``) rather than on a
    path: whatever happens to the names afterwards, the descriptor is the
    directory that was checked. Raises :class:`EndpointError`; POSIX only.
    """
    relative = os.path.relpath(wdir, state_dir)
    parts = relative.split(os.sep)
    if relative.startswith(os.pardir) or len(parts) != 3:
        raise EndpointError("the daemon directory %s is not in the internal state directory %s" % (wdir, state_dir))
    fd = _open_directory(state_dir)
    path = state_dir
    try:
        for index, name in enumerate(parts):
            path = os.path.join(path, name)
            if index == len(parts) - 1:
                # The workspace's own, which the launcher creates; the two
                # above it `prepare_user_dir` has made already.
                child = _make_child_dir(fd, name, path, 0o700).fd
            else:
                child = _open_child_dir(fd, name, path)
            os.close(fd)
            fd = child
            if index > 0:
                _check_own_directory(fd, path)
    except BaseException:
        os.close(fd)
        raise
    return DaemonDir(fd, wdir)


def _check_own_directory(fd: int, path: str) -> None:
    """Refuse the directory open at ``fd`` unless it is this user's and nobody else can write to it."""
    info = os.fstat(fd)
    if info.st_uid != os.getuid():
        raise EndpointError(
            "the daemon directory %s belongs to user %d, not to this user (%d); a daemon there would be someone "
            "else's -- remove it, or use another internal state directory" % (path, info.st_uid, os.getuid())
        )
    if info.st_mode & 0o077:
        # Closed rather than refused, as `prepare_user_dir` does, but on the
        # descriptor: the directory checked is the one changed.
        with contextlib.suppress(OSError):
            os.fchmod(fd, 0o700)
        if os.fstat(fd).st_mode & 0o022:
            raise EndpointError(
                "the daemon directory %s can be written to by other users; run 'chmod 700 %s'" % (path, path)
            )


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


# `<sys/un.h>` on macOS and the BSDs: the socket level and option that return a
# `struct xucred` for the peer of a connected AF_UNIX socket. Python names
# neither. `xucred` starts with `u_int cr_version` (0) and `uid_t cr_uid`.
_SOL_LOCAL = 0
_LOCAL_PEERCRED = 0x001
_XUCRED_VERSION = 0
_XUCRED_SIZE = 128  # more than any platform's `struct xucred`; the kernel copies what it has


def peer_uid(sock: socket.socket) -> Optional[int]:
    """The effective uid of the process at the other end of a connected AF_UNIX socket.

    Asked of the kernel about *this* connection, so it says who answered rather
    than who owned a path a moment ago. None where it cannot be told -- a
    platform with neither option, or a kernel that would not say -- which
    :func:`peer_problem` refuses.
    """
    try:
        if hasattr(socket, "SO_PEERCRED"):  # Linux: struct ucred {pid_t pid; uid_t uid; gid_t gid;}
            creds = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            return struct.unpack("3i", creds)[1]
        if sys.platform == "darwin" or "bsd" in sys.platform:  # pragma: no cover - macOS and the BSDs
            creds = sock.getsockopt(_SOL_LOCAL, _LOCAL_PEERCRED, _XUCRED_SIZE)
            version, uid = struct.unpack_from("=II", creds)
            return uid if version == _XUCRED_VERSION else None
    except (OSError, struct.error):
        return None
    return None


def peer_problem(sock: socket.socket, path: str) -> Optional[str]:
    """Why the daemon at the other end of ``sock`` is not to be talked to, or None if it is.

    A daemon run by another user is someone else's: whatever it would be sent
    -- a workspace's configuration, credentials among it -- would be theirs.
    The path it was reached by was checked before connecting
    (:func:`endpoint_problem`), but a directory others can write to can have an
    entry renamed between that check and the connection, and a socket of
    theirs put where this user's was.

    A daemon whose user cannot be told is refused as well: the check of the
    path alone cannot rule that race out, and what refusing costs is a command
    run in a one-shot service instead. Linux and macOS -- every POSIX platform
    PartCAD supports -- always tell.
    """
    uid = peer_uid(sock)
    if uid == os.geteuid():
        return None
    if uid is None:
        return (
            "cannot tell which user runs the PartCAD daemon at %s -- this platform does not say who is at the other "
            "end of a socket -- so nothing is sent to it" % path
        )
    return (
        "the PartCAD daemon at %s runs as user %d, not as this user (%d), so nothing is sent to it -- another "
        "user can rename what is in the internal state directory; see 'Sharing a state directory' in the "
        "installation guide" % (path, uid, os.geteuid())
    )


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
