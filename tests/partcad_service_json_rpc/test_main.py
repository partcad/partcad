#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for the executable entry point helpers."""

import pytest

from partcad_service_json_rpc import __main__ as m


def test_parse_args_defaults_to_stdio_and_info_verbosity():
    args = m.parse_args([])
    assert args.http is None
    assert args.verbose is False
    assert args.quiet is False


def test_http_flag_without_value_uses_the_default_address():
    args = m.parse_args(["--http"])
    assert args.http == m.DEFAULT_HTTP_ADDRESS


def test_http_flag_accepts_an_explicit_address():
    args = m.parse_args(["--http", "127.0.0.1:9000"])
    assert args.http == "127.0.0.1:9000"


@pytest.fixture
def served(monkeypatch):
    """What `--http` would have served at, without serving it."""
    from partcad_service_json_rpc.transport import http

    addresses = []
    monkeypatch.setattr(m, "_build_session", lambda args, log_dir=None: None)
    monkeypatch.setattr(http, "serve_http", lambda session, registry, host, port: addresses.append((host, port)))
    return addresses


@pytest.mark.parametrize("address", ["0.0.0.0:9000", "[::]:9000", "10.0.0.4:8017", "example.com:8017", "::1"])
def test_http_refuses_an_address_that_is_not_this_machine_s(served, capsys, address):
    """Specification 2: whoever reaches the service runs code here, and nothing asks who they are."""
    assert m.main(["--http", address]) == m.USAGE_EXIT_STATUS
    said = capsys.readouterr()
    assert address in said.err and "partcad-server" in said.err
    assert served == []


@pytest.mark.parametrize(
    "argv, address",
    [
        (["--http"], ("127.0.0.1", 8017)),
        (["--http", "9000"], ("127.0.0.1", 9000)),
        (["--http", ":9000"], ("127.0.0.1", 9000)),
        (["--http", "localhost:9000"], ("localhost", 9000)),
        (["--http", "[::1]:9000"], ("::1", 9000)),
    ],
)
def test_http_serves_a_loopback_address(served, argv, address):
    assert m.main(argv) == 0
    assert served == [address]


def test_http_says_what_is_not_an_address(served, capsys):
    assert m.main(["--http", "127.0.0.1:http"]) == m.USAGE_EXIT_STATUS
    assert "HOST:PORT" in capsys.readouterr().err
    assert served == []


def test_build_settings_maps_cli_flags_to_core_setting_keys():
    args = m.parse_args(["--verbose", "--offline", "--python-sandbox", "conda"])
    settings = m.build_settings(args)
    assert settings["verbosity"] == "debug"
    assert settings["offline"] == "true"
    assert settings["pythonSandbox"] == "conda"


def test_build_settings_quiet_sets_error_verbosity():
    assert m.build_settings(m.parse_args(["--quiet"]))["verbosity"] == "error"


def test_devel_index_is_off_unless_asked_for():
    assert "develIndex" not in m.build_settings(m.parse_args([]))


def test_devel_index_reaches_the_session_settings():
    assert m.build_settings(m.parse_args(["--devel-index"]))["develIndex"] == "true"


@pytest.mark.parametrize(
    "address,expected",
    [
        ("127.0.0.1:8017", ("127.0.0.1", 8017)),
        ("0.0.0.0:9000", ("0.0.0.0", 9000)),
        ("8080", ("127.0.0.1", 8080)),
    ],
)
def test_parse_host_port(address, expected):
    assert m.parse_host_port(address) == expected


# What `settings_argv` must *not* repeat: the channel is what its caller
# replaces, and `--help`/`--version` never reach a daemon at all.
CHANNEL_OPTIONS = {"help", "version", "socket", "stdio", "http", "serve_pipe"}


def _every_setting_flag() -> list:
    """Every non-channel option the service takes, each with a non-default value.

    Read off the parser rather than listed here on purpose: a setting added to
    the service is then a setting this test starts checking, which is the whole
    point -- one that `settings_argv` forgets is one the Windows daemon takes
    the default for, silently, and no suite starts a real one to notice.

    ``_actions`` is private, and argparse offers nothing public that enumerates
    a parser's options.
    """
    argv = []
    for action in m.build_parser()._actions:
        if action.dest in CHANNEL_OPTIONS:
            continue
        argv.append(action.option_strings[-1])
        if action.nargs != 0:  # takes a value; store_true actions take none
            argv.append("a-" + action.dest.replace("_", "-"))
    return argv


def test_settings_argv_round_trips_through_the_parser():
    # The daemon this argv starts has to behave like the launcher was told to.
    args = m.parse_args(["--verbose", "--offline", "--python-sandbox", "conda"])
    assert m.settings_argv(args) == ["--verbose", "--offline", "--python-sandbox", "conda"]
    assert m.build_settings(m.parse_args(m.settings_argv(args))) == m.build_settings(args)


