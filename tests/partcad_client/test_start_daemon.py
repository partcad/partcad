#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What `start_daemon` says when the launcher does not leave a daemon behind.

This is the only place that holds what `partcad-json-rpc` printed on its way
out: it captures both of the child's streams, and whatever it does not put in
the exception is gone. `subprocess.run(check=True)` was putting none of it there
-- a launcher that died on a traceback reached the user as "Command '[...]'
returned non-zero exit status 1", with the traceback captured and discarded, and
that is what the editor extension shows in its output channel.

The launcher here is a real child process rather than a fake `subprocess.run`,
because which of a child's streams survive into the message is exactly the
thing under test.
"""

import os
import sys

import pytest

from partcad_client import client
from partcad_utils.workspace import ENDPOINT_EXIT_STATUS, EndpointError


def _launcher(script: str):
    """A stand-in `partcad-json-rpc`: this interpreter running ``script``.

    ``--socket`` and the daemon flags land in the script's ``sys.argv``, where
    it ignores them.
    """
    return lambda: [sys.executable, "-c", script]


def test_a_launcher_that_fails_reports_what_it_printed(monkeypatch):
    monkeypatch.setattr(
        client,
        "launcher_argv",
        _launcher("import sys; sys.stderr.write('ImportError: no name is_pipe_alive\\n'); sys.exit(1)"),
    )
    with pytest.raises(RuntimeError) as failure:
        client.start_daemon()
    message = str(failure.value)
    assert "exited with status 1" in message
    assert "ImportError: no name is_pipe_alive" in message


def test_a_launcher_that_fails_silently_says_so(monkeypatch):
    # Nothing to report is worth reporting: it rules out reading past the end of
    # a message for a reason that was never there.
    monkeypatch.setattr(client, "launcher_argv", _launcher("raise SystemExit(4)"))
    with pytest.raises(RuntimeError, match=r"exited with status 4:\n\(no output\)"):
        client.start_daemon()


def test_a_launcher_that_cannot_serve_from_the_state_directory_says_why(monkeypatch):
    # Its own exit status, so that a client can tell "no daemon can live there"
    # -- which it reports and works around without one -- from any other failure.
    monkeypatch.setattr(
        client,
        "launcher_argv",
        _launcher(
            "import sys; sys.stderr.write('the directory is too long\\n'); raise SystemExit(%d)" % ENDPOINT_EXIT_STATUS
        ),
    )
    with pytest.raises(EndpointError, match="the directory is too long"):
        client.start_daemon()


def test_the_launcher_is_told_the_state_directory(monkeypatch, tmp_path):
    # Always, and the one the client looks for the daemon in: a launcher left to
    # resolve it for itself can come to another answer.
    record = tmp_path / "argv"
    monkeypatch.setattr(
        client,
        "launcher_argv",
        _launcher("import sys; open(%r, 'w').write('\\n'.join(sys.argv[1:])); print('/s')" % str(record)),
    )
    # Absolute on this platform -- a drive on Windows, where "/elsewhere" is not
    # one -- and short, so that no socket path made from it is too long.
    state = os.path.abspath(os.path.join(os.sep, "elsewhere", "state"))
    client.start_daemon(extra_args=["--offline"], state_dir=state)
    assert record.read_text().splitlines()[-3:] == ["--offline", "--internal-state-dir", state]


def test_a_launcher_that_prints_no_endpoint_reports_its_output(monkeypatch):
    # Exit status 0 and no socket path: the launcher thinks it succeeded, so its
    # own output is all there is to go on.
    monkeypatch.setattr(
        client,
        "launcher_argv",
        _launcher("import sys; sys.stderr.write('daemon.log is full of it\\n')"),
    )
    with pytest.raises(RuntimeError) as failure:
        client.start_daemon()
    assert "did not print a socket path" in str(failure.value)
    assert "daemon.log is full of it" in str(failure.value)


def test_the_endpoint_is_the_first_line_the_launcher_prints(monkeypatch):
    # A Windows pipe name with blank lines around it. Handed to the child in the
    # environment rather than embedded in the script: an argument with no spaces
    # reaches a Windows child unquoted, where whether its backslashes survive
    # depends on the C runtime's argv rules, and nothing here should.
    monkeypatch.setenv("PC_TEST_ENDPOINT", r"\\.\pipe\partcad-0123")
    monkeypatch.setattr(
        client, "launcher_argv", _launcher("import os; print('\\n' + os.environ['PC_TEST_ENDPOINT'] + '\\n')")
    )
    assert client.start_daemon() == r"\\.\pipe\partcad-0123"


def test_a_state_directory_named_with_an_equals_sign_is_the_one_used(monkeypatch, tmp_path):
    # `--internal-state-dir=<dir>` is one argument: the launcher is not told a
    # second, different directory after it.
    record = tmp_path / "argv"
    monkeypatch.setattr(
        client,
        "launcher_argv",
        _launcher("import sys; open(%r, 'w').write('\\n'.join(sys.argv[1:])); print('/s')" % str(record)),
    )
    state = os.path.abspath(os.path.join(os.sep, "elsewhere", "state"))
    client.start_daemon(extra_args=["--internal-state-dir=" + state])
    argv = record.read_text().splitlines()
    assert argv[-1] == "--internal-state-dir=" + state
    assert "--internal-state-dir" not in argv


def test_a_state_directory_no_daemon_can_serve_from_starts_nothing(monkeypatch):
    # Found out here, before a launcher is run at all.
    monkeypatch.setattr(client, "endpoint_problem", lambda state_dir: "the socket path would be too long")
    monkeypatch.setattr(client, "launcher_argv", lambda: pytest.fail("a launcher was started"))
    with pytest.raises(EndpointError, match="the socket path would be too long"):
        client.start_daemon(state_dir=os.path.abspath(os.path.join(os.sep, "elsewhere", "state")))
