#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for the client/daemon rendezvous: the address, and the liveness probe.

Deliberately free of `partcad_service_json_rpc`: what is checked here is the
*contract* -- an address computed the same way on both sides, and a probe that
believes only an answer. The fake below speaks that contract in twenty lines,
which is the point; if the real daemon ever stopped satisfying it, that is a
break in the contract and not in this test.
"""

import os
import pathlib
import shutil
import socket
import sys
import tempfile
import threading

import pytest

from partcad_utils import workspace
from partcad_utils.framing import read_message, write_message

if not hasattr(socket, "AF_UNIX"):
    pytest.skip("AF_UNIX not available on this platform", allow_module_level=True)


@pytest.fixture
def socket_dir():
    """A directory short enough to hold an AF_UNIX socket path.

    ``sun_path`` is 104 bytes on macOS and 108 on Linux; pytest's ``tmp_path``
    spends most of that before the socket name is appended, so binding under it
    fails with "AF_UNIX path too long".
    """
    path = tempfile.mkdtemp(prefix="pcs", dir="/tmp")
    try:
        yield pathlib.Path(path)
    finally:
        shutil.rmtree(path, ignore_errors=True)


class FakeDaemon:
    """Answers ``rpc.discover`` on a Unix socket, and nothing else."""

    def __init__(self, path):
        self.path = str(path)
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(self.path)
        self._sock.listen(8)
        self._stop = False
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while not self._stop:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            with conn, conn.makefile("rwb") as stream:
                request = read_message(stream)
                if isinstance(request, dict):
                    write_message(stream, {"jsonrpc": "2.0", "id": request.get("id"), "result": {"methods": []}})

    def stop(self):
        self._stop = True
        self._sock.close()


# ---------------------------------------------------------------------------
# Addressing
# ---------------------------------------------------------------------------


def test_workspace_hash_is_deterministic_and_16_hex():
    h = workspace.workspace_hash("/some/root")
    assert h == workspace.workspace_hash("/some/root")
    assert len(h) == 16
    assert all(c in "0123456789abcdef" for c in h)
    assert workspace.workspace_hash("/other") != h


def test_socket_path_lives_under_the_state_directory_and_the_user(tmp_path):
    p = workspace.socket_path("/some/root", str(tmp_path))
    expected = os.path.join(
        str(tmp_path), "workspaces", str(os.getuid()), workspace.workspace_hash("/some/root"), "socket"
    )
    assert p == expected


def test_workspace_dir_is_under_the_user_s_workspaces_dir(tmp_path):
    state = str(tmp_path)
    assert workspace.workspace_dir("/some/root", state).startswith(workspace.user_workspaces_dir(state) + os.sep)
    assert workspace.user_workspaces_dir(state).startswith(workspace.workspaces_dir(state) + os.sep)


def test_two_state_directories_are_two_daemons_for_one_workspace(tmp_path):
    one = workspace.socket_path("/some/root", str(tmp_path / "one"))
    two = workspace.socket_path("/some/root", str(tmp_path / "two"))
    assert one != two


def test_pid_path_sits_beside_the_socket(tmp_path):
    wdir = workspace.workspace_dir("/some/root", str(tmp_path))
    assert workspace.pid_path(wdir) == os.path.join(wdir, "pid")
    assert os.path.dirname(workspace.socket_path("/some/root", str(tmp_path))) == wdir


def test_the_legacy_directory_is_the_one_older_releases_used(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert workspace.legacy_workspaces_dir() == os.path.join(str(tmp_path), ".partcad", "workspaces")


# ---------------------------------------------------------------------------
# Whether a daemon can serve from a state directory
# ---------------------------------------------------------------------------


def test_a_relative_state_directory_is_refused():
    assert "not an absolute path" in workspace.endpoint_problem("relative/state")


def test_a_socket_path_that_does_not_fit_is_refused_and_one_that_does_is_not():
    # The limit, exactly: the longest state directory whose socket path still
    # fits, and one byte more.
    tail = len(workspace.socket_path("/", "/s")) - len("/s")
    longest = "/" + "x" * (workspace.SUN_PATH_MAX - 1 - tail - 1)
    assert len(workspace.socket_path("/", longest)) == workspace.SUN_PATH_MAX - 1
    assert workspace.endpoint_problem(longest) is None
    assert "too long" in workspace.endpoint_problem(longest + "x")


def test_the_user_s_directory_is_created_private(socket_dir):
    path = workspace.prepare_user_dir(str(socket_dir / "state"))
    assert path == workspace.user_workspaces_dir(str(socket_dir / "state"))
    assert os.stat(path).st_mode & 0o777 == 0o700
    # A state directory of one user's own: nobody else has anything to do in it.
    assert os.stat(workspace.workspaces_dir(str(socket_dir / "state"))).st_mode & 0o777 == 0o700


def test_in_a_shared_state_directory_the_workspaces_directory_is_sticky(socket_dir):
    import stat

    state = socket_dir / "state"
    state.mkdir()
    os.chmod(state, 0o2777)
    workspace.prepare_user_dir(str(state))
    mode = os.stat(workspace.workspaces_dir(str(state))).st_mode
    # Every user can make a directory of their own, and nobody can move another's.
    assert mode & 0o777 == 0o777
    assert mode & stat.S_ISVTX
    # Nor `workspaces/` itself: the state directory, this user's, is made sticky too.
    assert os.stat(state).st_mode & stat.S_ISVTX


def test_a_shared_state_directory_of_another_user_s_has_to_be_sticky(socket_dir, monkeypatch):
    import stat

    state = socket_dir / "state"
    state.mkdir()
    os.chmod(state, 0o2777)
    # The mode it got, which is not always the one asked for: only a member of
    # the directory's group may set the set-group-ID bit, and a new directory
    # in macOS's `/tmp` is of group `wheel`, whatever this user's groups are.
    mode = stat.S_IMODE(os.stat(state).st_mode)
    assert mode & ~stat.S_ISGID == 0o777
    # Pretend to be someone else: the directory is then another user's, which
    # this one cannot set the bit on.
    other = os.getuid() + 1
    monkeypatch.setattr(workspace.os, "getuid", lambda: other)
    problem = workspace.endpoint_problem(str(state))
    assert "%s can be written to by other users and is not sticky (mode %o)" % (state, mode) in problem
    assert "chmod 3770" in problem
    with pytest.raises(workspace.EndpointError, match="is not sticky"):
        workspace.prepare_user_dir(str(state))

    os.chmod(state, 0o3777)
    assert "is not sticky" not in (workspace.endpoint_problem(str(state)) or "")


def test_a_shared_workspaces_directory_of_another_user_s_has_to_be_sticky(socket_dir, monkeypatch):
    state = socket_dir / "state"
    shared = state / "workspaces"
    shared.mkdir(parents=True)
    os.chmod(state, 0o3777)
    os.chmod(shared, 0o777)
    other = os.getuid() + 1
    monkeypatch.setattr(workspace.os, "getuid", lambda: other)
    assert "%s can be written to by other users and is not sticky" % shared in workspace.endpoint_problem(str(state))


def test_a_state_directory_that_cannot_be_made_sticky_is_refused(socket_dir, monkeypatch):
    state = socket_dir / "state"
    state.mkdir()
    os.chmod(state, 0o777)
    # This user's, so no problem yet: the launcher is to set the bit.
    assert workspace.endpoint_problem(str(state)) is None
    fchmod = os.fchmod

    def refuse(fd, mode):
        if os.path.samestat(os.fstat(fd), os.stat(state)):
            raise PermissionError(1, "Operation not permitted", str(state))
        return fchmod(fd, mode)

    monkeypatch.setattr(workspace.os, "fchmod", refuse)
    with pytest.raises(workspace.EndpointError, match="is not sticky"):
        workspace.prepare_user_dir(str(state))


def test_a_directory_of_this_user_s_that_is_only_readable_is_closed_not_refused(socket_dir):
    state = str(socket_dir / "state")
    path = workspace.user_workspaces_dir(state)
    os.makedirs(path, mode=0o755)
    os.chmod(path, 0o755)
    assert workspace.endpoint_problem(state) is None
    workspace.prepare_user_dir(state)
    assert os.stat(path).st_mode & 0o777 == 0o700


def test_a_directory_others_can_write_to_is_refused(socket_dir):
    state = str(socket_dir / "state")
    path = workspace.user_workspaces_dir(state)
    os.makedirs(path)
    os.chmod(path, 0o777)
    assert "written to by other users" in workspace.endpoint_problem(state)


def test_a_symbolic_link_is_refused(socket_dir):
    state = socket_dir / "state"
    target = socket_dir / "somewhere"
    target.mkdir(mode=0o700)
    (state / "workspaces").mkdir(parents=True)
    os.symlink(str(target), workspace.user_workspaces_dir(str(state)))
    assert "symbolic link" in workspace.endpoint_problem(str(state))
    with pytest.raises(workspace.EndpointError):
        workspace.prepare_user_dir(str(state))


def test_a_directory_that_cannot_be_read_is_refused(socket_dir, monkeypatch):
    state = str(socket_dir / "state")
    path = workspace.user_workspaces_dir(state)
    lstat = os.lstat

    def refuse(target, *args, **kwargs):
        if os.fspath(target) == path:
            raise PermissionError(13, "Permission denied", path)
        return lstat(target, *args, **kwargs)

    monkeypatch.setattr(workspace.os, "lstat", refuse)
    assert "cannot be read" in workspace.endpoint_problem(state)


def test_a_shared_workspaces_directory_that_lost_its_sticky_bit_gets_it_back(socket_dir):
    import stat

    state = socket_dir / "state"
    shared = state / "workspaces"
    shared.mkdir(parents=True)
    os.chmod(shared, 0o777)
    workspace.prepare_user_dir(str(state))
    assert os.stat(shared).st_mode & stat.S_ISVTX


def test_a_daemon_directory_that_cannot_be_created_is_refused(socket_dir, monkeypatch):
    state = str(socket_dir / "state")
    mkdir = os.mkdir

    def refuse(target, *args, **kwargs):
        # Made relative to the descriptor of `workspaces/`, by its name.
        if os.fspath(target) == workspace.user_component() and kwargs.get("dir_fd") is not None:
            raise PermissionError(13, "Permission denied", target)
        return mkdir(target, *args, **kwargs)

    monkeypatch.setattr(workspace.os, "mkdir", refuse)
    with pytest.raises(workspace.EndpointError, match="cannot create the daemon directory"):
        workspace.prepare_user_dir(state)


def _swap_around_creating_the_user_s_directory(socket_dir, monkeypatch, replace, after=False):
    """Run ``replace(state)`` just before (or after) the launcher creates this user's directory: a race, lost on purpose."""
    state = socket_dir / "state"
    mkdir = os.mkdir

    def racing(target, *args, **kwargs):
        ours = os.fspath(target) in (workspace.user_component(), workspace.user_workspaces_dir(str(state)))
        if ours and not after:
            replace(state)
        result = mkdir(target, *args, **kwargs)
        if ours and after:
            replace(state)
        return result

    monkeypatch.setattr(workspace.os, "mkdir", racing)
    return str(state)