def test_settings_argv_carries_every_setting_the_service_takes():
    args = m.parse_args(_every_setting_flag())
    assert m.build_settings(m.parse_args(m.settings_argv(args))) == m.build_settings(args)


def test_settings_argv_of_a_default_launcher_is_empty():
    # Nothing was asked for, so nothing is passed on -- the daemon is spawned
    # with the same argv it always was.
    assert m.settings_argv(m.parse_args([])) == []


def test_building_the_session_says_this_process_serves(monkeypatch):
    """The one place the daemon admits to being one.

    `partcad.context.probe_timeout()` reads this, and gives a daemon twice as
    long to decide it has no network: it is long-lived, it caches that answer
    for five minutes, and it holds it for every client of the workspace rather
    than for one command.

    Asserted of `_build_session` because that is what every serving channel
    calls -- the detached socket daemon (in the grandchild), the Windows pipe
    child, stdio and HTTP -- and what the launcher that starts a daemon and
    exits does not. The `Session` itself is mocked out: what is under test is
    the marking, and building a real one warms a PartCAD context.
    """
    from unittest import mock

    from partcad_utils import process_role

    monkeypatch.setattr(process_role, "_is_daemon", False)
    monkeypatch.setattr(m, "Session", mock.MagicMock())

    assert process_role.is_daemon() is False
    m._build_session(m.parse_args([]))
    assert process_role.is_daemon() is True


@pytest.mark.parametrize("argv, said", [([], True), (["--http"], True), (["--stdio"], False)])
def test_what_the_service_found_in_its_own_configuration_is_not_left_for_a_client(monkeypatch, capsys, argv, said):
    """A 'threadsMax' below the minimum in the environment the service inherited.

    It is found as the configuration is read, before anything can render it,
    and held (see 'partcad_utils.logging.warning_once'). Held any longer it would
    be forwarded to the first client served -- which started this process from
    the same environment, has said it already, and runs its commands under a
    configuration of its own. So it goes to the service's own stderr (the
    daemon's log, the terminal of whoever ran '--http'), and a '--stdio' child,
    whose stderr is its client's terminal, does not say it again.
    """
    import logging
    from unittest import mock

    from partcad_utils import logging as pc_logging
    from partcad_utils import process_role

    monkeypatch.setattr(process_role, "_is_daemon", False)
    monkeypatch.setattr(m, "Session", mock.MagicMock())
    monkeypatch.setattr(m.config_restart, "remember", lambda: None)
    monkeypatch.setattr(pc_logging, "_said_once", set())
    monkeypatch.setattr(pc_logging, "_said_texts", set())
    monkeypatch.setattr(
        pc_logging, "_held", {"key": (logging.WARNING, "threadsMax 2 is below the minimum of 4; using 4 instead")}
    )
    logger = logging.getLogger("partcad")
    monkeypatch.setattr(logger, "handlers", [])
    level = logger.level
    logger.setLevel(logging.INFO)
    try:
        m._build_session(m.parse_args(argv))
    finally:
        logger.setLevel(level)

    assert pc_logging._held == {}
    assert "key" in pc_logging._said_once
    assert ("threadsMax 2 is below the minimum of 4" in capsys.readouterr().err) is said


def test_the_daemon_is_handed_the_state_directory_the_launcher_resolved(monkeypatch, tmp_path):
    # Even when it came from the environment rather than a flag: the daemon
    # outlives this launcher, and has to keep meaning this directory.
    from partcad_service_json_rpc import daemon
    from partcad_utils.user_config import user_config

    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path))
    calls = []
    monkeypatch.setattr(daemon, "ensure_daemon", lambda build, **kwargs: calls.append(kwargs))

    assert m.main(["--socket"]) == 0

    (call,) = calls
    assert call["state_dir"] == str(tmp_path)
    assert call["daemon_argv"][-2:] == ["--internal-state-dir", str(tmp_path)]


def test_a_state_directory_no_daemon_can_serve_from_has_its_own_exit_status(monkeypatch, capsys, tmp_path):
    from partcad_service_json_rpc import daemon
    from partcad_utils.user_config import user_config
    from partcad_utils.workspace import ENDPOINT_EXIT_STATUS, EndpointError

    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path))

    def refuse(build, **kwargs):
        raise EndpointError("the socket path would be too long")

    monkeypatch.setattr(daemon, "ensure_daemon", refuse)

    assert m.main(["--socket"]) == ENDPOINT_EXIT_STATUS
    assert capsys.readouterr().err.strip() == "the socket path would be too long"
