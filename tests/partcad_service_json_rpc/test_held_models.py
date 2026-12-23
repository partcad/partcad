#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The copies of models a daemon holds for sections do not outlive it (review R5 of the N re-check).

They were kept in the system's temporary directory and removed only at exit, so
a daemon killed - SIGKILL, the OOM killer, a test worker torn down - left them
there for good: up to four a daemon, thirty-two after one parallel test run.
Each serving process keeps them in a directory of its own under its workspace's
daemon directory in the state directory ('workspace.HELD_MODELS_DIR'), held in
use as a record is while it lives; one nobody holds is a dead process's, and
whoever finds it removes it - a daemon as it starts, a process as it makes its
own, and 'pc system prune'.
"""

import logging
import os
import subprocess
import sys
import textwrap
import types

import pytest

import partcad as pc
from partcad_service_json_rpc.core import operations
from partcad_utils import workspace

# A process that makes its own directory of copies, holds one copy in it, says
# where, and waits to be killed.
_HOLDER = textwrap.dedent("""
    import os, sys, time, types
    from partcad_service_json_rpc.core import operations
    import partcad as pc
    ctx = types.SimpleNamespace(
        user_config=types.SimpleNamespace(internal_state_dir=sys.argv[1]), root_path=sys.argv[2]
    )
    source = os.path.join(sys.argv[2], "model.glb")
    held = operations._hold_cae_model(pc, source, "glb", types.SimpleNamespace(), ctx)
    print(held, flush=True)
    time.sleep(600)
    """)


_SOURCE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(operations.__file__))))


@pytest.fixture
def place(tmp_path, monkeypatch):
    """A state directory and a workspace with a model in it, and this process holding no directory of copies yet."""
    monkeypatch.setattr(operations, "_MODELS", {"directory": None, "held": None})
    state = tmp_path / "state"
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "model.glb").write_bytes(b"glTF" + bytes(60))
    ctx = types.SimpleNamespace(user_config=types.SimpleNamespace(internal_state_dir=str(state)), root_path=str(root))
    yield types.SimpleNamespace(state=str(state), root=str(root), ctx=ctx)
    operations._release_models_directory(pc)


def _models(place) -> str:
    return workspace.held_models_dir(workspace.workspace_dir(place.root, place.state))


def _holder(place):
    """A process holding a copy, and the copy's path, once it has said it."""
    process = subprocess.Popen(
        [sys.executable, "-c", _HOLDER, place.state, place.root],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        # The PartCAD under test, whatever this process's environment said (as 'test_result_daemon_memory' does).
        env=dict(os.environ, PC_TELEMETRY_TYPE="none", PYTHONPATH=_SOURCE),
    )
    held = process.stdout.readline().strip()
    assert held, process.stderr.read() if process.poll() is not None else "no path said"
    return process, held


def _kill(process) -> None:
    process.kill()
    process.wait(timeout=60)
    process.stdout.close()
    process.stderr.close()


def test_a_copy_is_kept_in_the_process_s_own_directory_under_its_workspace_s_daemon_directory(place):
    held = operations._hold_cae_model(
        pc, os.path.join(place.root, "model.glb"), "glb", types.SimpleNamespace(), place.ctx
    )
    own = operations._MODELS["directory"]
    assert os.path.dirname(own) == _models(place)
    assert os.path.basename(own).startswith("%d-" % os.getpid())
    assert str(held).startswith(own + os.sep) and os.path.isfile(held)
    # Removed with the directory as this process ends (its hold let go first).
    operations._release_models_directory(pc)
    assert not os.path.exists(own) and os.listdir(_models(place)) == []


def test_what_a_killed_process_left_goes_and_what_a_live_one_holds_stays(place):
    dead, dead_copy = _holder(place)
    live, live_copy = _holder(place)
    try:
        _kill(dead)
        assert os.path.isfile(dead_copy), "a killed process removes nothing of its own"
        # The first copy this process holds sweeps beside its own directory first.
        operations._hold_cae_model(pc, os.path.join(place.root, "model.glb"), "glb", types.SimpleNamespace(), place.ctx)
        assert not os.path.exists(os.path.dirname(os.path.dirname(dead_copy))), "the dead process's copies stayed"
        assert os.path.isfile(live_copy), "a live process's copies were removed"
    finally:
        _kill(live)


def test_a_daemon_starting_removes_what_a_daemon_before_it_left(place):
    dead, dead_copy = _holder(place)
    _kill(dead)
    session = types.SimpleNamespace()
    operations.adopt_daemon_directory(session, workspace.workspace_dir(place.root, place.state))
    assert session.daemon_directory == workspace.workspace_dir(place.root, place.state)
    assert not os.path.exists(os.path.dirname(os.path.dirname(dead_copy)))
    # What it holds from then on is kept under that same directory.
    operations._hold_cae_model(pc, os.path.join(place.root, "model.glb"), "glb", session, place.ctx)
    assert os.path.dirname(operations._MODELS["directory"]) == _models(place)


def test_pc_system_prune_removes_a_dead_process_s_copies_and_says_what_a_live_one_holds(place, caplog):
    from partcad_cli.click.commands.system import prune

    dead, dead_copy = _holder(place)
    live, live_copy = _holder(place)
    try:
        _kill(dead)
        with caplog.at_level(logging.INFO, logger="partcad"):
            prune._remove_held_models(place.state)
        said = [r.getMessage() for r in caplog.records]
        assert not os.path.exists(os.path.dirname(os.path.dirname(dead_copy)))
        assert os.path.isfile(live_copy)
        root = workspace.user_workspaces_dir(place.state)
        assert "Removed 1 directory(ies) of model copies left by PartCAD processes that ended: %s" % root in said, said
        assert "Left 1 directory(ies) of model copies a running PartCAD process holds, in %s" % root in said, said
    finally:
        _kill(live)


@pytest.mark.parametrize("by_descriptor", [True, False], ids=["held-by-descriptor", "as-on-windows"])
def test_a_session_s_copies_go_with_the_session_not_only_as_the_process_ends(tmp_path, monkeypatch, by_descriptor):
    """Review G10 of the D re-check: the sessions holding copies were known only as weak references, so a session let
    go before the process ended - every test's - took its copies out of reach of the release at exit, and they stayed
    in the temporary directory: 25 from one run of the daemon's tests. A session's copies now go as it does.

    And where no directory is held by a descriptor - Windows, where 'held_file'
    answers the bare path - as well: a copy that was a bare path carried no
    directory to remove, and every one stayed.
    """
    import collections
    import gc
    import threading

    if not by_descriptor:
        monkeypatch.setattr(pc.records, "held_file", lambda path: str(path))

    source = tmp_path / "model.glb"
    source.write_bytes(b"glTF" + bytes(60))

    class Session:
        """What a session holds copies in, as the daemon's has it."""

        def __init__(self):
            self.cae_results = collections.OrderedDict()
            self.cae_results_lock = threading.Lock()

    session = Session()
    # Held where a context that cannot say its workspace keeps it: the temporary directory.
    held = operations._hold_cae_model(pc, str(source), "glb")
    operations._keep_cae_result(session, ("run",), {"findings": []}, held)
    directory = os.path.dirname(str(held))
    assert os.path.isfile(held)
    del session
    gc.collect()
    assert not os.path.exists(directory), "a session let go left its copy behind"
