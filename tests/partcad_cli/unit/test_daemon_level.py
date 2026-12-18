#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a 'pc' is told is that command's choice, whichever client started the daemon (review G4 of the D re-check).

'pc --no-ansi --quiet list parts', the first command of a workspace, started a
daemon with '--quiet', which logged at ERROR from then on: every later 'pc' of
the workspace - 'pc --no-ansi cae fea cantilever -f overload' - exited with
nothing on either stream. Each 'pc' now says what it logs at as it connects
('DaemonClient.tell_level'), and the daemon logs that client's requests at it.
"""

import os
import shutil
import subprocess
import sys
import tempfile

import pytest

import partcad_client

SOURCE = os.path.dirname(os.path.dirname(os.path.abspath(partcad_client.__file__)))


def _pc(workspace, state, *args):
    """'(exit code, standard output, standard error)' of 'pc --no-ansi <args>' with this checkout's PartCAD."""
    env = dict(os.environ)
    env.update(PYTHONPATH=SOURCE, PC_TELEMETRY_TYPE="none", PC_INTERNAL_STATE_DIR=str(state), PC_NO_ANSI="1")
    env.pop("PC_PYTHON_SANDBOX", None)
    script = "import sys; from partcad_cli.click.command import cli; sys.argv = ['pc'] + sys.argv[1:]; cli()"
    done = subprocess.run(
        [sys.executable, "-c", script, "--no-ansi", *args],
        cwd=str(workspace),
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    return done.returncode, done.stdout, done.stderr


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    (root / "plate.stl").write_text("solid plate\nendsolid plate\n")
    (root / "partcad.yaml").write_text(
        "name: //levels\nparts:\n  plate:\n    type: stl\n    path: plate.stl\n    desc: The plate of G4\n"
    )
    # Short: a daemon's socket is under it, and pytest's own directories leave
    # no room for one (one per worker, under 'popen-gw<n>'): 'pc' would then
    # serve each command in a one-shot service, which tests nothing here.
    state = tempfile.mkdtemp(prefix="pc-lv-", dir="/tmp" if os.name != "nt" else None)
    try:
        yield root, state
    finally:
        _pc(root, state, "daemon", "stop")
        shutil.rmtree(state, ignore_errors=True)


@pytest.mark.skipif(os.name == "nt", reason="one daemon per state directory, started by the first command")
def test_a_daemon_a_quiet_command_started_tells_the_next_command_what_it_asks(workspace):
    root, state = workspace
    code, out, err = _pc(root, state, "--quiet", "list", "parts")
    assert code == 0 and out == "" and err == "", (out, err)
    code, out, err = _pc(root, state, "list", "parts")
    assert code == 0, err
    assert "PartCAD parts:" in err and "The plate of G4" in err, err
    # And quiet again, on the same daemon: what that command asks.
    code, out, err = _pc(root, state, "--quiet", "list", "parts")
    assert code == 0 and out == "" and err == "", (out, err)
