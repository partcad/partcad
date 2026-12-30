#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for the client's half of daemon handling.

Stopping a daemon, knowing it has actually gone, and finding the ones running on
this machine. `pc upgrade` replaces the files every one of them is executing, so
"it acknowledged the stop" is not good enough: this is what makes the difference
between asking and knowing.

The daemon here is a fake that speaks the protocol -- `rpc.discover` and
`daemon.stop` -- rather than the real service, so this package's tests do not
depend on the package it talks to. The real pairing is covered by
`tests/partcad_service_json_rpc/test_daemon_e2e.py`.
"""

import os
import pathlib
import shutil
import socket
import tempfile
import threading

import pytest

from partcad_client import daemon
from partcad_utils.framing import read_message, write_message

if not hasattr(socket, "AF_UNIX"):
    pytest.skip("AF_UNIX not available on this platform", allow_module_level=True)


class FakeDaemon:
    """Answers ``rpc.discover``, and stops when told to -- like the real one.

    Optionally ignores ``daemon.stop`` (``obstinate=True``), which is the case
    the update has to survive rather than hang on.

    It writes no pid file. A real daemon is its own process, so its pid dies with
    it; this one lives inside the test process, whose pid never dies -- writing
    it would make `wait_until_stopped` wait for the test itself to exit. The pid
    half of the check is exercised on its own below, where the value written is
    the point.
    """

    def __init__(self, wdir, obstinate=False, older=False):
        # One of a release that knows no 'daemon.restart'.
        self.older, self.asked_to_restart = older, False
        self.wdir = str(wdir)
        os.makedirs(self.wdir, exist_ok=True)
        self.path = os.path.join(self.wdir, "socket")
        self.obstinate = obstinate
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(self.path)
        self._sock.listen(8)
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while not self._stopped.is_set():
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            with conn, conn.makefile("rwb") as stream:
                request = read_message(stream)
                if not isinstance(request, dict):
                    continue
                if request.get("method") == "daemon.stop" and not self.obstinate:
                    write_message(stream, {"jsonrpc": "2.0", "id": request.get("id"), "result": {"stopped": True}})
                    self.stop()
                    return
                if request.get("method") == "daemon.restart":
                    self.asked_to_restart = True
                    if self.older:
                        error = {"code": -32601, "message": "Method not found"}
                        write_message(stream, {"jsonrpc": "2.0", "id": request.get("id"), "error": error})
                        continue
                    os.unlink(self.path)
                    write_message(stream, {"jsonrpc": "2.0", "id": request.get("id"), "result": {"restarting": True}})
                    self.stop()
                    return
                write_message(stream, {"jsonrpc": "2.0", "id": request.get("id"), "result": {"methods": []}})

    def stop(self):
        self._stopped.set()
        try:
            self._sock.close()
        except OSError:
            pass


@pytest.fixture
def home(monkeypatch):
    """A short HOME under /tmp, so AF_UNIX paths stay under the ~108-char limit.

    Its `.partcad` is this process's internal state directory too: that is where
    a client looks for daemons now (`partcad_utils.workspace`), and the
    configuration resolved it once, from the `HOME` the tests started with.
    """
    from partcad_utils.user_config import user_config

    path = tempfile.mkdtemp(prefix="pch", dir="/tmp")
    monkeypatch.setenv("HOME", path)
    monkeypatch.setattr(user_config, "internal_state_dir", os.path.join(path, ".partcad"))
    try:
        yield pathlib.Path(path)
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _state_dir() -> str:
    return daemon.resolved_state_dir()


def _workspace(index: int, state_dir: str = None) -> str:
    return os.path.join(daemon.user_workspaces_dir(state_dir or _state_dir()), "%016x" % index)


def _legacy_workspace(index: int) -> str:
    return os.path.join(daemon.legacy_workspaces_dir(), "%016x" % index)


# ---------------------------------------------------------------------------
# Waiting for a daemon to actually be gone
# ---------------------------------------------------------------------------


def test_wait_until_stopped_returns_immediately_when_nothing_is_running(home):
    wdir = _workspace(1)
    os.makedirs(wdir, exist_ok=True)
    assert daemon.wait_until_stopped(wdir, timeout=1.0) is True


def test_wait_until_stopped_is_false_while_a_daemon_is_serving(home):
    fake = FakeDaemon(_workspace(1))
    try:
        assert daemon.wait_until_stopped(fake.wdir, timeout=0.5) is False
    finally:
        fake.stop()


def test_wait_until_stopped_is_false_while_the_pid_is_still_alive(home):
    """The socket goes quiet before the process exits; both signals are checked."""
    wdir = _workspace(1)
    os.makedirs(wdir, exist_ok=True)
    with open(os.path.join(wdir, "pid"), "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    assert daemon.wait_until_stopped(wdir, timeout=0.5) is False


def test_wait_until_stopped_ignores_a_stale_pid_file(home):
    # A daemon killed outright never runs its cleanup handler, so the pid file
    # outlives it. Waiting forever on that would block every future update.
    wdir = _workspace(1)
    os.makedirs(wdir, exist_ok=True)
    with open(os.path.join(wdir, "pid"), "w", encoding="utf-8") as f:
        f.write("2147483646")
    assert daemon.wait_until_stopped(wdir, timeout=1.0) is True


# ---------------------------------------------------------------------------
# Stopping one, and stopping all
# ---------------------------------------------------------------------------


def test_stop_daemon_waits_for_the_daemon_to_be_gone(home, monkeypatch):
    root = "/some/root"
    monkeypatch.setattr(daemon, "determine_root_path", lambda *a, **kw: root)
    fake = FakeDaemon(os.path.dirname(daemon.socket_path(root, _state_dir())))
    try:
        assert daemon.stop_daemon(root, wait=10.0) is True
        assert daemon.is_alive(fake.path) is False
    finally:
        fake.stop()


def test_stop_daemon_is_false_when_nothing_is_running(home, monkeypatch):
    monkeypatch.setattr(daemon, "determine_root_path", lambda *a, **kw: "/nothing/here")
    assert daemon.stop_daemon() is False


def test_live_daemon_dirs_finds_every_serving_daemon(home):
    fakes = [FakeDaemon(_workspace(i)) for i in range(3)]
    try:
        assert daemon.live_daemon_dirs() == sorted(f.wdir for f in fakes)
    finally:
        for fake in fakes:
            fake.stop()


def test_live_daemon_dirs_ignores_a_stale_socket(home):
    wdir = _workspace(1)
    os.makedirs(wdir, exist_ok=True)
    pathlib.Path(wdir, "socket").write_text("")  # nothing listening
    assert daemon.live_daemon_dirs() == []


def test_live_daemon_dirs_is_empty_without_a_workspaces_directory(home):
    assert daemon.live_daemon_dirs() == []


def test_stop_all_daemons_stops_every_workspace(home):
    """The requirement: an update replaces files all of them are executing."""
    fakes = [FakeDaemon(_workspace(i)) for i in range(3)]
    try:
        stopped = daemon.stop_all_daemons(timeout=10.0)
        assert sorted(stopped) == sorted(f.wdir for f in fakes)
        assert daemon.live_daemon_dirs() == []
    finally:
        for fake in fakes:
            fake.stop()


def test_stop_all_daemons_reports_only_the_ones_that_went(home):
    """A daemon that ignores the stop must not be counted as stopped."""
    willing = FakeDaemon(_workspace(0))
    obstinate = FakeDaemon(_workspace(1), obstinate=True)
    try:
        # Three seconds, not one: the obstinate daemon costs the whole of it
        # whatever it is, and the willing one has to be seen gone within it on
        # a runner that may be busy with other work.
        stopped = daemon.stop_all_daemons(timeout=3.0)
        assert stopped == [willing.wdir]
    finally:
        willing.stop()
        obstinate.stop()


def test_stop_all_daemons_is_a_no_op_without_daemons(home):
    assert daemon.stop_all_daemons(timeout=1.0) == []


def test_stop_daemon_looks_in_the_state_directory_it_is_given(home, monkeypatch):
    root = "/some/root"
    other = os.path.join(str(home), "other")
    fake = FakeDaemon(os.path.dirname(daemon.socket_path(root, other)))
    try:
        assert daemon.stop_daemon(root) is False
        assert daemon.is_alive(fake.path) is True
        assert daemon.stop_daemon(root, wait=10.0, state_dir=other) is True
    finally:
        fake.stop()


def test_all_is_the_daemons_of_one_state_directory(home):
    """`--all` is this user's daemons where the state directory says, not every one on the machine."""
    here = FakeDaemon(_workspace(0))
    elsewhere = FakeDaemon(_workspace(1, os.path.join(str(home), "other")))
    try:
        assert daemon.stop_all_daemons(timeout=10.0) == [here.wdir]
        assert daemon.is_alive(elsewhere.path) is True
    finally:
        here.stop()
        elsewhere.stop()


