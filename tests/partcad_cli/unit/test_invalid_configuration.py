#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A package whose 'partcad.yaml' is not YAML, as a command that builds its own context reports it.

Most commands ask the daemon, which answers "Invalid configuration file" itself
(see 'features/pc.feature'). These are the ones that make a PartCAD context in
the client ('CliContext.get_partcad_context'), and a usage error of theirs is
said of the option that named the package.
"""

import re

import pytest

from partcad_cli.click.command import cli


def _said(result):
    """What the command printed, with the frame an error is drawn in taken away and its lines joined."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    return " ".join(re.sub(r"[\u2500-\u257f]", " ", text).split())


@pytest.mark.parametrize("command", [["supply", "caps"], ["supply", "order", "--provider", "anyone", "a-cart"]])
def test_a_package_that_is_not_yaml_is_a_usage_error_said_of_its_option(click_runner, tmp_path, command):
    """It used to be a traceback: the error was handed the path, a 'str', where click wants the option."""
    (tmp_path / "partcad.yaml").write_text("invalid:\n  yaml: [\n")

    result = click_runner.invoke(cli, ["--no-ansi", "-p", str(tmp_path), *command])

    assert not isinstance(result.exception, AttributeError), result.exception
    assert result.exit_code == 2, _said(result)
    assert "Invalid value for '-p' / '--path': Invalid configuration file" in _said(result)
