#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which of a client's settings it hands to a service it starts.

`partcad_client.client.daemon_args` is the one list, for every way a client
starts a service: `connect()` (a daemon, or the one-shot stdio service) and `pc
daemon start`, which the editor extension runs. A setting the service takes and
no client hands on is one a user sets and the daemon never hears of -- which is
how `--internal-state-dir` came to change where a client looked for its daemon
and nothing else (#1001).
"""

import logging
import types

import pytest

from partcad_client import client
from partcad_service_json_rpc.__main__ import build_parser, build_settings

# What chooses how a service is reached, rather than how it behaves: a caller
# says it, and a daemon's settings do not include it.
CHANNEL_OPTIONS = {"--version", "--help", "--socket", "--stdio", "--http", "--replace-different", "--serve-pipe"}
# And what a server is configured with, which no client of a daemon is.
CHANNEL_OPTIONS |= {"--config", "--check"}
# And which workspace a detached Windows daemon is of.
CHANNEL_OPTIONS |= {"--serve-root"}


def _config(**overrides):
    values = dict(
        offline=False,
        force_update=False,
        devel_index=False,
        internal_state_dir="/state",
        python_sandbox="conda",
        python_sandbox_declared=False,
        javascript_sandbox="none",
    )
    values.update(overrides)
    return types.SimpleNamespace(**values)


@pytest.fixture
def level():
    """Set the `partcad` logger's level for a test, and put it back after: it is process-wide."""
    logger = logging.getLogger("partcad")
    saved = logger.level

    def set_level(value):
        logger.setLevel(value)

    yield set_level
    logger.setLevel(saved)


def test_a_sandbox_nobody_chose_is_not_forwarded():
    """The fallback is not a choice: forwarded, the daemon obeyed it and never preferred Docker."""
    assert "--python-sandbox" not in client.daemon_args(_config())


def test_a_sandbox_somebody_chose_is():
    args = client.daemon_args(_config(python_sandbox="docker", python_sandbox_declared=True))
    assert args[args.index("--python-sandbox") + 1] == "docker"


def test_the_internal_state_directory_is_always_handed_on():
    """It is which daemon this is: a launcher left to resolve it can find another one."""
    args = client.daemon_args(_config(internal_state_dir="/srv/partcad"))
    assert args[args.index("--internal-state-dir") + 1] == "/srv/partcad"


def test_every_setting_the_service_takes_is_one_a_client_hands_on(level):
    settings = {
        option
        for action in build_parser()._actions
        for option in action.option_strings
        if option.startswith("--") and option not in CHANNEL_OPTIONS
    }
    everything = _config(
        offline=True, force_update=True, devel_index=True, python_sandbox="docker", python_sandbox_declared=True
    )
    handed_on = set()
    for value in (logging.DEBUG, logging.ERROR):
        level(value)
        handed_on.update(arg for arg in client.daemon_args(everything) if arg.startswith("--"))
    assert settings - handed_on == set(), "settings partcad-json-rpc takes that no client hands to it"


def test_what_is_handed_on_is_what_the_service_reads(level):
    level(logging.DEBUG)
    everything = _config(
        offline=True, force_update=True, devel_index=True, python_sandbox="docker", python_sandbox_declared=True
    )
    settings = build_settings(build_parser().parse_args(client.daemon_args(everything)))
    assert settings == {
        "offline": "true",
        "forceUpdate": "true",
        "develIndex": "true",
        "internalStateDir": "/state",
        "pythonSandbox": "docker",
        "javascriptSandbox": "none",
        "verbosity": "debug",
    }


def test_a_daemon_is_handed_the_telemetry_the_command_line_asked_for(monkeypatch):
    """Telemetry has no service flags; the environment is how it goes, and only what a flag said."""
    from partcad_utils.user_config import UserConfig

    config = UserConfig()
    config.apply_telemetry("type", "none")
    monkeypatch.delenv("PC_TELEMETRY_TYPE", raising=False)
    env = client.launch_environment(config)
    assert env["PC_TELEMETRY_TYPE"] == "none"
    assert "PC_TELEMETRY_ENV" not in env or env["PC_TELEMETRY_ENV"] == __import__("os").environ["PC_TELEMETRY_ENV"]