def test_all_includes_the_daemons_older_releases_kept_in_the_home_directory(home):
    """Until no release that kept them in `~/.partcad/workspaces/<hash>` can still be running."""
    legacy = FakeDaemon(_legacy_workspace(7))
    try:
        assert daemon.live_daemon_dirs() == []
        assert daemon.live_daemon_dirs(include_legacy=True) == [legacy.wdir]
        assert daemon.stop_all_daemons(timeout=10.0) == [legacy.wdir]
    finally:
        legacy.stop()


def test_the_addressing_is_the_one_from_partcad_utils():
    """Re-exported, not reimplemented: two copies are two things to disagree."""
    from partcad_utils import workspace

    assert daemon.socket_path is workspace.socket_path
    assert daemon.workspace_hash is workspace.workspace_hash
    assert daemon.determine_root_path is workspace.determine_root_path
    assert daemon.is_alive is workspace.is_alive


# ---------------------------------------------------------------------------
# Daemons in other state directories, found from the process table.
#
# `pc upgrade` replaces the files every daemon of this user's runs from,
# whichever state directory it was started in, so it has to find the ones in
# directories nobody named -- from the command line each one was started with.
# ---------------------------------------------------------------------------


class _Process:
    """Shaped like a ``psutil.Process`` from ``process_iter``."""

    def __init__(self, cmdline, environ=None, cwd=None):
        self.info = {"cmdline": cmdline}
        self._environ = environ
        self._cwd = cwd

    def environ(self):
        if self._environ is None:
            raise PermissionError("not ours to read")
        return self._environ

    def cwd(self):
        if self._cwd is None:
            raise PermissionError("not ours to read")
        return self._cwd


