#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Finding a PartCAD daemon, checking it is alive, and stopping it.

Everything a *client* does with a daemon, in one place, so that the CLI and the
VS Code extension do it identically -- the extension by running `pc daemon
start`/`pc daemon stop` rather than by reimplementing any of it in TypeScript.

The address itself (which socket serves which workspace) and the liveness probe
come from ``partcad_utils.workspace``: they are the rendezvous both ends agree
on, so the daemon reads them from the same place. What is added here are the
things only a client does -- stopping a daemon, waiting for it to actually be
gone, and enumerating the ones running on this machine.

Enumeration and stopping *all* of them exists for `pc upgrade`, which is about
to replace the files every one of them is executing, and for the uninstallers.
It belongs to a client for the same reason the update does -- a daemon can be
remote, and a daemon that went looking for its neighbours would be racing every
client on the machine. A client is a single process acting on the machine it
runs on.

"All" is all of *this user's* daemons in *one* internal state directory -- the
one that applies, unless another is named -- since that is where they are
(`partcad_utils.workspace`): a daemon another workload started under another
state directory is its business, and `pc daemon stop --all` stops it only when
that directory is named (`pc --internal-state-dir <dir> daemon stop --all`).
Daemons of releases that kept them in `~/.partcad/workspaces/<hash>` are stopped
too, for as long as such a release can still be running.

