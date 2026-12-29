#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc --no-ansi` writes no ANSI escape code, anywhere -- and nor does `NO_COLOR`.

Scripts, CI jobs and AI agents pass `--no-ansi` to get text they can parse. The
log lines were plain, but help, usage errors and "Aborted." still came out
coloured: rich-click renders those while click is still parsing the command
line, before the `--no-ansi` callback has run (and a usage error is often why
it never runs), and `command.py` forces rich-click's console to be a terminal
outside Windows. `Loader.main` now reads the arguments and the environment
before parsing starts (`plain_output_requested`).

The subprocess cases run the real entry point, so nothing about how a test
harness captures output can hide an escape code; the in-process ones cover
what needs a command that does not exist (a confirmation declined, Ctrl+C).
"""

import logging
import os
import platform
import subprocess
import sys

import pytest
import rich_click as click
from click.testing import CliRunner

from partcad_cli.click.command import cli
from partcad_cli.click.loader import Loader, plain_output_requested
from partcad_utils import ansi

ESC = "\x1b"

# Each one exits before the daemon is needed: help and usage errors are
# rendered while parsing, and `pc config` reads this machine's configuration.
CASES = {
    "root help": (["--help"], 0),
    "nested help": (["list", "--help"], 0),
    "deeper help": (["ops", "deps", "--help"], 0),
    "missing argument": (["ops", "deps", "add"], 2),
    "unknown option": (["list", "--bogus"], 2),
    "normal command": (["config"], 0),
}

PLAIN_WAYS = {
    "--no-ansi": (["--no-ansi"], {}),
    "NO_COLOR": ([], {"NO_COLOR": "1"}),
    "PC_NO_ANSI": ([], {"PC_NO_ANSI": "1"}),
}


def _environment(**extra) -> dict:
    # No encoding is pinned: `pc` writes UTF-8 to a pipe on its own, on Windows
    # too, where the pipe would otherwise be in the ANSI code page and the root
    # help's banner would fail it (see 'test_stdio_encoding.py'). The output is
    # read back as UTF-8 (see '_run').
    removed = ("NO_COLOR", "PC_NO_ANSI", "FORCE_COLOR", "PYTHONIOENCODING", "PYTHONUTF8")
    env = {k: v for k, v in os.environ.items() if k not in removed}
    env.update(extra)
    return env


def _run(args, env, cwd):
    return subprocess.run(
        [sys.executable, "-m", "partcad_cli.click.command", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=cwd,
        timeout=120,
    )


@pytest.mark.parametrize("way", PLAIN_WAYS)
@pytest.mark.parametrize("case", CASES)
def test_plain_output_has_no_escape_codes(case, way, tmp_path) -> None:
    args, exit_code = CASES[case]
    before, env = PLAIN_WAYS[way]
    result = _run([*before, *args], _environment(**env), tmp_path)
    assert result.returncode == exit_code, result.stdout + result.stderr
    assert ESC not in result.stdout, result.stdout
    assert ESC not in result.stderr, result.stderr
    # Something was written, or the assertions above prove nothing.
    assert (result.stdout + result.stderr).strip()


@pytest.mark.skipif(platform.system() == "Windows", reason="rich-click is not forced to a terminal on Windows")
def test_help_is_still_coloured_without_either(tmp_path) -> None:
    """The default stays what it was: rich-click draws colour, terminal or not."""
    result = _run(["list", "--help"], _environment(), tmp_path)
    assert result.returncode == 0
    assert ESC in result.stdout


@pytest.mark.parametrize(
    "args, environ, expected",
    [
        (["--no-ansi", "list"], {}, True),
        (["list", "--no-ansi"], {}, True),
        (["adhoc", "--", "--no-ansi"], {}, False),
        (["list"], {}, False),
        (["list"], {"NO_COLOR": ""}, False),
        (["list"], {"NO_COLOR": "0"}, True),
        (["list"], {"PC_NO_ANSI": "true"}, True),
        (["list"], {"PC_NO_ANSI": "0"}, False),
    ],
)
def test_plain_output_requested(args, environ, expected, monkeypatch) -> None:
    for name in ("NO_COLOR", "PC_NO_ANSI"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    assert plain_output_requested(args) is expected


def test_strip() -> None:
    assert ansi.strip("\x1b[91mERROR:\x1b[0m x \x1b[?7l\x1b]8;;http://a\x1b\\link\x1b]8;;\x1b\\") == "ERROR: x link"
    assert ansi.strip("\x1b(B\x1b[mtext") == "text"
    assert ansi.strip("\x1b7saved\x1b8\x1bMup") == "savedup"
    assert ansi.strip("a\x1bP1;2qABC\x1b\\b\x1bXsos\x1b\\c\x1b^pm\x1b\\d\x1b_apc\x07e") == "abcde"
    assert [ansi.strip(text) for text in ("tail\x1b", "a\x1b\nb")] == ["tail", "a\nb"]
    assert ansi.strip("plain") == "plain"


@click.command()
def _declines():
    click.confirm("Go on?", abort=True)


@click.command()
def _interrupted():
    raise KeyboardInterrupt


@click.command()
def _talks():
    logging.getLogger("partcad").info("\x1b[92mforwarded\x1b[0m line")
    click.echo(click.style("styled", fg="red", bold=True))


@pytest.fixture
def fake_commands(monkeypatch):
    commands = {"declines": _declines, "interrupted": _interrupted, "talks": _talks}
    original = Loader.get_command

    def get_command(self, ctx, name):
        return commands[name] if name in commands else original(self, ctx, name)

    monkeypatch.setattr(Loader, "get_command", get_command)
    for name in ("NO_COLOR", "PC_NO_ANSI"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("command, input_text", [("declines", "n\n"), ("interrupted", None)])
def test_an_abort_is_plain(fake_commands, click_runner: CliRunner, command, input_text) -> None:
    # 'color=True': the runner would otherwise strip what 'click.echo' writes
    # itself, and hide the very codes this is looking for.
    result = click_runner.invoke(cli, ["--no-ansi", command], input=input_text, color=True)
    assert result.exit_code == 1, result.output
    assert "Aborted" in result.output
    assert ESC not in result.output


def test_an_abort_is_still_coloured_without_either(fake_commands, click_runner: CliRunner) -> None:
    result = click_runner.invoke(cli, ["declines"], input="n\n", color=True)
    assert result.exit_code == 1
    if platform.system() != "Windows":
        assert ESC in result.output


@pytest.mark.parametrize("way", PLAIN_WAYS)
def test_a_command_writes_plain(fake_commands, click_runner: CliRunner, monkeypatch, way) -> None:
    """Styled 'click.echo' output and a log message carrying codes of its own both come out plain."""
    before, env = PLAIN_WAYS[way]
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    result = click_runner.invoke(cli, [*before, "talks"], color=True)
    assert result.exit_code == 0, result.output
    assert "styled" in result.output
    assert "INFO:partcad:forwarded line" in result.output
    assert ESC not in result.output


@pytest.mark.parametrize(
    "args, expected",
    [
        (["ide", "open", "--json", "x.step"], True),
        (["ide", "open", "--json", "-P", "//pub/std", "bolt"], True),
        (["adhoc", "ide", "open", "--json", "x.step"], True),
        (["ide", "open", "--list-supported", "--json"], True),
        (["-p", "pkg", "--verbose", "ide", "open", "--with", "blender", "--json", "x.step"], True),
        # By its old name.
        (["open", "--json", "x.step"], True),
        (["ide", "open", "x.step"], False),
        # '--json' that is not open's.
        (["lint", "--json", "open.py"], False),
        (["ide", "open", "x.step", "--", "--json"], False),
        # A '--' before the subcommand is the root's: open's options still follow it.
        (["--threads-max", "1", "--", "ide", "open", "--json", "x.step"], True),
        (["supply", "open", "-p", "shop", "--json"], True),
        (["supply", "open", "-p", "shop", "-j", ":bolt"], True),
        (["supply", "open", "-p", "shop", ":bolt"], False),
        (["bvb", "--json", ":frame"], True),
        (["-p", "pkg", "bvb", "--build", "bracket", ":frame", "-j"], True),
        (["manuf", "bvb", "--json", ":frame"], True),
        (["bvb", ":frame"], False),
        (["bvb", ":frame", "--", "-j"], False),
        # The command's name as the value of an option before it.
        (["--path", "bvb", "--", "bvb", "--json", ":frame"], True),
        (["--path", "open", "--", "ide", "open", "--json", "x.step"], True),
        (["manuf", "garage", "list", "--json"], True),
        (["manuf", "tools", "list", "--garage", "shop", "-j"], True),
        (["manuf", "tools", "list"], False),
    ],
)
def test_stdout_is_a_document(args, expected) -> None:
    from partcad_cli.click.loader import stdout_is_a_document

    assert stdout_is_a_document(args) is expected