@pytest.mark.parametrize(
    "argv, expected",
    [
        (["partcad-json-rpc", "--socket", "--internal-state-dir", "/s"], "/s"),
        (["partcad-json-rpc", "--socket", "--internal-state-dir=/s"], "/s"),
        (["partcad-json-rpc", "--socket"], None),
        (["partcad-json-rpc", "--socket", "--internal-state-dir"], None),
    ],
)
def test_state_dir_flag(argv, expected):
    assert daemon.state_dir_flag(argv) == expected


@pytest.mark.parametrize(
    "argv",
    [
        ["/opt/partcad/partcad-json-rpc", "--socket"],
        ["C:\\PartCAD\\partcad-json-rpc.exe", "--serve-pipe", "x"],
        ["/venv/bin/python", "/venv/bin/partcad-json-rpc", "--socket"],
        ["C:\\venv\\python.exe", "C:\\venv\\Scripts\\partcad-json-rpc.exe", "--serve-pipe", "x"],
        ["/usr/bin/python3", "-m", "partcad_service_json_rpc", "--socket", "--internal-state-dir", "/s"],
    ],
)
def test_every_way_a_daemon_is_started_is_recognised(argv):
    assert daemon._is_service_daemon(argv)


@pytest.mark.parametrize(
    "argv",
    [
        # The one-shot service a client falls back on is not a daemon.
        ["/opt/partcad/partcad-json-rpc", "--stdio"],
        # Nor is something else that happens to be passed the flag.
        ["/usr/bin/python3", "-m", "something_else", "--socket"],
        ["/usr/bin/vim", "partcad-json-rpc", "--socket"],
        ["/usr/bin/python3", "--socket", "-m"],
        [],
    ],
)
def test_other_processes_are_not_daemons(argv):
    assert not daemon._is_service_daemon(argv)