An update is the one caller for which that is not enough: it replaces the files
*every* daemon of this installation runs from, whichever directory it was
started in. So :func:`daemon_state_dirs` also reads the process table for this
user's daemons and the state directory each was started with -- every launched
daemon carries it on its command line (`partcad_client.client.daemon_args`) --
and a caller stops the daemons of each directory through that directory, the
same way as any other. Nothing is recorded anywhere for it: the process table
is the list of what is running, and it cannot go stale.
"""

import contextlib
import glob
import logging
import ntpath
import os
import socket
import time
from typing import Callable, Iterable, List, Optional, Sequence

from partcad_utils.framing import read_message, write_message
from partcad_utils.server_protocol import RESTART_METHOD
from partcad_utils.workspace import (
    LIVENESS_TIMEOUT,
    determine_root_path,
    is_alive,
    is_listening,
    legacy_workspaces_dir,
    pid_path,
    resolved_state_dir,
    socket_path,
    user_workspaces_dir,
    workspace_dir,
    workspace_hash,
    workspaces_dir,
)

# Re-exported so a client has one import for "everything about daemons".
__all__ = [
    "LIVENESS_TIMEOUT",
    "STOP_TIMEOUT",
    "daemon_state_dirs",
    "determine_root_path",
    "forwarder_endpoint",
    "is_alive",
    "legacy_workspaces_dir",
    "live_daemon_dirs",
    "live_forwarders",
    "resolved_state_dir",
    "socket_path",
    "state_dir_flag",
    "stop_all_daemons",
    "stop_daemon",
    "stop_forwarder",
    "user_workspaces_dir",
    "wait_until_stopped",
    "workspace_dir",
    "workspace_hash",
    "workspaces_dir",
]

_logger = logging.getLogger("partcad")

# How long to wait for a daemon that acknowledged `daemon.stop` to actually be
# gone. Generous on purpose: the caller that waits is an update about to replace
# the files the daemon runs from, and being slow there beats being wrong.
STOP_TIMEOUT = 30.0


def stop_daemon(
    root_path: Optional[str] = None,
    timeout: float = LIVENESS_TIMEOUT,
    wait: float = 0.0,
    state_dir: Optional[str] = None,
) -> bool:
    """Ask the workspace daemon to stop. True only if it acknowledged the stop.

    An acknowledgement means the daemon has *decided* to stop, not that it has
    finished doing so. Pass ``wait`` (seconds) to also block until the process is
    actually gone -- required before anything replaces the files it runs from.

    The daemon is this user's in ``state_dir``, this process's when left out.
    """
    root = root_path or determine_root_path()
    state_dir = state_dir or resolved_state_dir()

    # The AF_UNIX path below does not exist on Windows.
    if os.name == "nt":  # pragma: no cover - exercised only on Windows
        from partcad_utils.win_pipe import is_pipe_alive, pipe_name

        pipe = pipe_name(root, state_dir)
        stopped = stop_pipe_daemon(pipe, timeout)
        if stopped and wait:
            _wait_until(lambda: not is_pipe_alive(pipe, timeout), wait)
        return stopped

    sock = socket_path(root, state_dir)
    stopped = _stop_socket_daemon(sock, timeout)
    if stopped and wait:
        wait_until_stopped(os.path.dirname(sock), timeout=wait, liveness_timeout=timeout)
    return stopped


def restart_daemon(
    root_path: Optional[str] = None, timeout: float = LIVENESS_TIMEOUT, state_dir: Optional[str] = None
) -> bool:
    """Ask the workspace's daemon to make way for another, once it has finished what it is serving; whether there was one.

    It listens no more once this returns, so that another can be started at once
    beside it. One of a release from before it could be asked is stopped instead,
    and waited for.
    """
    root = root_path or determine_root_path()
    state_dir = state_dir or resolved_state_dir()
    if os.name == "nt":  # pragma: no cover - exercised only on Windows
        from partcad_utils.win_pipe import is_pipe_alive, pipe_name, pipe_request

        pipe = pipe_name(root, state_dir)
        if not is_pipe_alive(pipe, timeout):
            return False
        reply = pipe_request(pipe, RESTART_METHOD, timeout)
        taken = isinstance(reply, dict) and "result" in reply
    else:
        sock = socket_path(root, state_dir)
        if not is_alive(sock, timeout):
            return False
        taken = _ask_socket_daemon(sock, RESTART_METHOD, timeout)
    if not taken:
        stop_daemon(root, timeout, wait=STOP_TIMEOUT, state_dir=state_dir)
    return True


# What a forwarder's socket is called beside the daemon's: 'remote-<name>.socket'.
FORWARDER_PREFIX = "remote-"
STOP_METHOD = "daemon.stop"


def forwarder_endpoint(remote_name: str, root: str, state_dir: str) -> str:
    """Where the forwarder of the remote ``remote_name`` for the workspace at ``root`` listens, or would.

    A forwarder is this machine's end of a server the workspace is served by
    (`partcad_client.remote.forwarder`): what `pc daemon start` starts and prints there
    instead of a daemon. Here, with the daemons, because it is stopped with them and
    its own module needs an HTTP client.
    """
    if os.name == "nt":
        from partcad_utils.win_pipe import pipe_name

        return "%s-%s%s" % (pipe_name(root, state_dir), FORWARDER_PREFIX, remote_name)
    return os.path.join(workspace_dir(root, state_dir), "%s%s.socket" % (FORWARDER_PREFIX, remote_name))


def live_forwarders(state_dir: Optional[str] = None) -> List[str]:
    """The endpoints of this user's forwarders in ``state_dir`` that something listens on."""
    state_dir = state_dir or resolved_state_dir()
    if os.name == "nt":  # pragma: no cover - Windows only
        from partcad_utils.win_pipe import PIPE_PREFIX, pipe_basename_prefix

        with contextlib.suppress(OSError):
            prefix = pipe_basename_prefix(state_dir)
            names = [name for name in os.listdir(PIPE_PREFIX) if name.startswith(prefix)]
            return ["%s\\%s" % (PIPE_PREFIX, name) for name in sorted(names) if "-" + FORWARDER_PREFIX in name]
        return []
    pattern = os.path.join(user_workspaces_dir(state_dir), "*", FORWARDER_PREFIX + "*.socket")
    return [path for path in sorted(glob.glob(pattern)) if is_listening(path)]


def stop_forwarder(endpoint: str, timeout: float = 5 * LIVENESS_TIMEOUT) -> bool:
    """Ask the forwarder at ``endpoint`` to stop; whether one did.

    Nothing is asked of it first: whatever else it is asked, it asks the server, and
    stopping what runs on this machine is no business of the server's.
    """
    if os.name == "nt":  # pragma: no cover - Windows only
        return stop_pipe_daemon(endpoint, timeout)
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(timeout)
    try:
        client.connect(endpoint)
        stream = client.makefile("rwb")
        write_message(stream, {"jsonrpc": "2.0", "id": 0, "method": STOP_METHOD, "params": {}})
        reply = read_message(stream)
        return isinstance(reply, dict) and "result" in reply
    except OSError:
        return False
    finally:
        with contextlib.suppress(OSError):
            client.close()