def test_a_daemon_directory_that_changed_under_it_is_refused(socket_dir, monkeypatch):
    """Between the first look and the directory being made, a link to a file of this user's was put there."""
    victim = socket_dir / "victim"
    victim.write_text("precious")
    os.chmod(victim, 0o644)

    def link(state):
        os.symlink(str(victim), str(state / "workspaces" / workspace.user_component()))

    state = _swap_around_creating_the_user_s_directory(socket_dir, monkeypatch, link)
    with pytest.raises(workspace.EndpointError, match="a symbolic link is refused"):
        workspace.prepare_user_dir(state)
    # Refused without anything done through the link.
    assert os.stat(victim).st_mode & 0o7777 == 0o644
    assert victim.read_text() == "precious"


def test_a_workspaces_directory_replaced_during_setup_does_not_redirect_a_chmod(socket_dir, monkeypatch):
    """`workspaces/` renamed away, between this user's directory being made and its mode set, and a tree put
    in its place whose `<uid>` is a link to a file of this user's.

    The directories are made and closed through descriptors of the ones that
    were opened, so the setup goes on in the directory that was renamed, and the
    file the link points at keeps its mode.
    """
    victim = socket_dir / "victim"
    victim.write_text("precious")
    os.chmod(victim, 0o644)

    def replace(state):
        os.rename(str(state / "workspaces"), str(state / "moved"))
        (state / "workspaces").mkdir()
        os.symlink(str(victim), str(state / "workspaces" / workspace.user_component()))

    state = _swap_around_creating_the_user_s_directory(socket_dir, monkeypatch, replace, after=True)
    workspace.prepare_user_dir(state)
    assert os.stat(victim).st_mode & 0o7777 == 0o644
    moved = os.path.join(state, "moved", workspace.user_component())
    assert os.stat(moved).st_mode & 0o777 == 0o700