def test_daemon_state_dirs_starts_with_this_process_s_own(monkeypatch, tmp_path):
    from partcad_utils.user_config import user_config

    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path / "mine"))
    monkeypatch.setattr(
        daemon,
        "_own_processes",
        lambda: [
            _Process(["partcad-json-rpc", "--socket", "--internal-state-dir", str(tmp_path / "other")]),
            # Twice, in two spellings: one directory, stopped once.
            _Process(["partcad-json-rpc", "--socket", "--internal-state-dir=%s/" % (tmp_path / "other")]),
            # This process's own, named by a daemon: already there.
            _Process(["partcad-json-rpc", "--socket", "--internal-state-dir", str(tmp_path / "mine")]),
            # Not a daemon.
            _Process(["partcad-json-rpc", "--stdio", "--internal-state-dir", str(tmp_path / "stdio")]),
        ],
    )
    assert daemon.daemon_state_dirs() == [str(tmp_path / "mine"), str(tmp_path / "other")]


def test_a_daemon_without_the_flag_is_read_from_its_environment(monkeypatch, tmp_path):
    from partcad_utils.user_config import user_config

    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path / "mine"))
    monkeypatch.setattr(
        daemon,
        "_own_processes",
        lambda: [
            _Process(["partcad-json-rpc", "--socket"], environ={"PC_INTERNAL_STATE_DIR": str(tmp_path / "env")}),
            # Relative: to the daemon's working directory, not to ours.
            _Process(["partcad-json-rpc", "--socket", "--internal-state-dir", "rel"], cwd=str(tmp_path / "ws")),
            # Relative, from a process that will not say where it is: skipped.
            _Process(["partcad-json-rpc", "--socket", "--internal-state-dir", "lost"]),
            # Said nothing, and its environment is not ours to read: it resolved
            # the same directory this process did.
            _Process(["partcad-json-rpc", "--socket"]),
            _Process(["partcad-json-rpc", "--socket"], environ={}),
        ],
    )
    assert daemon.daemon_state_dirs() == [
        str(tmp_path / "mine"),
        str(tmp_path / "env"),
        str(tmp_path / "ws" / "rel"),
    ]


@pytest.mark.skipif(os.name == "nt", reason="POSIX process table")
def test_daemon_state_dirs_reads_the_real_process_table(tmp_path):
    """A process started the way a daemon is, found by the real scan.

    A script named like the service's console script, run by its interpreter --
    which is how a virtual environment's `partcad-json-rpc` appears in the
    table -- that only sleeps.
    """
    import subprocess
    import sys
    import time

    script = tmp_path / "partcad-json-rpc"
    script.write_text("import time\ntime.sleep(60)\n")
    state = str(tmp_path / "elsewhere")
    process = subprocess.Popen([sys.executable, str(script), "--socket", "--internal-state-dir", state])
    try:
        deadline = time.monotonic() + 30
        while state not in daemon.daemon_state_dirs():
            assert time.monotonic() < deadline, "the process table never listed %s" % state
            time.sleep(0.1)
    finally:
        process.kill()
        process.wait()


@pytest.mark.parametrize("older", [False, True])
def test_a_daemon_makes_way_for_another(home, older):
    """`pc daemon restart`: it listens no more once this answers, one that cannot be asked being stopped instead."""
    root = str(home / "robot")
    os.makedirs(root)
    assert daemon.restart_daemon(root) is False
    running = FakeDaemon(os.path.dirname(daemon.socket_path(root, _state_dir())), older=older)
    try:
        assert daemon.restart_daemon(root) is True
        # It answers, and then it goes.
        assert running.asked_to_restart and running._stopped.wait(10)
        assert daemon.restart_daemon(root) is False
    finally:
        running.stop()
