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
    path = workspace.user_workspaces_dir(state)
    mkdir = os.mkdir

    def refuse(target, *args, **kwargs):
        if os.fspath(target) == path:
            raise PermissionError(13, "Permission denied", path)
        return mkdir(target, *args, **kwargs)

    monkeypatch.setattr(workspace.os, "mkdir", refuse)
    with pytest.raises(workspace.EndpointError, match="cannot create the daemon directory"):
        workspace.prepare_user_dir(state)


def test_a_daemon_directory_that_changed_under_it_is_refused(socket_dir, monkeypatch):
    # Checked again once it exists: between the first look and the directory
    # being made, another process can have put something else there.
    answers = iter([None, "the daemon directory is not a directory"])
    monkeypatch.setattr(workspace, "_user_dir_problem", lambda path: next(answers))
    with pytest.raises(workspace.EndpointError, match="is not a directory"):
        workspace.prepare_user_dir(str(socket_dir / "state"))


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