def test_a_directory_another_user_owns_is_refused(socket_dir, monkeypatch):
    state = str(socket_dir / "state")
    os.makedirs(workspace.user_workspaces_dir(state), mode=0o700)
    # Pretend to be someone else: what is checked is the owner against this
    # user, and changing the owner for real needs root.
    other = os.getuid() + 1
    monkeypatch.setattr(workspace.os, "getuid", lambda: other)
    monkeypatch.setattr(workspace, "user_component", lambda: str(other - 1))
    assert "belongs to user" in workspace.endpoint_problem(state)


def test_determine_root_path_walks_up_to_the_topmost_partcad_yaml(tmp_path):
    root = tmp_path / "proj"
    sub = root / "a" / "b"
    sub.mkdir(parents=True)
    (root / "partcad.yaml").write_text("desc: test\n")
    (root / "a" / "partcad.yaml").write_text("desc: nested\n")
    assert workspace.determine_root_path(str(sub)) == str(root.resolve())


def test_determine_root_path_without_partcad_yaml_is_the_directory_itself(tmp_path):
    d = tmp_path / "plain"
    d.mkdir()
    assert workspace.determine_root_path(str(d)) == str(d.resolve())


def test_determine_root_path_from_a_file_uses_its_directory(tmp_path):
    f = tmp_path / "partcad.yaml"
    f.write_text("desc: test\n")
    assert workspace.determine_root_path(str(f)) == str(tmp_path.resolve())


