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


# What a client says of its level as it connects, by the client it stands for: this 'pc'; one that states none, as
# every 'pc' before G4 (0ef82fdb's among them) - the same protocol, nothing said; and the editor extension, whose
# 'log.mode' (backend.ts: LOG_MODE_PARAMS, here without the drawing, which 'pc' does not read) states no level.
_CLIENTS = {
    "pc": "",
    "no level": "import partcad_client.client as c; c.DaemonClient.tell_level = lambda self, level=None: None; ",
    "editor": (
        "import partcad_client.client as c; from partcad_utils.framing import write_message; "
        "c.DaemonClient.tell_level = lambda self, level=None: write_message(self._write, {'jsonrpc': '2.0', "
        "'method': 'log.mode', 'params': {'ansi': False, 'text': True, 'events': True}}); "
    ),
}


def _pc(workspace, state, *args, client="pc"):
    """'(exit code, standard output, standard error)' of 'pc --no-ansi <args>' with this checkout's PartCAD."""
    env = dict(os.environ)
    env.update(PYTHONPATH=SOURCE, PC_TELEMETRY_TYPE="none", PC_INTERNAL_STATE_DIR=str(state), PC_NO_ANSI="1")
    env.pop("PC_PYTHON_SANDBOX", None)
    script = (
        _CLIENTS[client] + "import sys; from partcad_cli.click.command import cli; sys.argv = ['pc'] + sys.argv[1:]; "
        "cli()"
    )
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


def _changed(root):
    """The package changed, which the daemon loads again at the next request - logging DEBUG lines as it does."""
    with open(root / "partcad.yaml", "a") as f:
        f.write("# changed\n")


@pytest.mark.skipif(os.name == "nt", reason="one daemon per state directory, started by the first command")
def test_a_client_that_states_no_level_is_told_the_daemon_s_own_whoever_came_before(workspace):
    """Review H1 of the G re-check: once a 'pc' had started the daemon, a client that states no level - an older
    'pc', the editor extension - was told warnings alone: 'pc list parts' of 0ef82fdb exited 0 with nothing on either
    stream, not even the list. After quiet, normal and verbose clients, first and later, it is told the daemon's own.
    """
    root, state = workspace

    def listed(err):
        return "PartCAD parts:" in err and "The plate of G4" in err

    # A 'pc' starts the daemon - the reviewer's first command - and one that states no level follows.
    code, out, err = _pc(root, state, "list", "parts")
    assert code == 0 and listed(err), err
    for client in ("no level", "editor"):
        code, out, err = _pc(root, state, "list", "parts", client=client)
        assert code == 0 and listed(err), (client, out, err)
    # After a quiet one and a verbose one, as a later request: the same, and no DEBUG line from the verbose one's.
    code, out, err = _pc(root, state, "--quiet", "list", "parts")
    assert code == 0 and out == "" and err == "", (out, err)
    code, out, err = _pc(root, state, "list", "parts", client="no level")
    assert code == 0 and listed(err), err
    # (A package changed is what a warm daemon logs DEBUG lines for: it loads it again.)
    _changed(root)
    code, out, err = _pc(root, state, "--verbose", "list", "parts")
    assert code == 0 and listed(err) and "DEBUG:" in err, err
    for client in ("no level", "editor"):
        _changed(root)
        code, out, err = _pc(root, state, "list", "parts", client=client)
        assert code == 0 and listed(err) and "DEBUG:" not in err, (client, err)


@pytest.mark.skipif(os.name == "nt", reason="one daemon per state directory, started by the first command")
def test_a_daemon_a_client_that_states_no_level_started_tells_the_others_what_they_ask(workspace):
    """Review H1: the first request of the daemon a no-level client's; then quiet and verbose ones get their own."""
    root, state = workspace
    code, out, err = _pc(root, state, "list", "parts", client="no level")
    assert code == 0 and "PartCAD parts:" in err, err
    code, out, err = _pc(root, state, "--quiet", "list", "parts")
    assert code == 0 and out == "" and err == "", (out, err)
    _changed(root)
    code, out, err = _pc(root, state, "--verbose", "list", "parts")
    assert code == 0 and "DEBUG:" in err, err
    _changed(root)
    code, out, err = _pc(root, state, "list", "parts", client="no level")
    assert code == 0 and "PartCAD parts:" in err and "DEBUG:" not in err, err
