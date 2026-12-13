#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc` whose output cannot be written exits 1, says why unless the reader has gone, and prints no traceback.

`pc config` logs this machine's configuration and needs no daemon, so it is
what is run: through the ANSI renderer on standard output, and through the
plain one on standard error under `--no-ansi`. The reader is a pipe whose read
end is closed before `pc` starts, so the first write fails however fast it
comes -- what `pc list | head` is once `head` has read its lines. Before, the
ANSI renderer's thread died on that write with a traceback, every later line was
lost, and `pc` exited 0. See `partcad_utils.output_lost`.
"""

import errno
import os
import subprocess
import sys
import types

import pytest
import rich_click as click
from click.testing import CliRunner

from partcad_cli.click.command import cli
from partcad_cli.click.loader import Loader
from partcad_utils import output_lost

PC = [sys.executable, "-m", "partcad_cli.click.command"]


def _environment() -> dict:
    return {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "PC_NO_ANSI", "FORCE_COLOR")}


def _closed_pipe() -> int:
    """The writing end of a pipe nobody reads: its reader is closed already."""
    read, write = os.pipe()
    os.close(read)
    return write


def _run(args, cwd, **streams) -> subprocess.CompletedProcess:
    return subprocess.run([*PC, *args], env=_environment(), cwd=cwd, timeout=300, **streams)


def test_a_closed_pipe_on_the_ansi_renderers_stream(tmp_path) -> None:
    write = _closed_pipe()
    try:
        result = _run(["config"], tmp_path, stdout=write, stderr=subprocess.PIPE)
    finally:
        os.close(write)
    said = result.stderr.decode("utf-8", "replace")
    assert result.returncode == 1, said
    # Not a word: the reader left, and nobody is there to hear about it.
    assert said == "", said


def test_a_closed_pipe_on_the_plain_renderers_stream(tmp_path) -> None:
    write = _closed_pipe()
    try:
        result = _run(["--no-ansi", "config"], tmp_path, stdout=subprocess.PIPE, stderr=write)
    finally:
        os.close(write)
    assert result.returncode == 1, result.stdout.decode("utf-8", "replace")


@pytest.mark.skipif(not os.path.exists("/dev/full"), reason="no device that is always full here")
def test_a_full_disk_is_said(tmp_path) -> None:
    with open("/dev/full", "wb") as full:
        result = _run(["config"], tmp_path, stdout=full, stderr=subprocess.PIPE)
    said = result.stderr.decode("utf-8", "replace")
    assert result.returncode == 1, said
    assert "could not write its output" in said, said
    assert "Traceback" not in said and "Exception in thread" not in said, said


@click.command()
def _writes_into_a_closed_pipe():
    # What 'click.echo' raises on Windows when the reader has gone.
    raise OSError(errno.EINVAL, "Invalid argument")


@pytest.fixture
def closed_pipe_command(monkeypatch):
    original = Loader.get_command

    def get_command(self, ctx, name):
        return _writes_into_a_closed_pipe if name == "writes" else original(self, ctx, name)

    monkeypatch.setattr(Loader, "get_command", get_command)


@pytest.mark.parametrize("platform, quiet", [("win32", True), ("linux", False)])
def test_a_write_of_a_commands_own_into_a_closed_pipe(closed_pipe_command, monkeypatch, platform, quiet) -> None:
    """click ends that with a quiet exit 1, but knows only EPIPE; on Windows it is EINVAL as often.

    EINVAL anywhere else is not a closed pipe, and is not swallowed.
    """
    monkeypatch.setattr(output_lost, "sys", types.SimpleNamespace(platform=platform))
    result = CliRunner().invoke(cli, ["--no-ansi", "writes"])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit if quiet else OSError), result.exception