# ---------------------------------------------------------------------------
# Liveness
# ---------------------------------------------------------------------------


def test_is_alive_false_when_socket_absent(tmp_path):
    assert workspace.is_alive(str(tmp_path / "nope")) is False


def test_is_alive_false_when_socket_file_is_stale(socket_dir):
    """A socket file outlives a daemon that was killed; only an answer counts."""
    stale = socket_dir / "socket"
    stale.write_text("")  # a plain file, nothing listening
    assert workspace.is_alive(str(stale)) is False


def test_is_alive_true_when_something_answers(socket_dir):
    fake = FakeDaemon(socket_dir / "socket")
    try:
        assert workspace.is_alive(fake.path) is True
    finally:
        fake.stop()


def test_is_listening_false_when_socket_absent(tmp_path):
    assert workspace.is_listening(str(tmp_path / "nope")) is False


def test_is_listening_false_when_the_daemon_is_gone(socket_dir):
    """A socket file left behind by a daemon that was killed refuses the connection."""
    path = str(socket_dir / "socket")
    gone = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    gone.bind(path)
    gone.listen(1)
    gone.close()  # the file stays; nothing listens on it
    assert os.path.exists(path)
    assert workspace.is_listening(path) is False


def test_a_busy_daemon_is_listening_though_it_does_not_answer(socket_dir):
    """The case 'is_alive' cannot tell from a dead one, and a launcher must.

    Bound and listening, but never accepting: what a daemon looks like while it
    serves somebody else's long request, or while it is still building its
    session. It is not alive by the probe's standard and must not be replaced.
    """
    path = str(socket_dir / "socket")
    busy = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    busy.bind(path)
    busy.listen(8)
    try:
        assert workspace.is_alive(path, timeout=0.2) is False
        assert workspace.is_listening(path, timeout=0.2) is True
    finally:
        busy.close()


# ---------------------------------------------------------------------------
# Who is at the other end of a connection, asked of the kernel.
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not hasattr(socket, "SO_PEERCRED") and sys.platform != "darwin", reason="no peer credentials here")
def test_peer_uid_is_this_user_for_a_socket_this_process_made():
    one, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        assert workspace.peer_uid(one) == os.geteuid()
        assert workspace.peer_problem(one, "/the/socket") is None
    finally:
        one.close()
        other.close()


def test_peer_uid_says_nothing_where_the_platform_does_not(monkeypatch):
    class Unanswering:
        def getsockopt(self, *args):
            raise OSError("not supported")

    assert workspace.peer_uid(Unanswering()) is None
    # And a daemon whose user cannot be told is refused: the path's checks
    # alone cannot rule out a socket somebody else put there.
    monkeypatch.setattr(workspace, "peer_uid", lambda sock: None)
    assert "cannot tell which user runs the PartCAD daemon at /the/socket" in workspace.peer_problem(
        object(), "/the/socket"
    )


def test_peer_uid_on_a_platform_with_neither_option(monkeypatch):
    monkeypatch.delattr(socket, "SO_PEERCRED", raising=False)
    monkeypatch.setattr(workspace.sys, "platform", "sunos5")
    assert workspace.peer_uid(object()) is None


def test_a_daemon_another_user_runs_is_named_as_such(monkeypatch):
    monkeypatch.setattr(workspace, "peer_uid", lambda sock: os.geteuid() + 1)
    problem = workspace.peer_problem(object(), "/the/socket")
    assert "/the/socket runs as user %d, not as this user (%d)" % (os.geteuid() + 1, os.geteuid()) in problem


# ---------------------------------------------------------------------------
# The daemon's directory, opened and checked once, and written through that.
# ---------------------------------------------------------------------------