def _stop_socket_daemon(sock: str, timeout: float = LIVENESS_TIMEOUT) -> bool:
    """Send ``daemon.stop`` to the daemon listening on ``sock``; True if acked."""
    return is_alive(sock, timeout) and _ask_socket_daemon(sock, STOP_METHOD, timeout)


def _ask_socket_daemon(sock: str, method: str, timeout: float) -> bool:
    """Ask the daemon listening on ``sock`` for something of its process; True if it answered that it does it."""
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(timeout)
    try:
        client.connect(sock)
        stream = client.makefile("rwb")
        write_message(stream, {"jsonrpc": "2.0", "id": 0, "method": method, "params": {}})
        # Report success only on an acknowledged stop, so the CLI does not
        # claim "stopped" for a daemon that never answered.
        reply = read_message(stream)
        return isinstance(reply, dict) and "result" in reply
    except OSError:
        return False
    finally:
        with contextlib.suppress(OSError):
            client.close()


def _wait_until(predicate: Callable[[], bool], timeout: float, interval: float = 0.1) -> bool:
    """Poll ``predicate`` until it is true or ``timeout`` seconds have passed."""
    deadline = time.monotonic() + timeout
    while True:
        if predicate():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


def _daemon_pid(wdir: str) -> Optional[int]:
    try:
        with open(pid_path(wdir), encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def _pid_is_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # Somebody else's process holds the pid; not our daemon, but not proof
        # it is gone either. Treat it as running rather than declare success.
        return True
    except OSError:
        return False
    return True


def wait_until_stopped(
    wdir: str,
    timeout: float = STOP_TIMEOUT,
    liveness_timeout: float = LIVENESS_TIMEOUT,
) -> bool:
    """Block until the daemon serving ``wdir`` is really gone. True if it is.

    A daemon that acknowledged ``daemon.stop`` still has to unwind: finish the
    in-flight call, tear the warm context down, and exit. Both signals are
    checked, because either one alone can lie -- the socket stops answering
    before the process exits, and the pid file is removed by a cleanup handler
    that a crashed daemon never reaches.
    """
    sock = os.path.join(wdir, "socket")
    pid = _daemon_pid(wdir)

    def gone() -> bool:
        if is_alive(sock, liveness_timeout):
            return False
        return pid is None or not _pid_is_running(pid)

    return _wait_until(gone, timeout)


def live_daemon_dirs(
    liveness_timeout: float = LIVENESS_TIMEOUT,
    state_dir: Optional[str] = None,
    include_legacy: bool = False,
) -> List[str]:
    """This user's workspace directories in ``state_dir`` whose daemon is answering right now.

    Enumerated from the filesystem rather than from workspace roots: the
    directory name is a hash of the root, so the roots cannot be recovered from
    it -- and the callers that need this are about to replace or remove the
    installation, which concerns every workspace's daemon and not just one.

    ``state_dir`` is this process's when left out; ``include_legacy`` adds the
    daemons of releases that kept them in `~/.partcad/workspaces/<hash>`
    (`legacy_workspaces_dir`).
    """
    state_dir = state_dir or resolved_state_dir()
    if os.name == "nt":  # pragma: no cover - exercised only on Windows
        return _live_pipe_names(liveness_timeout, state_dir, include_legacy)
    patterns = [os.path.join(user_workspaces_dir(state_dir), "*", "socket")]
    if include_legacy:
        # `<hash>/socket` straight under it: today's layout has a user's
        # directory there, so the two never match each other's sockets.
        patterns.append(os.path.join(legacy_workspaces_dir(), "*", "socket"))
    dirs = []
    for pattern in patterns:
        for sock in sorted(glob.glob(pattern)):
            if is_alive(sock, liveness_timeout):
                dirs.append(os.path.dirname(sock))
    return dirs


def stop_all_daemons(
    timeout: float = STOP_TIMEOUT,
    liveness_timeout: float = LIVENESS_TIMEOUT,
    state_dir: Optional[str] = None,
    include_legacy: bool = True,
) -> List[str]:
    """Stop every daemon of this user in ``state_dir`` and wait for them to be gone.

    ``state_dir`` is this process's when left out, and the daemons of releases
    from before the state directory was honoured are stopped too unless
    ``include_legacy`` is off: they run the files an update replaces just the
    same, and nothing else would find them.

    Returns the endpoints that stopped. One that does not go away within
    ``timeout`` is left out of the result, so the caller can decide what to do:
    it is the one that knows what it is about to do to the files that daemon is
    running from.

    Snapshot-then-act, deliberately. A daemon started after the snapshot is a
    daemon started by a client that has not been told about the update yet, and
    chasing it would mean never terminating; it runs the previous version until
    it is next restarted, which is exactly what the side-by-side install makes
    safe.
    """
    stopped = []
    # And the forwarders, which run from the same files: said nothing of, since they
    # are no daemons, and a client that finds one gone starts another.
    for endpoint in live_forwarders(state_dir):
        stop_forwarder(endpoint)
    if os.name == "nt":  # pragma: no cover - exercised only on Windows
        from partcad_utils.win_pipe import is_pipe_alive

        for pipe in live_daemon_dirs(liveness_timeout, state_dir, include_legacy):
            # `name=pipe` binds this iteration's pipe into the predicate rather
            # than leaving it to read whatever the loop variable holds later.
            def gone(name=pipe):
                return not is_pipe_alive(name, liveness_timeout)

            if stop_pipe_daemon(pipe, liveness_timeout) and _wait_until(gone, timeout):
                stopped.append(pipe)
        return stopped

    for wdir in live_daemon_dirs(liveness_timeout, state_dir, include_legacy):
        if _stop_socket_daemon(os.path.join(wdir, "socket"), liveness_timeout) and wait_until_stopped(
            wdir, timeout, liveness_timeout
        ):
            stopped.append(wdir)
    return stopped


# What a PartCAD service is started as: its executable, wherever an install put
# it (a bundle, a snap, a virtual environment's `bin/`, a console script run by
# its interpreter), or its module run with `python -m`. `--socket` is a daemon
# on POSIX (the launcher forks into it and the fork keeps its command line),
# `--serve-pipe` the separate process a Windows daemon is.
SERVICE_EXECUTABLE = "partcad-json-rpc"
SERVICE_MODULE = "partcad_service_json_rpc"
_DAEMON_FLAGS = ("--socket", "--serve-pipe")


def state_dir_flag(argv: Sequence[str]) -> Optional[str]:
    """The ``--internal-state-dir`` a command line names, if it names one."""
    args = list(argv)
    for index, arg in enumerate(args):
        if arg == "--internal-state-dir" and index + 1 < len(args):
            return args[index + 1]
        if arg.startswith("--internal-state-dir="):
            return arg.split("=", 1)[1]
    return None


def _is_service_daemon(argv: Sequence[str]) -> bool:
    """Whether a command line is a PartCAD daemon (or the launcher about to become one)."""
    args = list(argv)
    if not args or not any(flag in args for flag in _DAEMON_FLAGS):
        return False
    # Either separator, whatever this platform's is.
    names = [ntpath.basename(arg).lower() for arg in args[:2]]
    executables = (SERVICE_EXECUTABLE, SERVICE_EXECUTABLE + ".exe")
    if names[0] in executables:
        return True
    if not names[0].startswith("python"):
        return False
    # A console script, run by the interpreter its first line (or, on Windows,
    # its launcher) names; or the module.
    return (len(names) > 1 and names[1] in executables) or any(
        arg == "-m" and args[index + 1] == SERVICE_MODULE for index, arg in enumerate(args[:-1])
    )


def _process_state_dir(process) -> Optional[str]:
    """The state directory the daemon ``process`` serves from, if it said.

    The flag first, which is how every client of this release starts one; then
    ``PC_INTERNAL_STATE_DIR`` in its environment, for a launcher somebody ran by
    hand. A daemon that said neither resolved its own from this user's
    configuration, which is the directory this process resolves too.
    """
    argv = process.info.get("cmdline") or []
    named = state_dir_flag(argv) or (_ask(process, "environ") or {}).get("PC_INTERNAL_STATE_DIR")
    if not named:
        return None
    named = os.path.expanduser(named)
    if not os.path.isabs(named):
        # Relative to the daemon's working directory, not to ours.
        cwd = _ask(process, "cwd")
        if not cwd:
            return None
        named = os.path.join(cwd, named)
    return os.path.normpath(named)


def _ask(process, what: str):
    """``process.<what>()``, or None where the process (or the platform) will not say."""
    try:
        return getattr(process, what)()
    except Exception:  # psutil.Error -- gone, or not ours to read -- or a platform without it
        return None


def _own_processes() -> Iterable:
    """This user's processes, each with ``info["cmdline"]`` filled in."""
    import psutil

    if os.name != "nt":
        uid = os.getuid()
        attrs = ["pid", "cmdline", "uids"]

        def mine(info) -> bool:
            return info.get("uids") is not None and info["uids"].real == uid

    else:  # pragma: no cover - Windows only
        me = psutil.Process().username()
        attrs = ["pid", "cmdline", "username"]

        def mine(info) -> bool:
            return info.get("username") == me

    for process in psutil.process_iter(attrs):
        if mine(process.info):
            yield process


def daemon_state_dirs() -> List[str]:
    """Every internal state directory a daemon of this user's may be serving from.

    This process's own first -- the one that applies, and the one a daemon that
    said nothing about it resolved too -- then each other one a running daemon
    of this user's was started with, in the order the process table lists them,
    each once. Read from the process table, so it is what is running now: a
    directory nothing runs in is not named, and nothing has to be cleaned up
    after a daemon that died.

    What an update needs, since it replaces the files every one of them runs
    from (`partcad_cli.click.commands.upgrade`).
    """
    found = [os.path.normpath(resolved_state_dir())]
    try:
        for process in _own_processes():
            if not _is_service_daemon(process.info.get("cmdline") or []):
                continue
            state_dir = _process_state_dir(process)
            if state_dir and state_dir not in found:
                found.append(state_dir)
    except Exception as e:  # pragma: no cover - a process table psutil cannot read
        # Not fatal: the directory that applies is still there, and stopping
        # what is in it is what every release before this one did.
        _logger.warning("Could not read the process table for PartCAD daemons: %s", e)
    return found


def stop_pipe_daemon(name: str, timeout: float = LIVENESS_TIMEOUT) -> bool:  # pragma: no cover - Windows only
    """Ask the named-pipe daemon to stop. True if it acknowledged.

    The Windows counterpart of :func:`_stop_socket_daemon`; the pipe server
    honors ``STOP_METHOD`` in `partcad_service_json_rpc.win_pipe`.
    """
    from partcad_utils.win_pipe import STOP_METHOD, pipe_request

    reply = pipe_request(name, STOP_METHOD, timeout)
    return isinstance(reply, dict) and "result" in reply


def _live_pipe_names(
    liveness_timeout: float, state_dir: str, include_legacy: bool
) -> List[str]:  # pragma: no cover - Windows only
    """This user's PartCAD named pipes in ``state_dir`` that answer. Windows exposes them as a directory.

    Told apart by name (`partcad_utils.win_pipe.pipe_basename_prefix`); with
    ``include_legacy``, also those named by releases that hashed the workspace
    root alone.
    """
    from partcad_utils.win_pipe import PIPE_PREFIX, is_legacy_pipe_basename, is_pipe_alive, pipe_basename_prefix

    try:
        names = os.listdir(PIPE_PREFIX)
    except OSError:
        return []
    prefix = pipe_basename_prefix(state_dir)
    pipes = [
        "%s\\%s" % (PIPE_PREFIX, name)
        for name in sorted(names)
        if name.startswith(prefix) or (include_legacy and is_legacy_pipe_basename(name))
    ]
    return [pipe for pipe in pipes if is_pipe_alive(pipe, liveness_timeout)]
