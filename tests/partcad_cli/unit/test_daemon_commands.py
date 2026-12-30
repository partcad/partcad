#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc daemon start` and `pc daemon stop`, on every platform.

Both commands used to answer Windows with a sentence instead of doing anything
-- `daemon start` printing "not available on Windows yet" on *stdout*, where the
endpoint goes, with a zero exit status. The VS Code extension reads that stdout
to find the daemon, so it connected to the sentence and the window was left with
no PartCAD in it at all.

The daemon exists on Windows (a named pipe, served by
`partcad_service_json_rpc.daemon`), so there is nothing here to branch on any
more. These tests hold that: whatever `os.name` says, the command hands the
question to `partcad_client` and prints what came back.
"""

import json
import os

import pytest
from click.testing import CliRunner

from partcad_cli.click.commands.daemon import start as start_command
from partcad_cli.click.commands.daemon import stop as stop_command
from partcad_utils.workspace import ENDPOINT_EXIT_STATUS, EndpointError

ENDPOINTS = {
    "posix": "/home/me/.partcad/workspaces/0123456789abcdef/socket",
    "nt": "\\\\.\\pipe\\partcad-0123456789abcdef",
}


@pytest.mark.parametrize("os_name", ["posix", "nt"])
def test_start_prints_the_endpoint_it_was_given(monkeypatch, os_name):
    monkeypatch.setattr(os, "name", os_name)
    monkeypatch.setattr(start_command.client, "start_daemon", lambda **_: ENDPOINTS[os_name])
    # Which remote serves this workspace is read from the files of this machine, the way
    # this machine reads them: not as the platform this test only says it is on.
    monkeypatch.setattr(start_command.client, "selected_remote", lambda *_, **__: None)
    monkeypatch.setattr(start_command.client, "repository_notice", lambda *_, **__: None)

    result = CliRunner().invoke(start_command.cli, [])

    assert result.exit_code == 0
    # Exactly the endpoint and nothing else: whoever reads this connects to it.
    assert result.output.strip() == ENDPOINTS[os_name]


def test_start_where_no_daemon_can_serve_says_so_with_its_own_status(monkeypatch):
    """The editor extension runs a service of its own on this answer and
    reports any other failure, so the two must not share an exit status."""

    def refused(**_):
        raise EndpointError("the socket path would be too long")

    monkeypatch.setattr(start_command.client, "start_daemon", refused)

    result = CliRunner().invoke(start_command.cli, [])

    assert result.exit_code == ENDPOINT_EXIT_STATUS
    assert "No PartCAD daemon can be started: the socket path would be too long" in result.output


@pytest.mark.parametrize("refused", [False, True])
def test_start_says_what_a_session_begins_with(monkeypatch, refused):
    """`--json`: the endpoint, or that there is none, and in either case the configuration `pc` resolved."""

    def start(**_):
        if refused:
            raise EndpointError("the socket path would be too long")
        return ENDPOINTS["posix"]

    monkeypatch.setattr(start_command.client, "start_daemon", start)

    result = CliRunner().invoke(start_command.cli, ["--json"])

    assert result.exit_code == (ENDPOINT_EXIT_STATUS if refused else 0)
    said = json.loads(result.stdout)
    assert said["endpoint"] == (None if refused else ENDPOINTS["posix"])
    assert "pythonSandbox" in said["userConfig"] and len(said["files"]) == 2 and said["notice"] is None


def test_start_that_fails_otherwise_is_an_ordinary_failure(monkeypatch):
    def broken(**_):
        raise RuntimeError("the launcher crashed")

    monkeypatch.setattr(start_command.client, "start_daemon", broken)

    result = CliRunner().invoke(start_command.cli, [])

    assert result.exit_code not in (0, ENDPOINT_EXIT_STATUS)


@pytest.mark.parametrize("os_name", ["posix", "nt"])
def test_stop_reports_whether_one_was_running(monkeypatch, os_name):
    monkeypatch.setattr(os, "name", os_name)
    # As in the test of 'start' above: read from this machine's files, the way this machine does.
    monkeypatch.setattr(stop_command.client, "selected_remote", lambda *_, **__: None)

    monkeypatch.setattr(stop_command.daemon, "stop_daemon", lambda: True)
    stopped = CliRunner().invoke(stop_command.cli, [])
    assert stopped.exit_code == 0
    assert "PartCAD daemon stopped" in stopped.output

    monkeypatch.setattr(stop_command.daemon, "stop_daemon", lambda: False)
    idle = CliRunner().invoke(stop_command.cli, [])
    assert idle.exit_code == 0
    assert "No PartCAD daemon was running" in idle.output


def test_stop_all_stops_every_daemon_of_the_state_dir(monkeypatch):
    """What an uninstaller runs, so that nothing is executing out of the files
    it is about to remove -- the daemons of the state directory that applies,
    and any an older release left where every daemon used to live."""
    asked = []
    monkeypatch.setattr(stop_command.daemon, "live_daemon_dirs", lambda **kwargs: asked.append(kwargs) or ["a", "b"])
    monkeypatch.setattr(stop_command.daemon, "stop_all_daemons", lambda: ["a", "b"])
    monkeypatch.setattr(stop_command.daemon, "stop_daemon", lambda: pytest.fail("--all is not this workspace's"))

    result = CliRunner().invoke(stop_command.cli, ["--all"])

    assert result.exit_code == 0
    assert "Stopped 2 of 2 PartCAD daemon(s)" in result.output
    assert asked == [{"include_legacy": True}]


def test_stop_all_with_nothing_running_says_so(monkeypatch):
    monkeypatch.setattr(stop_command.daemon, "live_daemon_dirs", lambda **kwargs: [])
    monkeypatch.setattr(stop_command.daemon, "stop_all_daemons", lambda: pytest.fail("there was nothing to stop"))

    result = CliRunner().invoke(stop_command.cli, ["--all"])

    assert result.exit_code == 0, result.output
    assert "No PartCAD daemon was running" in result.output


def test_stop_all_fails_when_a_daemon_will_not_go(monkeypatch):
    """The caller is about to delete what it runs from, so it has to know."""
    monkeypatch.setattr(stop_command.daemon, "live_daemon_dirs", lambda **kwargs: ["a", "b"])
    monkeypatch.setattr(stop_command.daemon, "stop_all_daemons", lambda: ["a"])

    result = CliRunner().invoke(stop_command.cli, ["--all"])

    assert result.exit_code != 0
    assert "Stopped 1 of 2 PartCAD daemon(s)" in result.output
    assert "1 PartCAD daemon(s) did not stop" in result.output


def test_stop_all_does_not_count_a_daemon_it_was_not_asked_about(monkeypatch):
    """The helper takes its own snapshot: a daemon that started after this one
    and stopped must not stand in for one from this list that did not."""
    monkeypatch.setattr(stop_command.daemon, "live_daemon_dirs", lambda **kwargs: ["a", "b"])
    monkeypatch.setattr(stop_command.daemon, "stop_all_daemons", lambda: ["a", "late"])

    result = CliRunner().invoke(stop_command.cli, ["--all"])

    assert result.exit_code != 0
    assert "Stopped 1 of 2 PartCAD daemon(s)" in result.output


def test_start_does_not_hand_on_another_user_s_daemon(monkeypatch):
    """The editor extension connects to what this prints and cannot ask who answers, so this asks first."""

    def not_ours(path):
        raise EndpointError("the PartCAD daemon at %s runs as user 4242, not as this user" % path)

    monkeypatch.setattr(start_command.client, "start_daemon", lambda **_: ENDPOINTS["posix"])
    monkeypatch.setattr(start_command.client, "verify_endpoint", not_ours)

    result = CliRunner().invoke(start_command.cli, [])

    assert result.exit_code == ENDPOINT_EXIT_STATUS
    assert ENDPOINTS["posix"] + "\n" not in result.output
    assert "runs as user 4242" in result.output