def _daemon_dir(socket_dir):
    state = str(socket_dir / "state")
    workspace.prepare_user_dir(state)
    return state, workspace.workspace_dir("/some/root", state)


def test_open_daemon_dir_creates_the_workspace_s_directory_private(socket_dir):
    state, wdir = _daemon_dir(socket_dir)
    directory = workspace.open_daemon_dir(state, wdir)
    try:
        assert directory.path == wdir
        assert os.stat(wdir).st_mode & 0o777 == 0o700
        assert os.path.samestat(os.fstat(directory.fd), os.stat(wdir))
        assert directory.file("partcad.log") == (directory.fd, "partcad.log", os.path.join(wdir, "partcad.log"))
    finally:
        directory.close()


def test_open_daemon_dir_closes_a_directory_of_this_user_s_that_others_could_write(socket_dir):
    state, wdir = _daemon_dir(socket_dir)
    os.makedirs(wdir)
    os.chmod(wdir, 0o777)
    workspace.open_daemon_dir(state, wdir).close()
    assert os.stat(wdir).st_mode & 0o777 == 0o700


def test_open_daemon_dir_refuses_one_it_cannot_close(socket_dir, monkeypatch):
    state, wdir = _daemon_dir(socket_dir)
    os.makedirs(wdir)
    os.chmod(wdir, 0o777)
    monkeypatch.setattr(workspace.os, "fchmod", lambda fd, mode: None)
    with pytest.raises(workspace.EndpointError, match="can be written to by other users"):
        workspace.open_daemon_dir(state, wdir)


def test_open_daemon_dir_refuses_a_symbolic_link(socket_dir):
    state, wdir = _daemon_dir(socket_dir)
    elsewhere = socket_dir / "elsewhere"
    elsewhere.mkdir(mode=0o700)
    os.symlink(str(elsewhere), wdir)
    with pytest.raises(workspace.EndpointError, match="a symbolic link is refused"):
        workspace.open_daemon_dir(state, wdir)


def test_open_daemon_dir_refuses_another_user_s_directory(socket_dir, monkeypatch):
    state, wdir = _daemon_dir(socket_dir)
    other = os.getuid() + 1
    monkeypatch.setattr(workspace.os, "getuid", lambda: other)
    with pytest.raises(workspace.EndpointError, match="belongs to user"):
        workspace.open_daemon_dir(state, wdir)


def test_open_daemon_dir_refuses_what_is_not_a_daemon_directory(socket_dir):
    state = str(socket_dir / "state")
    with pytest.raises(workspace.EndpointError, match="is not in the internal state directory"):
        workspace.open_daemon_dir(state, str(socket_dir / "elsewhere" / "a" / "b"))
    with pytest.raises(workspace.EndpointError, match="cannot be opened"):
        workspace.open_daemon_dir(state, workspace.workspace_dir("/some/root", state))


def test_a_directory_renamed_after_the_check_does_not_redirect_a_write(socket_dir):
    """The attack: `workspaces/` renamed away, a tree put in its place, `pid` a link to a file of this user's."""
    state, wdir = _daemon_dir(socket_dir)
    directory = workspace.open_daemon_dir(state, wdir)
    victim = socket_dir / "victim"
    victim.write_text("precious")
    try:
        os.rename(os.path.join(state, "workspaces"), os.path.join(state, "moved"))
        os.makedirs(wdir)
        os.symlink(str(victim), os.path.join(wdir, "pid"))

        fd = directory.open_fd("pid", os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        with open(fd, "w") as f:
            f.write("4242")
    finally:
        directory.close()
    assert victim.read_text() == "precious"
    moved = os.path.join(state, "moved", os.path.relpath(wdir, os.path.join(state, "workspaces")))
    assert pathlib.Path(moved, "pid").read_text() == "4242"


def test_a_link_in_the_daemon_directory_is_not_followed(socket_dir):
    import errno

    state, wdir = _daemon_dir(socket_dir)
    directory = workspace.open_daemon_dir(state, wdir)
    victim = socket_dir / "victim"
    victim.write_text("precious")
    os.symlink(str(victim), os.path.join(wdir, "daemon.log"))
    try:
        with pytest.raises(OSError) as raised:
            directory.open_fd("daemon.log", os.O_WRONLY | os.O_APPEND | os.O_CREAT)
        assert raised.value.errno in (errno.ELOOP, errno.EMLINK, errno.EFTYPE if hasattr(errno, "EFTYPE") else 0)
        directory.unlink("daemon.log")
        assert not os.path.lexists(os.path.join(wdir, "daemon.log"))
    finally:
        directory.close()
    assert victim.read_text() == "precious"
